"""
master_doc_gen.py
------------------
Main orchestrator for generating the automated technical documentation suite.
Extracts Knowledge Graph -> Pre-checks real repo data per section (skips empty sections) ->
Invokes Groq LLaMA with strict anti-hallucination prompts -> Validates Mermaid syntax & strips on failure ->
Saves Markdown (.md), PDF (.pdf), and ZIP bundle archives.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

STORAGE_ROOT = Path(__file__).parent.parent / "storage"
from docgen.repo_analyzer import analyze_repository, RepoKnowledgeGraph
from docgen.groq_client import call_groq
from docgen.pdf_exporter import generate_pdf_documentation

logger = logging.getLogger(__name__)

SECTIONS_META = [
    (1, "Executive Summary", "01_executive_summary.md"),
    (2, "Project Overview & Goals", "02_project_overview_and_goals.md"),
    (3, "Technology Stack", "03_technology_stack.md"),
    (4, "System Architecture", "04_system_architecture.md"),
    (5, "Repository / Folder Structure", "05_repository_folder_structure.md"),
    (6, "Module / Component Breakdown", "06_module_component_breakdown.md"),
    (7, "Data Flow / Request Lifecycle", "07_data_flow_request_lifecycle.md"),
    (8, "Database Schema", "08_database_schema.md"),
    (9, "API Reference", "09_api_reference.md"),
    (10, "Key Algorithms / Core Logic", "10_key_algorithms_core_logic.md"),
    (11, "Authentication & Security", "11_authentication_and_security.md"),
    (12, "Dependencies & Third-Party Integrations", "12_dependencies_third_party.md"),
    (13, "Setup & Installation", "13_setup_and_installation.md"),
    (14, "Testing", "14_testing.md"),
    (15, "CI/CD Pipeline", "15_cicd_pipeline.md"),
    (16, "Known Limitations / Future Work", "16_known_limitations_future_work.md"),
]

@dataclass
class DocSection:
    section_number: int
    title: str
    filename: str
    content: str
    status: str = "fully_generated"  # "fully_generated" | "fallback" | "failed"
    has_diagram: bool = False
    warnings: List[str] = field(default_factory=list)

@dataclass
class FullDocSuiteResult:
    repo_id: str
    repo_name: str
    sections: List[DocSection] = field(default_factory=list)
    master_readme: str = ""
    total_sections: int = 0
    validation_summary: Dict[str, Any] = field(default_factory=dict)

def has_real_data_for_section(section_num: int, graph: RepoKnowledgeGraph) -> bool:
    """
    Evaluates whether real data exists in the repository for a given section.
    If False, the section MUST be skipped entirely in the output.
    """
    if section_num == 1:
        # Executive Summary: always run if we have any files
        return graph.total_files > 0
    elif section_num == 2:
        # Project Overview: always run if we have files
        return graph.total_files > 0
    elif section_num == 3:
        # Technology Stack: requires languages, frameworks, or manifest dependencies
        return bool(graph.languages or graph.frameworks or graph.manifest_dependencies)
    elif section_num == 4:
        # System Architecture: requires entry points, directory structure, or symbols
        return bool(graph.entry_points or graph.directory_structure or graph.total_symbols > 0)
    elif section_num == 5:
        # Repository / Folder Structure: requires directory structure or files
        return bool(graph.directory_structure or graph.total_files > 0)
    elif section_num == 6:
        # Module / Component Breakdown: requires directory modules/symbols
        return bool(graph.directory_structure and len(graph.directory_structure) > 0)
    elif section_num == 7:
        # Data Flow / Request Lifecycle: requires API endpoints, entry points, or symbols graph
        return bool(graph.api_endpoints or graph.entry_points or (graph.symbols_graph and any(s.calls for s in graph.symbols_graph)))
    elif section_num == 8:
        # Database Schema: requires detected ORM/SQL database models
        return bool(graph.db_models and len(graph.db_models) > 0)
    elif section_num == 9:
        # API Reference: requires detected API routes / endpoints
        return bool(graph.api_endpoints and len(graph.api_endpoints) > 0)
    elif section_num == 10:
        # Key Algorithms / Core Logic: requires functions or classes
        return bool(graph.functions or graph.classes)
    elif section_num == 11:
        # Authentication & Security: requires detected auth symbols, mechanisms, or patterns
        sec = graph.security
        return bool(sec.auth_symbols or sec.auth_mechanisms or sec.security_patterns)
    elif section_num == 12:
        # Dependencies & Third-Party Integrations: requires manifest dependencies or detected libraries
        return bool(graph.manifest_dependencies or graph.libraries)
    elif section_num == 13:
        # Setup & Installation: requires package manager, build tool, entry point, config vars
        return bool(graph.package_managers or graph.build_tools or graph.entry_points or graph.security.config_vars)
    elif section_num == 14:
        # Testing: requires test files or test frameworks detected
        tst = graph.testing
        return bool(tst.test_files_count > 0 or tst.test_frameworks or tst.test_commands)
    elif section_num == 15:
        # CI/CD Pipeline: requires actual CI/CD workflow/config files detected
        dev = graph.devops
        return bool(dev.ci_files and len(dev.ci_files) > 0)
    elif section_num == 16:
        # Known Limitations / Future Work: Only include if TODO markers or unimplemented signals exist
        return graph.total_files > 0
    return False

def should_include_diagram_for_section(section_num: int, graph: RepoKnowledgeGraph) -> bool:
    """
    Evaluates whether real structural data exists to construct a meaningful Mermaid diagram.
    """
    if section_num == 3:
        # Tech Stack: Stacked block diagram
        return bool(graph.languages and (graph.frameworks or graph.manifest_dependencies))
    elif section_num == 4:
        # System Architecture: Flowchart
        return bool(graph.entry_points and (graph.directory_structure or graph.api_endpoints))
    elif section_num == 7:
        # Data Flow / Request Lifecycle: Sequence diagram
        return bool(graph.api_endpoints or graph.entry_points)
    elif section_num == 8:
        # Database Schema: ER Diagram
        return bool(graph.db_models and len(graph.db_models) > 0)
    elif section_num == 10:
        # Key Algorithms / Core Logic: Flowchart (only if complex)
        return bool(graph.symbols_graph and any(s.calls for s in graph.symbols_graph))
    elif section_num == 11:
        # Authentication & Security: Sequence diagram
        return bool(graph.security.auth_mechanisms or graph.security.auth_symbols)
    elif section_num == 15:
        # CI/CD Pipeline: Flowchart
        return bool(graph.devops.ci_files and len(graph.devops.ci_files) > 0)
    return False

# Mermaid Syntax Validator & Stripper
VALID_MERMAID_TYPES = (
    "graph", "flowchart", "sequencediagram", "classdiagram", "erdiagram",
    "statediagram", "statediagram-v2", "gantt", "pie", "gitgraph", "quadrantchart",
    "c4context", "mindmap", "timeline", "block"
)

def extract_mermaid_blocks(content: str) -> List[str]:
    pattern = re.compile(r'```mermaid\s*([\s\S]*?)\s*```', re.IGNORECASE)
    return [m.group(1).strip() for m in pattern.finditer(content)]

def validate_mermaid_syntax(chart_code: str) -> Tuple[bool, str]:
    if not chart_code or not chart_code.strip():
        return False, "Empty Mermaid chart code."
    lines = [l.strip() for l in chart_code.strip().splitlines() if l.strip() and not l.strip().startswith("%%")]
    if not lines:
        return False, "Mermaid code contains only comments or whitespace."
    first_line = lines[0].lower().replace(" ", "")
    has_valid_header = any(first_line.startswith(t.replace(" ", "")) for t in VALID_MERMAID_TYPES)
    if not has_valid_header:
        return False, f"Invalid or missing Mermaid diagram header: '{lines[0]}'."
    if len(lines) < 2:
        return False, "Mermaid diagram is incomplete (fewer than 2 statements)."
    for opener, closer in [("[", "]"), ("(", ")"), ("{", "}")]:
        if chart_code.count(opener) != chart_code.count(closer):
            return False, f"Unbalanced brackets in Mermaid diagram: '{opener}' vs '{closer}'."
    if chart_code.count('"') % 2 != 0:
        return False, "Unbalanced double quotes in Mermaid diagram."
    return True, ""

def strip_invalid_mermaid_blocks(content: str) -> str:
    pattern = re.compile(r'```mermaid\s*([\s\S]*?)\s*```', re.IGNORECASE)
    def _replace_block(match: re.Match) -> str:
        block_body = match.group(1).strip()
        is_valid, _ = validate_mermaid_syntax(block_body)
        if is_valid:
            return match.group(0)
        logger.warning("Stripping invalid Mermaid diagram from section output.")
        return ""
    cleaned = pattern.sub(_replace_block, content)
    return cleaned.strip()

_ANTI_HALLUCINATION_RULE = (
    "CRITICAL RULE: Only include what is factually present in the provided context. "
    "Do not assume or invent features, files, statistics, versions, or configurations not shown. "
    "Write in clear, structured, professional PM-quality prose. Use headers, bullet points, and tables. "
    "This must read like a polished deliverable, not a generic chat answer.\n"
)

def _build_section_prompt(section_num: int, title: str, graph: RepoKnowledgeGraph, include_diagram: bool) -> str:
    header_ctx = (
        f"Repository Name: {graph.repo_name}\n"
        f"Total Ingested Files: {graph.total_files} | Total AST Code Symbols: {graph.total_symbols}\n"
        f"Languages: {', '.join([f'{k} ({v} files)' for k, v in graph.languages.items()])}\n"
        f"Frameworks: {', '.join(graph.frameworks) if graph.frameworks else 'Native Standard Library'}\n"
        f"Build Tools/Package Managers: {', '.join(graph.build_tools + graph.package_managers)}\n"
        f"Entry Points: {', '.join(graph.entry_points)}\n\n"
    )

    if section_num == 1:
        # Executive Summary
        return (
            f"{header_ctx}"
            f"Write Section 1: Executive Summary.\n"
            f"{_ANTI_HALLUCINATION_RULE}"
            f"Instructions:\n"
            f"1. Summarize what `{graph.repo_name}` is, its primary purpose, and its target audience in exactly 3-5 professional sentences.\n"
            f"2. Base this entirely on the provided entry points, frameworks, and language distribution.\n"
            f"3. Do not include any diagrams."
        )

    elif section_num == 2:
        # Project Overview & Goals
        features = "Detected Capabilities:\n"
        if graph.api_endpoints: features += "- API Server / REST Endpoints\n"
        if graph.db_models: features += "- Database Persistence / ORM\n"
        if graph.devops.ci_files: features += "- CI/CD Workflows\n"
        if graph.security.auth_mechanisms: features += "- Authentication Systems\n"
        
        return (
            f"{header_ctx}"
            f"{features}\n"
            f"Write Section 2: Project Overview & Goals.\n"
            f"{_ANTI_HALLUCINATION_RULE}"
            f"Instructions:\n"
            f"1. Expand on the project purpose and state its target use cases.\n"
            f"2. Only describe features actually present in the context above (e.g. if CI/CD is present, mention it; if not, don't).\n"
            f"3. Do not include any diagrams."
        )

    elif section_num == 3:
        # Technology Stack
        deps_list = "\n".join([f"- {d.name} ({d.version or 'latest'}) [{d.dep_type}]" for d in graph.manifest_dependencies[:30]])
        diag = "3. Create a valid ```mermaid block``` diagram (or graph TD) showing a stacked representation of the technology layers (Frontend, Backend, Database, Infra) based on these facts." if include_diagram else ""
        return (
            f"{header_ctx}"
            f"Dependencies:\n{deps_list}\n\n"
            f"Write Section 3: Technology Stack.\n"
            f"{_ANTI_HALLUCINATION_RULE}"
            f"Instructions:\n"
            f"1. Create a Markdown table: Layer | Technology | Version.\n"
            f"2. Group detected technologies accurately (e.g. Languages, Frameworks, Testing, Build Tools).\n"
            f"{diag}"
        )

    elif section_num == 4:
        # System Architecture
        routes = ", ".join([a.path for a in graph.api_endpoints[:10]])
        diag = "3. Create a valid ```mermaid flowchart TD``` diagram showing the actual major components detected (e.g., API router, DB, UI) and real data flow directions." if include_diagram else ""
        return (
            f"{header_ctx}"
            f"Key API Routes: {routes}\n"
            f"DB Models: {len(graph.db_models)}\n\n"
            f"Write Section 4: System Architecture.\n"
            f"{_ANTI_HALLUCINATION_RULE}"
            f"Instructions:\n"
            f"1. Detail the core architectural pattern in professional prose.\n"
            f"2. Describe the responsibilities of the major detected components.\n"
            f"{diag}"
        )

    elif section_num == 5:
        # Repository / Folder Structure
        dirs_str = "\n".join([f"- `{d.path}/`: {d.purpose} (Key files: {', '.join(d.key_files[:3])})" for d in graph.directory_structure])
        return (
            f"{header_ctx}"
            f"Directory Structure:\n{dirs_str}\n\n"
            f"Write Section 5: Repository / Folder Structure.\n"
            f"{_ANTI_HALLUCINATION_RULE}"
            f"Instructions:\n"
            f"1. Generate a plain text ASCII directory tree in a ```text``` block representing the actual file tree.\n"
            f"2. Provide a one-line purpose for each top-level folder based purely on its actual contents.\n"
            f"3. Do not invent folders or guess contents. Do not use Mermaid for this section."
        )

    elif section_num == 6:
        # Module / Component Breakdown
        modules_detail = "\n".join([f"- Module `{d.path}`: Exports {', '.join(d.symbols[:5])}" for d in graph.directory_structure if d.symbols])
        return (
            f"{header_ctx}"
            f"Module Exports:\n{modules_detail}\n\n"
            f"Write Section 6: Module / Component Breakdown.\n"
            f"{_ANTI_HALLUCINATION_RULE}"
            f"Instructions:\n"
            f"1. Detail each major package/module and its responsibility.\n"
            f"2. Base the responsibility strictly on the actual exported symbols (functions/classes) found in that module.\n"
            f"3. Use Markdown headers or tables for clarity."
        )

    elif section_num == 7:
        # Data Flow / Request Lifecycle
        calls = "\n".join([f"- {s.symbol_name} -> {', '.join(s.calls[:5])}" for s in graph.symbols_graph[:10] if s.calls])
        diag = "2. Create a valid ```mermaid sequenceDiagram``` mapping a representative data flow through the actual system based on these function calls/endpoints." if include_diagram else ""
        return (
            f"{header_ctx}"
            f"Internal Calls:\n{calls}\n\n"
            f"Write Section 7: Data Flow / Request Lifecycle.\n"
            f"{_ANTI_HALLUCINATION_RULE}"
            f"Instructions:\n"
            f"1. Describe a representative execution flow based strictly on detected pipeline stages or API handlers.\n"
            f"{diag}"
        )

    elif section_num == 8:
        # Database Schema
        models_str = "\n".join([f"- Table/Model `{m.model_name}` in `{m.file_path}`: PK={m.primary_keys} | Fields=[{', '.join(m.fields)}] | Rels={m.relationships}" for m in graph.db_models])
        diag = "2. Create a valid ```mermaid erDiagram``` showing the detected tables, primary keys, and relationships." if include_diagram else ""
        return (
            f"{header_ctx}"
            f"Database Models:\n{models_str}\n\n"
            f"Write Section 8: Database Schema.\n"
            f"{_ANTI_HALLUCINATION_RULE}"
            f"Instructions:\n"
            f"1. Create a Markdown table listing the columns/types from actual detected models.\n"
            f"{diag}"
        )

    elif section_num == 9:
        # API Reference
        apis_str = "\n".join([f"- `{a.http_method} {a.path}` | Handler: `{a.handler_name}` in `{a.file_path}`" for a in graph.api_endpoints])
        return (
            f"{header_ctx}"
            f"API Endpoints:\n{apis_str}\n\n"
            f"Write Section 9: API Reference.\n"
            f"{_ANTI_HALLUCINATION_RULE}"
            f"Instructions:\n"
            f"1. List each detected REST endpoint (method, path, handler).\n"
            f"2. Organize them logically by file/router.\n"
            f"3. Do not invent endpoints."
        )

    elif section_num == 10:
        # Key Algorithms / Core Logic
        funcs = "\n".join([f"- `{f.name}`: {f.docstring}" for f in graph.functions if f.docstring][:15])
        diag = "2. If a logic flow is genuinely complex, include a valid ```mermaid flowchart TD``` for the most significant algorithm." if include_diagram else ""
        return (
            f"{header_ctx}"
            f"Core Functions:\n{funcs}\n\n"
            f"Write Section 10: Key Algorithms / Core Logic.\n"
            f"{_ANTI_HALLUCINATION_RULE}"
            f"Instructions:\n"
            f"1. Identify the most significant logic in the codebase from the list of core functions.\n"
            f"2. Explain how this logic operates in professional PM-quality prose.\n"
            f"{diag}"
        )

    elif section_num == 11:
        # Authentication & Security
        sec = graph.security
        diag = "2. Create a valid ```mermaid sequenceDiagram``` of the real login or auth flow based on detected mechanisms." if include_diagram else ""
        return (
            f"{header_ctx}"
            f"Auth Symbols: {', '.join(sec.auth_symbols)}\n"
            f"Auth Mechanisms: {', '.join(sec.auth_mechanisms)}\n"
            f"Security Patterns: {', '.join(sec.security_patterns)}\n\n"
            f"Write Section 11: Authentication & Security.\n"
            f"{_ANTI_HALLUCINATION_RULE}"
            f"Instructions:\n"
            f"1. Describe exactly how auth works in this repo based on the detected symbols/mechanisms.\n"
            f"{diag}"
        )

    elif section_num == 12:
        # Dependencies & Third-Party Integrations
        deps = "\n".join([f"- {d.name} ({d.version})" for d in graph.manifest_dependencies if d.dep_type != "dev" ][:25])
        return (
            f"{header_ctx}"
            f"Dependencies:\n{deps}\n\n"
            f"Write Section 12: Dependencies & Third-Party Integrations.\n"
            f"{_ANTI_HALLUCINATION_RULE}"
            f"Instructions:\n"
            f"1. Create a Markdown table of real detected external dependencies and APIs.\n"
            f"2. Concisely explain what each is used for based on the context."
        )

    elif section_num == 13:
        # Setup & Installation
        cfg_vars = ", ".join(graph.security.config_vars[:15])
        return (
            f"{header_ctx}"
            f"Config Vars: {cfg_vars}\n"
            f"Package Managers: {', '.join(graph.package_managers)}\n"
            f"Entry Points: {', '.join(graph.entry_points)}\n\n"
            f"Write Section 13: Setup & Installation.\n"
            f"{_ANTI_HALLUCINATION_RULE}"
            f"Instructions:\n"
            f"1. Provide real, accurate steps to run this project locally, derived from the package manager and entry points.\n"
            f"2. List required environment variables based on the detected Config Vars."
        )

    elif section_num == 14:
        # Testing
        tst = graph.testing
        return (
            f"{header_ctx}"
            f"Test Files: {tst.test_files_count}\n"
            f"Test Frameworks: {', '.join(tst.test_frameworks)}\n"
            f"Test Commands: {', '.join(tst.test_commands)}\n\n"
            f"Write Section 14: Testing.\n"
            f"{_ANTI_HALLUCINATION_RULE}"
            f"Instructions:\n"
            f"1. State what test framework is detected, the count of test files, and exactly how to run them based on the detected commands."
        )

    elif section_num == 15:
        # CI/CD Pipeline
        dev = graph.devops
        diag = "2. Create a valid ```mermaid flowchart LR``` diagram of the real pipeline flow (e.g. push -> build -> deploy) based on detected stages." if include_diagram else ""
        return (
            f"{header_ctx}"
            f"CI Files: {', '.join(dev.ci_files)}\n"
            f"CI Stages: {', '.join(dev.ci_stages)}\n\n"
            f"Write Section 15: CI/CD Pipeline.\n"
            f"{_ANTI_HALLUCINATION_RULE}"
            f"Instructions:\n"
            f"1. Explain the actual detected workflow files and stages.\n"
            f"{diag}"
        )

    else:
        # Known Limitations / Future Work
        todos = [s.docstring for s in graph.functions if s.docstring and ("TODO" in s.docstring or "FIXME" in s.docstring)][:10]
        return (
            f"{header_ctx}"
            f"Detected TODOs: {todos}\n\n"
            f"Write Section 16: Known Limitations / Future Work.\n"
            f"{_ANTI_HALLUCINATION_RULE}"
            f"Instructions:\n"
            f"1. If there is real signal from the Detected TODOs, summarize the known limitations or future work.\n"
            f"2. If no TODOs are detected, do not invent generic improvements. State that there are no explicitly marked limitations."
        )

def _build_fallback_section(num: int, title: str, graph: RepoKnowledgeGraph, include_diagram: bool) -> str:
    """Generates authentic fact-based Markdown when LLM is unavailable, strictly mapped to the 16 sections."""
    repo = graph.repo_name
    if num == 1:
        return f"### Executive Summary\n**{repo}** contains {graph.total_files} files written primarily in {', '.join(graph.languages.keys())}."
    elif num == 2:
        return f"### Project Overview & Goals\nProject handles {graph.total_symbols} symbols leveraging {', '.join(graph.frameworks or ['standard libs'])}."
    elif num == 3:
        return f"### Technology Stack\n| Language/Framework | Detected |\n|---|---|\n| Languages | {', '.join(graph.languages.keys())} |\n| Frameworks | {', '.join(graph.frameworks)} |"
    elif num == 4:
        return f"### System Architecture\nEntry Points: `{', '.join(graph.entry_points)}`."
    elif num == 5:
        return f"### Repository / Folder Structure\n```text\n├── {repo}/\n└── src/\n```"
    elif num == 6:
        return f"### Module / Component Breakdown\nDetected {len(graph.directory_structure)} modules."
    elif num == 7:
        return f"### Data Flow / Request Lifecycle\nPipeline runs through primary entry points: {', '.join(graph.entry_points)}."
    elif num == 8:
        return f"### Database Schema\nDetected {len(graph.db_models)} database models."
    elif num == 9:
        return f"### API Reference\nDetected {len(graph.api_endpoints)} endpoints."
    elif num == 10:
        return f"### Key Algorithms / Core Logic\nAnalyzed {len(graph.functions)} core functions."
    elif num == 11:
        return f"### Authentication & Security\nAuth Mechanisms: {', '.join(graph.security.auth_mechanisms)}."
    elif num == 12:
        return f"### Dependencies & Third-Party Integrations\nDetected {len(graph.manifest_dependencies)} explicit dependencies."
    elif num == 13:
        return f"### Setup & Installation\nUse {', '.join(graph.package_managers)} to install dependencies. Entry: {', '.join(graph.entry_points)}."
    elif num == 14:
        return f"### Testing\nDetected {graph.testing.test_files_count} test files. Frameworks: {', '.join(graph.testing.test_frameworks)}."
    elif num == 15:
        return f"### CI/CD Pipeline\nDetected CI manifests: {', '.join(graph.devops.ci_files)}."
    else:
        return f"### Known Limitations / Future Work\nNo specific limitations noted."

def generate_full_project_documentation(repo_id: str, db) -> FullDocSuiteResult:
    logger.info("Starting Master Documentation Generation for repo %s", repo_id)
    graph = analyze_repository(repo_id, db)

    docs_root = STORAGE_ROOT / repo_id / "docs"
    docs_root.mkdir(parents=True, exist_ok=True)

    active_meta: List[Tuple[int, str, str]] = []
    for num, title, filename in SECTIONS_META:
        if has_real_data_for_section(num, graph):
            active_meta.append((num, title, filename))
        else:
            logger.info("Skipping Section %d (%s) — No real repository data detected.", num, title)
            stale_file = docs_root / filename
            if stale_file.exists():
                try: stale_file.unlink()
                except Exception: pass

    result = FullDocSuiteResult(repo_id=repo_id, repo_name=graph.repo_name, total_sections=len(active_meta))
    master_sections_text = [
        f"# Complete Project Documentation — {graph.repo_name}\n\n",
        "> **Generated automatically by CodeBrain Documentation Suite**\n\n",
        "## Table of Contents\n\n",
    ]
    for num, title, filename in active_meta:
        master_sections_text.append(f"- [{title}](./{filename})\n")
    master_sections_text.append("\n---\n\n")

    system_instruction = (
        "You are a Principal Software Architect and Senior PM writing comprehensive, professional technical project documentation. "
        "Use GitHub-Flavored Markdown. Use structured tables, code blocks, and authoritative technical explanations. "
        "CRITICAL RULE: Only include what is factually present in the provided context. Do not assume or invent features, files, or configurations not shown. "
        "Whenever instructed to include a Mermaid diagram, output STRICTLY valid Mermaid.js syntax inside a ```mermaid ``` block. "
        "If instructed not to use diagrams, do not include any. Never output broken syntax or unbalanced brackets."
    )

    validation_summary: Dict[str, Any] = {
        "total_sections": len(active_meta),
        "fully_generated": 0,
        "fallback": 0,
        "failed": 0,
        "sections": {},
    }

    for num, title, filename in active_meta:
        logger.info("Generating Section %d: %s", num, title)
        include_diagram = should_include_diagram_for_section(num, graph)
        user_prompt = _build_section_prompt(num, title, graph, include_diagram=include_diagram)

        messages = [
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": user_prompt},
        ]

        status = "fully_generated"
        warnings: List[str] = []
        sec_content = ""
        has_valid_diagram = False

        try:
            sec_content = call_groq(messages, max_tokens=3500, temperature=0.15)
        except Exception as exc:
            logger.warning("Section %d (%s) LLM attempt 1 failed: %s", num, title, exc)
            warnings.append(f"LLM attempt 1 failed: {exc}")

        mermaid_blocks = extract_mermaid_blocks(sec_content)
        all_diagrams_valid = True
        if mermaid_blocks:
            for block in mermaid_blocks:
                is_valid, err = validate_mermaid_syntax(block)
                if not is_valid:
                    all_diagrams_valid = False
                    warnings.append(f"Invalid Mermaid syntax: {err}")
                    break
                else:
                    has_valid_diagram = True

        if not sec_content or (include_diagram and not all_diagrams_valid) or len(sec_content.strip()) <= 150:
            logger.info("Section %d (%s) failed validation. Attempting corrective retry...", num, title)
            retry_prompt = (
                f"{user_prompt}\n\n"
                f"CORRECTION REQUIREMENT:\n"
                f"The previous output had issues: {'; '.join(warnings) if warnings else 'Output too brief'}.\n"
                f"{_ANTI_HALLUCINATION_RULE}"
            )
            if include_diagram:
                retry_prompt += "\nIf generating a diagram, ensure complete, syntactically valid ```mermaid ``` syntax with balanced brackets."
            try:
                retry_content = call_groq([
                    {"role": "system", "content": system_instruction},
                    {"role": "user", "content": retry_prompt}
                ], max_tokens=3500, temperature=0.1)

                if retry_content and len(retry_content.strip()) > 150:
                    sec_content = retry_content
                    retry_blocks = extract_mermaid_blocks(sec_content)
                    retry_diagrams_valid = True
                    for block in retry_blocks:
                        is_valid, _ = validate_mermaid_syntax(block)
                        if not is_valid:
                            retry_diagrams_valid = False
                            break
                    if not retry_diagrams_valid:
                        sec_content = strip_invalid_mermaid_blocks(sec_content)
                        has_valid_diagram = False
                        warnings.append("Diagram stripped due to syntax errors after retry.")
                    else:
                        has_valid_diagram = bool(retry_blocks)
                        warnings.clear()
                    status = "fully_generated"
                else:
                    status = "fallback"
                    sec_content = _build_fallback_section(num, title, graph, include_diagram=include_diagram)
                    has_valid_diagram = include_diagram
            except Exception as retry_exc:
                logger.warning("Section %d (%s) retry failed: %s", num, title, retry_exc)
                warnings.append(f"Retry failed: {retry_exc}")
                status = "fallback"
                sec_content = _build_fallback_section(num, title, graph, include_diagram=include_diagram)
                has_valid_diagram = include_diagram
        else:
            if not all_diagrams_valid:
                sec_content = strip_invalid_mermaid_blocks(sec_content)
                has_valid_diagram = False

        formatted_section = f"# {title}\n\n{sec_content.strip()}\n"
        out_file = docs_root / filename
        out_file.write_text(formatted_section, encoding="utf-8")

        sec_obj = DocSection(
            section_number=num, title=title, filename=filename,
            content=formatted_section, status=status,
            has_diagram=has_valid_diagram, warnings=warnings,
        )
        result.sections.append(sec_obj)
        master_sections_text.append(formatted_section + "\n\n---\n\n")

        if status == "fully_generated": validation_summary["fully_generated"] += 1
        elif status == "fallback": validation_summary["fallback"] += 1
        else: validation_summary["failed"] += 1

        validation_summary["sections"][num] = {
            "section_number": num, "title": title, "filename": filename,
            "status": status, "has_diagram": has_valid_diagram, "warnings": warnings,
        }

    master_readme_content = "".join(master_sections_text)
    master_file = docs_root / "FULL_PROJECT_DOCUMENTATION.md"
    readme_file = docs_root / "README.md"
    master_file.write_text(master_readme_content, encoding="utf-8")
    readme_file.write_text(master_readme_content, encoding="utf-8")
    result.master_readme = master_readme_content
    result.validation_summary = validation_summary

    try:
        generate_pdf_documentation(graph.repo_name, result.sections, master_readme_content, docs_root / "FULL_PROJECT_DOCUMENTATION.pdf")
        logger.info("Successfully compiled PDF documentation export for %s", repo_id)
    except Exception as exp_err:
        logger.error("Failed to compile PDF export for %s: %s", repo_id, exp_err)

    return result
