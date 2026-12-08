# CareerCraft AI

An end-to-end **Multi-Agent AI Job Application Assistant** built with **FastAPI**, **LangGraph**, **React + TypeScript**, **PostgreSQL**, **ChromaDB**, **Hugging Face Inference Embeddings**, and **Model Context Protocol (MCP)** tooling.

Given a pasted Job Description (JD), CareerCraft AI autonomously analyzes role requirements, queries your live **GitHub**, **Google Drive**, and **ChromaDB RAG** knowledge base via MCP tool calling, scores candidate fit, drafts an **ATS-optimized Resume** and **Cover Letter** using Google's XYZ formula, audits claims with an **LLM-as-a-Judge + bounded ReAct revision loop**, and compiles a **1-page verified LaTeX PDF**.

---

## Architecture Overview

```mermaid
flowchart LR
    U["React SPA (SSE Stream)"] --> G["Guardrails (Injection & Length)"]
    G --> JA["Job Analysis Agent"]
    G --> CA["Candidate Analysis + MCP/RAG Researcher"]
    CA --> MCP["GitHub & Drive MCP Tools (9) + RAG (3)"]
    JA --> SUP["Supervisor Fit & Strategy Agent"]
    CA --> SUP
    SUP --> APP["Application Generation Agent (XYZ Bullets)"]
    APP --> JDG["LLM-as-a-Judge Auditor"]
    JDG -->|REJECTED & retries < 3| REV["ReAct Revision Agent"]
    REV --> JDG
    JDG -->|APPROVED| HR["Human Review"]
    JDG -->|retries >= 3| ESC["Escalate Review"]
    HR --> FIT["1-Page Canonical LaTeX Fit (pypdf)"]
    ESC --> FIT
```

### Multi-Agent & Backend Highlights
- **9-Node LangGraph Workflow** (`app/graph/`): Parallel Job & Candidate Analysis branches, Supervisor fit scoring, Application Generation, LLM-as-a-Judge auditing, bounded ReAct revision loop (max 3 retries), Human-in-the-Loop (HITL) resume endpoint, and `AsyncPostgresSaver` state checkpointing.
- **Live MCP + RAG Evidence Researcher** (`app/agents/candidate_analysis/mcp_researcher.py`): Bounded `bind_tools` tool-calling agent (up to 8 iterations) dynamically invoking **9 user-scoped MCP tools** (6 GitHub + 3 Google Drive) and **3 RAG/discovery tools** to retrieve JD-relevant repositories, manifests, READMEs, resumes, education, and achievements.
- **Incremental RAG Pipeline** (`app/rag/`): Extracts PDF/DOCX/GitHub docs, splits into 850-character chunks (150-character overlap), deduplicates via SHA-256 content hashes, embeds into 384-dimensional vectors via **Hugging Face Inference Router** (`sentence-transformers/all-MiniLM-L6-v2` with lazy local ONNX fallback), and queries ChromaDB with cosine similarity.
- **1-Page Canonical LaTeX Engine** (`app/services/latex_service.py`): Single-pass LaTeX escaping + Unicode ligature normalization (`escape_latex`), dangerous macro blocking (`\write18`, `\input`, etc.), cloud `pdflatex` compilation via `latexonline.cc` (`POST /data`) and `latex.ytotech.com` (with ReportLab offline fallback), and `pypdf` page-count verification stepping across 5 layout/font presets (`10pt` down to `8.5pt`) to enforce a 1-page resume PDF.
- **Security & Observability** (`app/guardrails/`, `app/llm/picker.py`): Prompt-injection and delimiter-smuggling detection, JWT authentication, `bcrypt` password hashing, Fernet-encrypted OAuth 2.0 tokens (`external_connections`), multi-provider LLM routing (**Google Gemini `gemini-2.5-flash`**, **Groq Cloud**, **Ollama** local fallback), and **LangSmith** trace integration.

---

## Tech Stack

| Layer | Technologies |
|---|---|
| **Frontend** | React 18, TypeScript, Vite, React Router DOM, Lucide Icons, Fetch SSE streaming |
| **Backend API** | FastAPI, Pydantic v2, Uvicorn, HTTPX, Authlib |
| **AI & Agents** | LangGraph, LangChain, `langchain-google-genai`, `langchain-groq`, LangSmith |
| **RAG & Embeddings** | ChromaDB (cosine similarity), Hugging Face Inference API (`all-MiniLM-L6-v2`, 384d), `pypdf`, `python-docx` |
| **Database** | PostgreSQL (SQLAlchemy 2 + `psycopg2-binary`), LangGraph `AsyncPostgresSaver` (`psycopg[binary]`) |
| **Documents & PDF** | Jinja2 (custom `\VAR{}` / `\BLOCK{}` delimiters), `latexonline.cc` / `latex.ytotech.com`, ReportLab, `pypdf` |
| **Auth & Security** | JWT (`PyJWT`), `bcrypt`, `cryptography` (Fernet), OAuth 2.0 (Google Drive + GitHub) |

---

## Project Structure

```text
CareerCraftAI/
├── backend/
│   ├── app/
│   │   ├── agents/                 # job_analysis, candidate_analysis (+ mcp_researcher), supervisor, application_generation, judge, revision
│   │   ├── api/routes/             # 9 FastAPI routers (41 total HTTP endpoints)
│   │   ├── auth/                   # JWT + bcrypt + Fernet encryption
│   │   ├── config/settings.py      # Pydantic Settings + LangSmith env bootstrap
│   │   ├── database/               # SQLAlchemy engine & session management
│   │   ├── graph/                  # LangGraph state, 9 nodes, routing, workflow, Postgres checkpointer
│   │   ├── guardrails/             # Prompt injection, input/output validation, evidence & ownership checks
│   │   ├── llm/picker.py           # Gemini -> Groq -> Ollama routing + content-block normalization
│   │   ├── mcp/                    # MCP registry (9 tools) + GitHub & Google Drive clients
│   │   ├── models/                 # 6 SQLAlchemy ORM models
│   │   ├── rag/                    # Ingestion, chunking, HF embeddings, ChromaDB vector store, retrieval
│   │   ├── services/               # Discovery, GitHub, Google Drive, Knowledge sync, LaTeX & PDF engine
│   │   └── templates/latex/        # canonical_resume.tex.j2 + modern/classic/minimal & cover letter templates
│   ├── tests/                      # 83 unit & integration tests across 10 test suites
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── components/             # DiscoveryCard, KnowledgeBaseCard, DocumentStudioCard, Drive/GitHub cards
│   │   ├── pages/                  # Landing, Login, Register, ChatAssistant, DocumentStudio, Knowledge, Jobs, Integrations
│   │   ├── services/               # Typed REST & SSE API clients
│   │   └── types/
│   └── vercel.json                 # Vercel SPA fallback rewrite
└── render.yaml                     # Render Free Web Service blueprint
```

---

## Database & API Surface

### PostgreSQL Tables (6 Core Models + LangGraph Checkpoints)
- `users` — candidate accounts and `bcrypt` password hashes
- `external_connections` — Fernet-encrypted Google Drive & GitHub OAuth tokens per user
- `discovered_items` — discovered Drive PDF/DOCX metadata and GitHub repos with selection state
- `candidate_profiles` — structured skills, experience, projects, education, and sync timestamps
- `generated_applications` — tailored resume and cover letter JSON packages + status
- `document_versions` — versioned LaTeX snapshots and plain-text cover letters

### API Routers (41 Total Endpoints)
- **System:** `GET /`, `GET /health`, `GET /health/db`
- **Auth (`/api/auth`):** `/register`, `/login`, `/me`
- **Google Drive (`/api/integrations/google`):** `/auth-url`, `/callback`, `/status`, `/disconnect`, `/files`
- **GitHub (`/api/integrations/github`):** `/auth-url`, `/callback`, `/status`, `/disconnect`, `/repos`, `/repos/{owner}/{repo}/files`
- **Discovery (`/api/discovery`):** `/run`, `/items`, `/items/{item_id}`
- **Knowledge & RAG (`/api/knowledge`):** `/sync`, `/profile` (`GET`/`PUT`), `/search`, `/documents/{external_id}`
- **Jobs (`/api/jobs`):** `/normalize`, `/analyze`
- **Orchestrator (`/api/orchestrator`):** `/run`, `/stream` (SSE), `/resume` (HITL)
- **MCP (`/api/mcp`):** `/tools`, `/execute`
- **LaTeX & Studio (`/api/latex`):** `/latest-application`, `/cover-letter-text/{application_id}`, `/templates`, `/validate`, `/render`, `/compile`, `/save-version`, `/versions/{application_id}`, `/download/{version_id}`

---

## Local Development

### 1. Backend Setup
From `backend/`:
```powershell
python -m venv myenv
.\myenv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env   # Fill in DATABASE_URL, SECRET_KEY, GEMINI_API_KEY, HF_TOKEN, OAuth keys
.\myenv\Scripts\uvicorn.exe app.main:app --reload --port 8000
```
- Swagger API Docs: `http://localhost:8000/docs`

### 2. Frontend Setup
From `frontend/`:
```powershell
npm.cmd install
copy .env.example .env   # Set VITE_API_BASE_URL=http://localhost:8000
npm.cmd run dev
```
- App URL: `http://localhost:3000`

### 3. Running Tests & Builds
```powershell
# Backend test suite (83 unit & integration tests)
cd backend
.\myenv\Scripts\python -m pytest tests/unit/ tests/integration/ -q

# Frontend TypeScript check & production build
cd frontend
npm.cmd run build
```

---

## Free Cloud Deployment

1. **PostgreSQL (Neon):** Create a free project at [neon.tech](https://neon.tech) and set `DATABASE_URL` (`postgresql://...?sslmode=require`).
2. **Backend (Render Free Web Service):** Deploy `backend/` using [`render.yaml`](render.yaml) (`uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1`), setting `GEMINI_API_KEY`, `HF_TOKEN`, `DATABASE_URL`, `FRONTEND_URL`, and production OAuth credentials/redirect URIs.
3. **Frontend (Vercel):** Deploy `frontend/` (`npm run build` → `dist/`, SPA routing handled by [`frontend/vercel.json`](frontend/vercel.json)) with `VITE_API_BASE_URL` pointing to your Render backend URL.
