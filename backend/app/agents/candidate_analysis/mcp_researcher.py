"""
Candidate MCP & RAG Evidence Researcher.
Dynamically invokes connected GitHub MCP tools, Google Drive MCP tools,
ChromaDB semantic search, and stored DiscoveredItem metadata to discover
JD-relevant candidate projects, repositories, and documents.
"""
import json
import logging
from typing import Any, Dict, List, Optional

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database.connection import engine
from app.llm.picker import extract_json_text, pick_llm
from app.mcp.client.drive_client import get_user_drive_token
from app.mcp.client.github_client import get_user_github_token
from app.mcp.registry import get_mcp_tools_for_user
from app.models.discovered_item import DiscoveredItem
from app.rag.retrieval.retriever import retrieve_by_metadata, retrieve_relevant_chunks

logger = logging.getLogger(__name__)


class DiscoveredProjectEvidence(BaseModel):
    name: str = Field(..., description="Repository or project name.")
    description: str = Field(
        ...,
        description="Factual technical summary of the project architecture, features, and impact.",
    )
    technologies: List[str] = Field(
        default_factory=list,
        description="Verified frameworks, libraries, and languages evidenced in the repo/doc.",
    )
    url: Optional[str] = Field(
        default=None,
        description="GitHub repository URL or Google Drive document link if available.",
    )


class DiscoveredEducationEvidence(BaseModel):
    degree: str = Field(..., description="Degree name (e.g. 'MCA', 'BCA', 'B.Tech in CS').")
    institution: str = Field(..., description="University, college, or institute name.")
    year: Optional[str] = Field(default=None, description="Duration or graduation year (e.g. '2024--2026').")
    grade_or_cgpa: Optional[str] = Field(default=None, description="CGPA, GPA, or percentage if evidenced.")


class DiscoveredAchievementEvidence(BaseModel):
    title: str = Field(..., description="Achievement, program, or certification title.")
    issuer: Optional[str] = Field(default=None, description="Issuing organization.")
    url: Optional[str] = Field(default=None, description="Verified certificate URL if found.")


class MCPResearchOutput(BaseModel):
    discovered_projects: List[DiscoveredProjectEvidence] = Field(default_factory=list)
    discovered_skills: List[str] = Field(default_factory=list)
    discovered_education: List[DiscoveredEducationEvidence] = Field(default_factory=list)
    discovered_achievements: List[DiscoveredAchievementEvidence] = Field(default_factory=list)
    evidence_notes: List[str] = Field(default_factory=list)


_RESEARCH_SYSTEM_PROMPT = """You are a Candidate Evidence Researcher Agent.
Your mission is to use live MCP tools (GitHub and Google Drive), semantic RAG search, and discovered repository records to find ALL candidate projects, repositories, education, achievements, and technical skills relevant to the Target Job Description — especially records missing from the static profile snapshot.

MANDATORY RESEARCH RULES:
1. If `github_list_repos` is available, call it first to inspect the candidate's live GitHub repositories.
2. If any GitHub or Drive MCP call returns an authorization/401 error, do NOT stop researching: call `list_discovered_sources` and `rag_search_knowledge_base` to inspect already-discovered and indexed repositories/documents for the candidate!
3. Look carefully at EVERY repository name, description, `manifests`, and `sample_files` returned by `github_list_repos` or `list_discovered_sources` (some strong repos may have an empty GitHub description!). Inspect ALL top 3–4 JD-matching repositories using `github_get_readme` / `github_get_repo_details` or `rag_get_repo_chunks(repo=...)` to extract exact technologies, architecture, and factual accomplishments.
4. Also call `rag_search_knowledge_base` with queries targeted to:
   (a) the JD's core skills/projects (e.g., Agentic AI, LangGraph, RAG, ChromaDB, FastAPI), AND
   (b) if static Education or Achievements are empty/incomplete, query `'Education degree university CGPA achievements certificates'` (or read the candidate's Drive resume via `drive_read_file_content`) so all verified degrees, institutions, years, CGPAs, and achievements are extracted into `discovered_education` and `discovered_achievements`!
5. STRICT GROUNDING: Only report projects, degrees, CGPAs, URLs, descriptions, and technologies directly observed in tool outputs. Never invent metrics, URLs, or credentials.
6. Once research is complete, reply ONLY with valid JSON conforming to the provided schema."""


def _build_rag_tools(user_id: int) -> List[BaseTool]:
    """Create user-scoped RAG search and discovered-source inspection tools."""

    def _rag_search(query: str, top_k: int = 6) -> List[Dict[str, Any]]:
        """Search indexed candidate documents and code chunks in ChromaDB by semantic similarity."""
        try:
            chunks = retrieve_relevant_chunks(user_id=user_id, query=query, top_k=top_k)
            return [
                {
                    "title": c.get("title"),
                    "source_type": c.get("source_type"),
                    "external_id": c.get("external_id"),
                    "url": c.get("url"),
                    "score": round(float(c.get("score", 0.0)), 3),
                    "content": str(c.get("content", ""))[:1200],
                }
                for c in chunks
            ]
        except Exception as err:
            logger.warning(f"RAG search tool error for user {user_id}: {err}")
            return []

    def _rag_get_repo_chunks(repo: str, limit: int = 8) -> List[Dict[str, Any]]:
        """Retrieve indexed ChromaDB chunks specifically belonging to a repository (e.g. 'owner/repo')."""
        try:
            chunks = retrieve_by_metadata(
                user_id=user_id,
                source_type="github_repo",
                repo=repo,
                limit=limit,
            )
            return [
                {
                    "title": c.get("title"),
                    "url": c.get("url"),
                    "content": str(c.get("content", ""))[:1500],
                }
                for c in chunks
            ]
        except Exception as err:
            logger.warning(f"RAG repo metadata lookup error for user {user_id}: {err}")
            return []

    def _list_discovered_sources(source_type: str = "") -> List[Dict[str, Any]]:
        """List selected GitHub repositories and Google Drive documents discovered for this candidate."""
        try:
            with Session(engine) as db:
                query = db.query(DiscoveredItem).filter(
                    DiscoveredItem.user_id == user_id,
                    DiscoveredItem.is_selected.is_(True),
                )
                if source_type in ("github_repo", "google_drive"):
                    query = query.filter(DiscoveredItem.source_type == source_type)
                items = query.order_by(DiscoveredItem.id.desc()).all()
                return [
                    {
                        "source_type": item.source_type,
                        "external_id": item.external_id,
                        "title": item.title,
                        "subtitle": item.subtitle,
                        "url": item.url,
                        "description": item.details.get("description")
                        if isinstance(item.details, dict)
                        else None,
                        "relevance_reason": item.details.get("relevance_reason")
                        if isinstance(item.details, dict)
                        else None,
                        "manifests": item.details.get("manifests", [])[:4]
                        if isinstance(item.details, dict)
                        else [],
                        "sample_files": item.details.get("sample_files", [])[:4]
                        if isinstance(item.details, dict)
                        else [],
                    }
                    for item in items
                ]
        except Exception as err:
            logger.warning(f"Discovered sources lookup error for user {user_id}: {err}")
            return []

    return [
        StructuredTool.from_function(
            func=_rag_search,
            name="rag_search_knowledge_base",
            description="Search the candidate's indexed resumes, project docs, and repo chunks in ChromaDB for skills or project evidence matching a query.",
        ),
        StructuredTool.from_function(
            func=_rag_get_repo_chunks,
            name="rag_get_repo_chunks",
            description="Retrieve indexed ChromaDB text chunks for a specific GitHub repository full name like 'owner/repo'.",
        ),
        StructuredTool.from_function(
            func=_list_discovered_sources,
            name="list_discovered_sources",
            description="List all selected GitHub repositories and Google Drive documents discovered for the candidate (optional filter: 'github_repo' or 'google_drive').",
        ),
    ]


def _has_rag_or_discovered_data(user_id: int, job_raw_text: str) -> bool:
    """Check whether the user has indexed RAG chunks or selected DiscoveredItem records."""
    try:
        probe = retrieve_relevant_chunks(
            user_id=user_id,
            query=job_raw_text[:400] or "software engineering projects skills",
            top_k=1,
        )
        if len(probe) > 0:
            return True
    except Exception:
        pass

    try:
        with Session(engine) as db:
            exists = (
                db.query(DiscoveredItem.id)
                .filter(
                    DiscoveredItem.user_id == user_id,
                    DiscoveredItem.is_selected.is_(True),
                )
                .first()
            )
            return exists is not None
    except Exception:
        return False


def _select_active_tools(user_id: int, job_raw_text: str) -> List[BaseTool]:
    """Return only MCP/RAG tools backed by connected accounts or indexed/discovered data."""
    has_github = bool(get_user_github_token(user_id))
    has_drive = bool(get_user_drive_token(user_id))
    has_local_rag = _has_rag_or_discovered_data(user_id, job_raw_text)

    if not has_github and not has_drive and not has_local_rag:
        return []

    active_tools: List[BaseTool] = []
    if has_github or has_drive:
        for tool in get_mcp_tools_for_user(user_id):
            if tool.name.startswith("github_") and has_github:
                active_tools.append(tool)
            elif tool.name.startswith("drive_") and has_drive:
                active_tools.append(tool)

    if has_local_rag:
        active_tools.extend(_build_rag_tools(user_id))

    return active_tools


def gather_mcp_and_rag_evidence(
    user_id: int,
    job_raw_text: str,
    existing_profile: Optional[Dict[str, Any]] = None,
    max_iterations: int = 8,
) -> Dict[str, Any]:
    """Run a bounded MCP + RAG tool-calling agent to gather JD-relevant candidate evidence."""
    empty_result: Dict[str, Any] = {
        "projects": [],
        "skills": [],
        "education": [],
        "achievements": [],
        "evidence_notes": [],
    }

    if not job_raw_text.strip():
        return empty_result

    try:
        active_tools = _select_active_tools(user_id, job_raw_text)
    except Exception as err:
        logger.warning(f"Unable to initialize MCP/RAG tools for user {user_id}: {err}")
        return empty_result

    if not active_tools:
        return empty_result

    tool_map = {t.name: t for t in active_tools}
    llm = pick_llm("low")

    # Fallback path for local models without native bind_tools (e.g. OllamaChat)
    if not hasattr(llm, "bind_tools"):
        return _fallback_direct_tool_fetch(tool_map, job_raw_text)

    parser = PydanticOutputParser(pydantic_object=MCPResearchOutput)
    existing_projects = [
        p.get("name", "") for p in (existing_profile or {}).get("projects", []) if isinstance(p, dict)
    ]
    existing_skills = (existing_profile or {}).get("skills", [])
    existing_education = (existing_profile or {}).get("education", [])

    human_prompt = (
        f"Target Job Description:\n{job_raw_text[:4000]}\n\n"
        f"Current Static Profile Snapshot:\n"
        f"- Known Projects: {existing_projects or ['None listed']}\n"
        f"- Known Skills: {existing_skills[:25] or ['None listed']}\n"
        f"- Known Education: {existing_education or ['MISSING - please retrieve from RAG/Drive resumes!']}\n\n"
        f"Available tools: {', '.join(tool_map.keys())}.\n"
        f"Inspect the candidate's live GitHub repositories, Google Drive documents, discovered sources, and RAG index "
        f"to find the strongest JD-relevant projects, skills, and any missing education/achievements.\n\n"
        f"{parser.get_format_instructions()}"
    )

    messages: List[Any] = [
        SystemMessage(content=_RESEARCH_SYSTEM_PROMPT),
        HumanMessage(content=human_prompt),
    ]
    llm_with_tools = llm.bind_tools(active_tools)

    try:
        final_msg = None
        for step in range(max_iterations):
            ai_msg = llm_with_tools.invoke(messages)
            messages.append(ai_msg)
            tool_calls = getattr(ai_msg, "tool_calls", None) or []

            if not tool_calls:
                final_msg = ai_msg
                break

            for tc in tool_calls:
                tool_name = tc.get("name", "")
                tool_args = tc.get("args") or {}
                tool_id = tc.get("id") or f"call_{step}_{tool_name}"
                tool_fn = tool_map.get(tool_name)

                if not tool_fn:
                    output_str = f"Error: Tool '{tool_name}' is not available."
                else:
                    try:
                        logger.info(f"MCP Researcher calling tool '{tool_name}' with args={tool_args}")
                        raw_out = tool_fn.invoke(tool_args)
                        output_str = (
                            raw_out
                            if isinstance(raw_out, str)
                            else json.dumps(raw_out, default=str)
                        )
                    except Exception as tool_err:
                        output_str = f"Tool execution error: {tool_err}"

                messages.append(
                    ToolMessage(
                        content=output_str[:15000],
                        tool_call_id=tool_id,
                        name=tool_name,
                    )
                )

            # On final tool iteration, instruct model to synthesize JSON without further tool calls
            if step == max_iterations - 1:
                messages.append(
                    HumanMessage(
                        content="Stop calling tools and output ONLY the final valid JSON conforming to the schema."
                    )
                )
                final_msg = llm.invoke(messages)

        if final_msg is None:
            return empty_result

        clean_json = extract_json_text(final_msg)
        parsed: MCPResearchOutput = parser.parse(clean_json)
        return {
            "projects": [p.model_dump() for p in parsed.discovered_projects],
            "skills": [s.strip() for s in parsed.discovered_skills if isinstance(s, str) and s.strip()],
            "education": [e.model_dump() for e in parsed.discovered_education],
            "achievements": [a.model_dump() for a in parsed.discovered_achievements],
            "evidence_notes": parsed.evidence_notes,
        }
    except Exception as err:
        logger.warning(f"MCP Researcher agent loop failed: {err}. Falling back to direct tool fetch.")
        return _fallback_direct_tool_fetch(tool_map, job_raw_text)


def _fallback_direct_tool_fetch(tool_map: Dict[str, BaseTool], job_raw_text: str) -> Dict[str, Any]:
    """Deterministic fallback querying GitHub, discovered sources, and RAG when bind_tools is unavailable."""
    projects: List[Dict[str, Any]] = []
    skills: List[str] = []
    notes: List[str] = []

    if "github_list_repos" in tool_map:
        try:
            repos = tool_map["github_list_repos"].invoke({"limit": 15})
            if isinstance(repos, list):
                for r in repos:
                    if isinstance(r, dict) and r.get("name") and not r.get("error"):
                        projects.append({
                            "name": r["name"],
                            "description": r.get("description") or f"GitHub repository ({r.get('primary_language') or 'Code'})",
                            "technologies": [t for t in ([r.get("primary_language")] + list(r.get("topics") or [])) if t],
                            "url": r.get("html_url"),
                        })
                        if r.get("primary_language"):
                            skills.append(r["primary_language"])
        except Exception as err:
            logger.warning(f"Direct github_list_repos fallback failed: {err}")

    if "rag_search_knowledge_base" in tool_map:
        try:
            chunks = tool_map["rag_search_knowledge_base"].invoke({"query": job_raw_text[:400], "top_k": 5})
            if isinstance(chunks, list):
                for c in chunks:
                    if isinstance(c, dict) and c.get("title"):
                        notes.append(f"{c['title']}: {str(c.get('content', ''))[:300]}")
        except Exception as err:
            logger.warning(f"Direct rag_search_knowledge_base fallback failed: {err}")

    return {
        "projects": projects,
        "skills": skills,
        "education": [],
        "achievements": [],
        "evidence_notes": notes,
    }


def merge_mcp_evidence_into_profile(
    profile_dict: Dict[str, Any],
    evidence: Dict[str, Any],
) -> Dict[str, Any]:
    """Merge MCP-discovered projects, skills, and notes into candidate_profile without duplicates."""
    merged = dict(profile_dict)

    existing_skills = list(merged.get("skills") or [])
    seen_skills = {s.strip().lower() for s in existing_skills if isinstance(s, str)}
    for skill in evidence.get("skills", []):
        if isinstance(skill, str) and skill.strip() and skill.strip().lower() not in seen_skills:
            existing_skills.append(skill.strip())
            seen_skills.add(skill.strip().lower())
    merged["skills"] = existing_skills

    existing_projects: List[Dict[str, Any]] = [
        dict(p) if isinstance(p, dict) else {"name": str(p), "description": str(p)}
        for p in (merged.get("projects") or [])
    ]

    def _norm_key(proj: Dict[str, Any]) -> str:
        url = (proj.get("url") or proj.get("html_url") or "").strip().lower().rstrip("/")
        if url:
            return url.split("/")[-1]
        return (proj.get("name") or "").strip().lower().replace("-", "").replace("_", "").replace(" ", "")

    index_by_key: Dict[str, int] = {}
    for idx, proj in enumerate(existing_projects):
        k = _norm_key(proj)
        if k:
            index_by_key[k] = idx

    for proj in evidence.get("projects", []):
        if not isinstance(proj, dict) or not proj.get("name"):
            continue
        key = _norm_key(proj)
        if key in index_by_key:
            target = existing_projects[index_by_key[key]]
            if len(str(proj.get("description", ""))) > len(str(target.get("description", ""))):
                target["description"] = proj["description"]
            if proj.get("url") and not target.get("url"):
                target["url"] = proj["url"]
            existing_techs = list(target.get("technologies") or [])
            seen_techs = {t.strip().lower() for t in existing_techs if isinstance(t, str)}
            for tech in proj.get("technologies") or []:
                if isinstance(tech, str) and tech.strip().lower() not in seen_techs:
                    existing_techs.append(tech.strip())
                    seen_techs.add(tech.strip().lower())
            if existing_techs:
                target["technologies"] = existing_techs
        else:
            existing_projects.append(proj)
            if key:
                index_by_key[key] = len(existing_projects) - 1

    merged["projects"] = existing_projects

    existing_education: List[Dict[str, Any]] = [
        dict(e) if isinstance(e, dict) else {"degree": str(e), "institution": ""}
        for e in (merged.get("education") or [])
    ]
    seen_edu = {
        (
            str(e.get("degree", "")).strip().lower(),
            str(e.get("institution", "")).strip().lower(),
        )
        for e in existing_education
    }
    for edu in evidence.get("education", []):
        if not isinstance(edu, dict) or not edu.get("degree"):
            continue
        key = (
            str(edu.get("degree", "")).strip().lower(),
            str(edu.get("institution", "")).strip().lower(),
        )
        if key not in seen_edu:
            existing_education.append(edu)
            seen_edu.add(key)
    merged["education"] = existing_education

    existing_achievements: List[Dict[str, Any]] = [
        dict(a) if isinstance(a, dict) else {"title": str(a)}
        for a in (merged.get("achievements") or [])
    ]
    seen_ach = {str(a.get("title", "")).strip().lower() for a in existing_achievements}
    for ach in evidence.get("achievements", []):
        if not isinstance(ach, dict) or not ach.get("title"):
            continue
        t_key = str(ach["title"]).strip().lower()
        if t_key not in seen_ach:
            existing_achievements.append(ach)
            seen_ach.add(t_key)
    if existing_achievements:
        merged["achievements"] = existing_achievements

    if evidence.get("evidence_notes"):
        merged["mcp_evidence"] = evidence["evidence_notes"]

    return merged
