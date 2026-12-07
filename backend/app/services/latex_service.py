"""
LaTeX Generation, Escaping, Syntax Validation, and PDF Compilation Service.
Uses Jinja2 with custom LaTeX delimiters to produce deterministic, professional LaTeX source code.
"""
import io
import logging
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
import jinja2

logger = logging.getLogger(__name__)

# Template directory
TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates" / "latex"

CANONICAL_RESUME_TEMPLATE = "canonical"

# Allowed templates
RESUME_TEMPLATES = {
    "canonical": "Canonical single-page A4 ATS LaTeX resume template",
    "modern": "Modern clean layout with clean section dividers and high readability",
    "classic": "Traditional Harvard/Wall Street serif style, elegant and ATS-optimized",
    "minimal": "Minimalist single-column sans-serif style for technical clarity",
}

DEFAULT_CANONICAL_LAYOUT: Dict[str, Any] = {
    "preset": "standard",
    "body_font_pt": 10,
    "body_leading_pt": 12,
    "top_margin_in": 0.45,
    "bottom_margin_in": 0.45,
    "left_margin_in": 0.55,
    "right_margin_in": 0.55,
    "section_before_pt": 6,
    "section_after_pt": 3,
    "item_sep_pt": 1,
    "top_sep_pt": 1,
}

ONE_PAGE_LAYOUT_PRESETS: List[Dict[str, Any]] = [
    DEFAULT_CANONICAL_LAYOUT,
    {
        "preset": "compact_spacing",
        "body_font_pt": 10,
        "body_leading_pt": 11.4,
        "top_margin_in": 0.38,
        "bottom_margin_in": 0.38,
        "left_margin_in": 0.48,
        "right_margin_in": 0.48,
        "section_before_pt": 4,
        "section_after_pt": 2,
        "item_sep_pt": 0.5,
        "top_sep_pt": 0.5,
    },
    {
        "preset": "compact_9_5pt",
        "body_font_pt": 9.5,
        "body_leading_pt": 10.9,
        "top_margin_in": 0.35,
        "bottom_margin_in": 0.35,
        "left_margin_in": 0.44,
        "right_margin_in": 0.44,
        "section_before_pt": 3.5,
        "section_after_pt": 1.5,
        "item_sep_pt": 0,
        "top_sep_pt": 0,
    },
    {
        "preset": "tight_9pt",
        "body_font_pt": 9,
        "body_leading_pt": 10.3,
        "top_margin_in": 0.30,
        "bottom_margin_in": 0.30,
        "left_margin_in": 0.40,
        "right_margin_in": 0.40,
        "section_before_pt": 3,
        "section_after_pt": 1.5,
        "item_sep_pt": 0,
        "top_sep_pt": 0,
    },
    {
        "preset": "ultra_tight_8_5pt",
        "body_font_pt": 8.5,
        "body_leading_pt": 9.8,
        "top_margin_in": 0.26,
        "bottom_margin_in": 0.26,
        "left_margin_in": 0.36,
        "right_margin_in": 0.36,
        "section_before_pt": 2.5,
        "section_after_pt": 1,
        "item_sep_pt": 0,
        "top_sep_pt": 0,
    },
]

COVER_LETTER_TEMPLATES = {
    "formal": "Classic corporate letterhead with full recipient and salutation formatting",
    "modern": "Contemporary design matching the modern resume header style",
}


_LATEX_ESCAPES = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}
_LATEX_REGEX = re.compile(r"([\\&%$#_{}~^])")

_UNICODE_LATEX_TRANSLATION = str.maketrans(
    {
        "\u2013": "--",   # en-dash (–) -> prevents âĂŞ mojibake in pdflatex T1
        "\u2014": "---",  # em-dash (—)
        "\u2212": "-",    # Unicode minus (−)
        "\u2010": "-",    # Unicode hyphen (‐)
        "\u2011": "-",    # Non-breaking hyphen (‑)
        "\u2018": "'",    # Left single quote (‘)
        "\u2019": "'",    # Right single quote (’)
        "\u201c": "``",   # Left double quote (“)
        "\u201d": "''",   # Right double quote (”)
        "\u2026": "...",  # Ellipsis (…)
        "\u00a0": " ",    # Non-breaking space
    }
)


def normalize_unicode_for_latex(text: str) -> str:
    """Convert Unicode dashes, smart quotes, and special spaces to pure ASCII/LaTeX equivalents."""
    if not text:
        return ""
    return text.translate(_UNICODE_LATEX_TRANSLATION)


def escape_latex(val: Any) -> str:
    """Safely escape special LaTeX reserved characters in a single pass.

    Reserved characters: & % $ # _ { } ~ ^ \\
    """
    if val is None:
        return ""
    if not isinstance(val, str):
        val = str(val)

    normalized = normalize_unicode_for_latex(val)
    return _LATEX_REGEX.sub(lambda m: _LATEX_ESCAPES[m.group(1)], normalized)


def escape_latex_url(val: Any) -> str:
    """Escape characters inside \\href{url}{...} without mangling /, :, ?, =."""
    if val is None:
        return ""
    text = str(val).strip()
    return text.replace("%", r"\%").replace("#", r"\#").replace("&", r"\&")


def format_display_url(val: Any) -> str:
    """Strip scheme and trailing slash for clean URL display text."""
    if val is None:
        return ""
    text = str(val).strip()
    for prefix in ("https://www.", "http://www.", "https://", "http://"):
        if text.lower().startswith(prefix):
            text = text[len(prefix):]
            break
    return text.rstrip("/")


def create_latex_jinja_env() -> jinja2.Environment:
    """Create a Jinja2 environment configured for LaTeX syntax without delimiter collisions."""
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(TEMPLATES_DIR)),
        block_start_string=r"\BLOCK{",
        block_end_string=r"}",
        variable_start_string=r"\VAR{",
        variable_end_string=r"}",
        comment_start_string=r"\#{",
        comment_end_string=r"}",
        line_statement_prefix=r"%%",
        line_comment_prefix=r"%#",
        trim_blocks=True,
        lstrip_blocks=True,
        autoescape=False,
    )
    env.filters["latex_escape"] = escape_latex
    env.filters["escape_latex"] = escape_latex
    env.filters["latex_url"] = escape_latex_url
    env.filters["display_url"] = format_display_url
    return env


# Singleton Jinja2 environment
_jinja_env: Optional[jinja2.Environment] = None


def get_jinja_env() -> jinja2.Environment:
    global _jinja_env
    if _jinja_env is None:
        _jinja_env = create_latex_jinja_env()
    return _jinja_env


def validate_latex_syntax(code: str) -> Tuple[bool, Optional[str]]:
    """Perform security and structural syntax validation on LaTeX source code.

    Returns:
        (is_valid, error_message)
    """
    if not code or not code.strip():
        return False, "LaTeX source code cannot be empty."

    # 1. Security Check: Block dangerous low-level execution macros
    dangerous_commands = [
        r"\write18",
        r"\input",
        r"\include",
        r"\openin",
        r"\openout",
        r"\catcode",
        r"\csname",
        r"\endinput",
        r"\immediate\write",
    ]
    for cmd in dangerous_commands:
        if re.search(re.escape(cmd), code, re.IGNORECASE):
            return False, f"Potentially unsafe LaTeX command detected: '{cmd}' is prohibited."

    # 2. Structural Requirements
    if r"\documentclass" not in code:
        return False, "Missing mandatory \\documentclass declaration."
    if r"\begin{document}" not in code:
        return False, "Missing \\begin{document} block."
    if r"\end{document}" not in code:
        return False, "Missing \\end{document} block."

    # 3. Matching Braces Check (ignoring escaped \{ and \})
    cleaned = code.replace(r"\{", "").replace(r"\}", "")
    open_braces = cleaned.count("{")
    close_braces = cleaned.count("}")
    if open_braces != close_braces:
        return False, f"Mismatched curly braces in document (found {open_braces} '{{' and {close_braces} '}}')."

    # 4. Matching Environments Check
    env_stack: List[str] = []
    # Find all \begin{...} and \end{...}
    pattern = re.compile(r"\\(begin|end)\{([a-zA-Z0-9*]+)\}")
    for match in pattern.finditer(code):
        action, env_name = match.groups()
        if action == "begin":
            env_stack.append(env_name)
        elif action == "end":
            if not env_stack:
                return False, f"Unexpected \\end{{{env_name}}} with no matching \\begin."
            last_env = env_stack.pop()
            if last_env != env_name:
                return False, f"Environment mismatch: expected \\end{{{last_env}}}, but found \\end{{{env_name}}}."

    if env_stack:
        return False, f"Unclosed LaTeX environment: \\begin{{{env_stack[-1]}}} was never closed with \\end."

    return True, None


def render_resume_latex(
    resume_data: Dict[str, Any],
    template_name: str = CANONICAL_RESUME_TEMPLATE,
    layout_params: Optional[Dict[str, Any]] = None,
) -> str:
    """Render a tailored resume dictionary to LaTeX source code using the chosen template."""
    template_name = (template_name or CANONICAL_RESUME_TEMPLATE).lower().strip()
    if template_name not in RESUME_TEMPLATES:
        template_name = CANONICAL_RESUME_TEMPLATE

    template_file = f"{template_name}_resume.tex.j2"
    env = get_jinja_env()
    template = env.get_template(template_file)

    effective_layout = {**DEFAULT_CANONICAL_LAYOUT, **(layout_params or {})}

    # Normalize fields (cap selected_projects to 3 max)
    selected_projects = list(resume_data.get("selected_projects") or [])[:3]
    context = {
        "header": resume_data.get("header") or {},
        "professional_summary": resume_data.get("professional_summary") or "",
        "skills": resume_data.get("skills") or {},
        "work_experience": resume_data.get("work_experience") or [],
        "selected_projects": selected_projects,
        "education": resume_data.get("education") or [],
        "achievements": resume_data.get("achievements") or [],
        "layout": effective_layout,
    }

    rendered = template.render(**context)

    # Validate output
    is_valid, err = validate_latex_syntax(rendered)
    if not is_valid:
        logger.error(f"Rendered LaTeX failed validation: {err}")
        raise ValueError(f"LaTeX rendering validation failed: {err}")

    return rendered


def count_pdf_pages(pdf_bytes: bytes) -> int:
    """Count pages in compiled PDF bytes using pypdf."""
    if not pdf_bytes:
        return 0
    try:
        import pypdf

        reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
        return len(reader.pages)
    except Exception as err:
        logger.warning(f"Unable to count PDF pages cleanly: {err}")
        return 1


def _trim_resume_bullets(resume_data: Dict[str, Any], max_bullets_per_project: int = 3, max_exp_bullets: int = 3) -> Dict[str, Any]:
    """Create a trimmed copy of resume_data preserving all sections while capping verbose bullets."""
    trimmed = dict(resume_data)
    projects = []
    for proj in list(resume_data.get("selected_projects") or [])[:3]:
        if isinstance(proj, dict):
            p = dict(proj)
            p["bullet_points"] = list(proj.get("bullet_points") or [])[:max_bullets_per_project]
            projects.append(p)
        else:
            projects.append(proj)
    trimmed["selected_projects"] = projects

    experiences = []
    for exp in list(resume_data.get("work_experience") or []):
        if isinstance(exp, dict):
            e = dict(exp)
            e["bullet_points"] = list(exp.get("bullet_points") or [])[:max_exp_bullets]
            experiences.append(e)
        else:
            experiences.append(exp)
    trimmed["work_experience"] = experiences
    return trimmed


def render_and_fit_one_page_resume(
    resume_data: Dict[str, Any],
    template_name: str = CANONICAL_RESUME_TEMPLATE,
) -> Tuple[str, Dict[str, Any], int, bytes]:
    """Render resume in the canonical template and tune layout/margins so the PDF fits on 1 page.

    Returns:
        (latex_code, applied_layout_params, page_count, pdf_bytes)
    """
    last_tex = ""
    last_layout = dict(DEFAULT_CANONICAL_LAYOUT)
    last_pages = 1
    last_pdf = b""

    # Tier 1: Step down padding, margins, and body font size without dropping content
    for preset in ONE_PAGE_LAYOUT_PRESETS:
        tex = render_resume_latex(resume_data, template_name=template_name, layout_params=preset)
        pdf_bytes = compile_latex_to_pdf(tex)
        pages = count_pdf_pages(pdf_bytes)
        last_tex, last_layout, last_pages, last_pdf = tex, dict(preset), pages, pdf_bytes
        if pages <= 1:
            logger.info(f"1-page fit achieved at preset '{preset['preset']}' (pages={pages}).")
            return last_tex, last_layout, last_pages, last_pdf

    # Tier 2: Trim verbose bullet counts if still > 1 page at tightest readable font/margin
    for max_proj_b, max_exp_b in ((3, 3), (2, 2)):
        trimmed_data = _trim_resume_bullets(
            resume_data,
            max_bullets_per_project=max_proj_b,
            max_exp_bullets=max_exp_b,
        )
        tight_preset = ONE_PAGE_LAYOUT_PRESETS[-1]
        tex = render_resume_latex(trimmed_data, template_name=template_name, layout_params=tight_preset)
        pdf_bytes = compile_latex_to_pdf(tex)
        pages = count_pdf_pages(pdf_bytes)
        last_tex, last_layout, last_pages, last_pdf = tex, dict(tight_preset), pages, pdf_bytes
        if pages <= 1:
            logger.info(
                f"1-page fit achieved after bullet trim (proj={max_proj_b}, exp={max_exp_b}, pages={pages})."
            )
            return last_tex, last_layout, last_pages, last_pdf

    return last_tex, last_layout, last_pages, last_pdf


def render_cover_letter_latex(
    cover_letter_data: Dict[str, Any],
    contact_info: Optional[Dict[str, Any]] = None,
    template_name: str = "formal",
) -> str:
    """Render a tailored cover letter dictionary to LaTeX source code using the chosen template."""
    template_name = template_name.lower().strip()
    if template_name not in COVER_LETTER_TEMPLATES:
        template_name = "formal"

    template_file = f"{template_name}_cover_letter.tex.j2"
    env = get_jinja_env()
    template = env.get_template(template_file)

    context = {
        "candidate_name": cover_letter_data.get("candidate_name") or (contact_info.get("full_name") if contact_info else "Candidate"),
        "contact": contact_info or {},
        "company_name": cover_letter_data.get("company_name"),
        "target_role": cover_letter_data.get("target_role") or "Target Role",
        "salutation": cover_letter_data.get("salutation") or "Dear Hiring Team,",
        "opening_paragraph": cover_letter_data.get("opening_paragraph") or "",
        "body_paragraphs": cover_letter_data.get("body_paragraphs") or [],
        "closing_paragraph": cover_letter_data.get("closing_paragraph") or "",
        "sign_off": cover_letter_data.get("sign_off") or "Sincerely,",
    }

    rendered = template.render(**context)

    is_valid, err = validate_latex_syntax(rendered)
    if not is_valid:
        logger.error(f"Rendered Cover Letter LaTeX failed validation: {err}")
        raise ValueError(f"Cover letter LaTeX validation failed: {err}")

    return rendered


def _compile_with_reportlab_fallback(latex_code: str) -> bytes:
    """Offline fallback: constructs a clean PDF document when no TeX engine is reachable."""
    from reportlab.lib.pagesizes import letter
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib import colors

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        rightMargin=45,
        leftMargin=45,
        topMargin=40,
        bottomMargin=40,
    )
    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "DocTitle",
        parent=styles["Normal"],
        fontSize=20,
        leading=24,
        textColor=colors.HexColor("#0f172a"),
        fontName="Helvetica-Bold",
        alignment=1,  # Center
    )
    section_style = ParagraphStyle(
        "DocSection",
        parent=styles["Normal"],
        fontSize=12,
        leading=16,
        textColor=colors.HexColor("#1e293b"),
        fontName="Helvetica-Bold",
        spaceBefore=10,
        spaceAfter=4,
    )
    body_style = ParagraphStyle(
        "DocBody",
        parent=styles["Normal"],
        fontSize=9.5,
        leading=13,
        textColor=colors.HexColor("#334155"),
    )

    story = []

    # Extract body only (never render LaTeX preamble commands in fallback PDF)
    body = latex_code
    if r"\begin{document}" in body:
        body = body.split(r"\begin{document}", 1)[1]
    if r"\end{document}" in body:
        body = body.split(r"\end{document}", 1)[0]

    # Strip LaTeX comments and unwrap common inline formatting commands
    body = re.sub(r"(?<!\\)%.*$", "", body, flags=re.MULTILINE)
    body = re.sub(r"\\href\{[^\}]*\}\{([^\}]*)\}", r"\1", body)
    for _ in range(3):
        body = re.sub(r"\\(?:textbf|textit|emph|small|large|LARGE|Huge|resumeItem|section\*?)\{([^\{\}]*)\}", r"\1", body)
    clean_text = re.sub(r"\\[a-zA-Z]+\*?(\[[^\]]*\])?", " ", body)
    clean_text = clean_text.replace("{", "").replace("}", "").replace("\\", "")

    lines = [line.strip() for line in clean_text.splitlines() if line.strip()]
    first_line = True
    for line in lines:
        if first_line:
            story.append(Paragraph(line, title_style))
            story.append(Spacer(1, 12))
            first_line = False
        elif line.isupper() and len(line) < 40:
            story.append(Spacer(1, 6))
            story.append(Paragraph(line, section_style))
            story.append(Spacer(1, 3))
        else:
            story.append(Paragraph(line, body_style))
            story.append(Spacer(1, 3))

    doc.build(story)
    return buffer.getvalue()


def compile_latex_to_pdf(latex_code: str) -> bytes:
    """Compile LaTeX source code into binary PDF content.

    Execution Pipeline:
    1. Local pdflatex or xelatex (if installed locally on the system)
    2. Cloud compilation service (latexonline.cc POST /data, ytotech backup)
    3. Offline ReportLab fallback
    """
    latex_code = normalize_unicode_for_latex(latex_code)
    # 1. Check local TeX engines
    local_engine = shutil.which("pdflatex") or shutil.which("xelatex")
    if local_engine:
        logger.info(f"Compiling LaTeX using local engine: {local_engine}")
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                tex_file = os.path.join(tmpdir, "document.tex")
                with open(tex_file, "w", encoding="utf-8") as f:
                    f.write(latex_code)

                cmd = [
                    local_engine,
                    "-interaction=nonstopmode",
                    "-no-shell-escape",
                    "document.tex",
                ]
                proc = subprocess.run(
                    cmd,
                    cwd=tmpdir,
                    capture_output=True,
                    timeout=25,
                )
                pdf_file = os.path.join(tmpdir, "document.pdf")
                if os.path.exists(pdf_file) and os.path.getsize(pdf_file) > 0:
                    with open(pdf_file, "rb") as f:
                        return f.read()
                logger.warning(f"Local compilation failed: {proc.stderr.decode('utf-8', errors='ignore')[:300]}")
        except Exception as e:
            logger.warning(f"Local engine compilation error: {e}. Falling back to cloud service.")

    # 2. Cloud compilation services (POST endpoints avoid 414 Request-URI Too Large on full resumes)
    logger.info("Compiling LaTeX via cloud compilation service (latexonline.cc POST /data)...")
    try:
        tar_buf = io.BytesIO()
        with tarfile.open(fileobj=tar_buf, mode="w:gz") as tar:
            tex_bytes = latex_code.encode("utf-8")
            info = tarfile.TarInfo(name="main.tex")
            info.size = len(tex_bytes)
            tar.addfile(info, io.BytesIO(tex_bytes))
        tar_buf.seek(0)

        with httpx.Client(timeout=35.0) as client:
            resp = client.post(
                "https://latexonline.cc/data",
                params={"target": "main.tex"},
                files={"file": ("archive.tar.gz", tar_buf, "application/gzip")},
            )
            if resp.status_code == 200 and "application/pdf" in resp.headers.get("content-type", ""):
                if len(resp.content) > 500:
                    logger.info("Successfully compiled PDF via latexonline.cc (/data)")
                    return resp.content
            logger.warning(f"latexonline.cc (/data) returned status {resp.status_code}. Trying backup compiler...")
    except Exception as e:
        logger.warning(f"latexonline.cc (/data) error: {e}. Trying backup compiler...")

    # Backup Cloud Compiler: latex.ytotech.com JSON POST
    try:
        with httpx.Client(timeout=35.0) as client:
            resp = client.post(
                "https://latex.ytotech.com/builds/sync",
                json={
                    "compiler": "pdflatex",
                    "resources": [{"main": True, "content": latex_code}],
                },
            )
            if resp.status_code in (200, 201) and "application/pdf" in resp.headers.get("content-type", ""):
                if len(resp.content) > 500:
                    logger.info("Successfully compiled PDF via latex.ytotech.com")
                    return resp.content
            logger.warning(f"latex.ytotech.com returned status {resp.status_code}. Falling back to ReportLab.")
    except Exception as e:
        logger.warning(f"latex.ytotech.com error: {e}. Falling back to ReportLab.")

    # 3. Offline ReportLab Fallback
    logger.info("Compiling document via offline ReportLab engine...")
    return _compile_with_reportlab_fallback(latex_code)
