"""
docgen/repo_analyzer.py
-----------------------
Repository Knowledge Graph Extractor.

Deeply inspects the repository source, database symbols, file hierarchy,
dependency manifests, API routes, database models, test files, DevOps configs,
and security settings to produce an authentic, comprehensive Knowledge Graph.

Public API:
-----------
analyze_repository(repo_id: str, db) -> RepoKnowledgeGraph
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

logger = logging.getLogger(__name__)

STORAGE_ROOT = Path(__file__).parent.parent / "storage"


@dataclass
class ApiEndpoint:
    http_method: str
    path: str
    handler_name: str
    file_path: str
    description: str = ""
    parameters: List[str] = field(default_factory=list)


@dataclass
class DbModelInfo:
    model_name: str
    file_path: str
    fields: List[str] = field(default_factory=list)
    primary_keys: List[str] = field(default_factory=list)
    relationships: List[str] = field(default_factory=list)


@dataclass
class ClassInfo:
    name: str
    file_path: str
    methods: List[str] = field(default_factory=list)
    fields: List[str] = field(default_factory=list)
    bases: List[str] = field(default_factory=list)
    docstring: str = ""


@dataclass
class FunctionInfo:
    name: str
    file_path: str
    signature: str = ""
    docstring: str = ""
    calls: List[str] = field(default_factory=list)


@dataclass
class DependencyInfo:
    name: str
    version: str = ""
    dep_type: str = "direct"  # "direct", "dev", "peer"
    source_file: str = ""


@dataclass
class SymbolRelationship:
    symbol_name: str
    symbol_type: str
    file_path: str
    calls: List[str] = field(default_factory=list)
    called_by: List[str] = field(default_factory=list)
    imports: List[str] = field(default_factory=list)


@dataclass
class DirectoryInfo:
    path: str
    purpose: str
    file_count: int
    key_files: List[str] = field(default_factory=list)
    symbols: List[str] = field(default_factory=list)


@dataclass
class DevOpsDetails:
    ci_files: List[str] = field(default_factory=list)
    ci_stages: List[str] = field(default_factory=list)
    docker_files: List[str] = field(default_factory=list)
    base_images: List[str] = field(default_factory=list)
    exposed_ports: List[str] = field(default_factory=list)
    services: List[str] = field(default_factory=list)


@dataclass
class TestDetails:
    test_frameworks: List[str] = field(default_factory=list)
    test_files_count: int = 0
    test_files: List[str] = field(default_factory=list)
    test_functions: List[str] = field(default_factory=list)
    test_commands: List[str] = field(default_factory=list)


@dataclass
class SecurityDetails:
    auth_symbols: List[str] = field(default_factory=list)
    auth_mechanisms: List[str] = field(default_factory=list)
    config_vars: List[str] = field(default_factory=list)
    security_patterns: List[str] = field(default_factory=list)


@dataclass
class RepoKnowledgeGraph:
    repo_id: str
    repo_name: str
    project_purpose: str
    app_type: str
    languages: Dict[str, int]
    frameworks: List[str]
    libraries: List[str]
    build_tools: List[str]
    package_managers: List[str]
    entry_points: List[str]
    directory_structure: List[DirectoryInfo]
    manifest_dependencies: List[DependencyInfo]
    classes: List[ClassInfo]
    functions: List[FunctionInfo]
    api_endpoints: List[ApiEndpoint]
    db_models: List[DbModelInfo]
    symbols_graph: List[SymbolRelationship]
    devops: DevOpsDetails
    testing: TestDetails
    security: SecurityDetails
    total_files: int
    total_symbols: int
    # Backwards compatibility properties
    config_vars: List[str] = field(default_factory=list)
    test_frameworks: List[str] = field(default_factory=list)
    test_files_count: int = 0
    devops_files: List[str] = field(default_factory=list)


def _find_repo_root(repo_id: str) -> Path | None:
    """Locate the actual source root folder on disk for a repository."""
    storage_dir = STORAGE_ROOT / repo_id
    if not storage_dir.exists():
        return None
    children = [
        c for c in storage_dir.iterdir()
        if c.is_dir() and c.name not in ("docs", "faiss.index", ".git", "__pycache__", ".venv")
    ]
    if len(children) == 1:
        return children[0]
    return storage_dir


def _read_file_safe(repo_root: Path | None, rel_path: str) -> str:
    """Safely read text from a relative file path."""
    if not repo_root:
        return ""
    candidates = [
        repo_root / rel_path,
        repo_root / rel_path.replace("\\", "/"),
        STORAGE_ROOT.parent / rel_path,
    ]
    for c in candidates:
        if c.exists() and c.is_file():
            try:
                return c.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                pass
    # Try finding by basename if path differs
    basename = Path(rel_path).name
    matches = list(repo_root.rglob(basename))
    if matches:
        try:
            return matches[0].read_text(encoding="utf-8", errors="ignore")
        except Exception:
            pass
    return ""


# ─────────────────────────────────────────────────────────────────────────────
# 1. Dependency Manifest Parsers
# ─────────────────────────────────────────────────────────────────────────────

def _parse_dependencies(repo_root: Path | None, repo_files: list) -> tuple[List[DependencyInfo], Set[str], Set[str], Set[str], Set[str]]:
    """
    Parse actual dependency manifests:
    - package.json
    - requirements.txt / pyproject.toml / setup.py / Pipfile
    - go.mod
    - Cargo.toml
    - pom.xml / build.gradle
    """
    dependencies: List[DependencyInfo] = []
    frameworks: Set[str] = set()
    libraries: Set[str] = set()
    build_tools: Set[str] = set()
    package_managers: Set[str] = set()

    for rf in repo_files:
        path_str = rf.path.replace("\\", "/")
        filename = path_str.split("/")[-1].lower()

        # Node / JS / TS: package.json
        if filename == "package.json":
            package_managers.add("npm / yarn / pnpm")
            build_tools.add("Vite / Node / ESBuild")
            content = _read_file_safe(repo_root, path_str)
            if content:
                try:
                    data = json.loads(content)
                    deps = data.get("dependencies", {})
                    dev_deps = data.get("devDependencies", {})
                    for pkg, ver in deps.items():
                        dependencies.append(DependencyInfo(name=pkg, version=str(ver), dep_type="direct", source_file=path_str))
                        if pkg in ("react", "react-dom"): frameworks.add("React")
                        elif pkg == "next": frameworks.add("Next.js")
                        elif pkg == "vue": frameworks.add("Vue")
                        elif pkg == "express": frameworks.add("Express.js")
                        elif pkg == "nestjs": frameworks.add("NestJS")
                        elif pkg == "tailwindcss": libraries.add("TailwindCSS")
                        elif pkg == "typescript": libraries.add("TypeScript")
                        elif not pkg.startswith("@types/"):
                            libraries.add(pkg)

                    for pkg, ver in dev_deps.items():
                        dependencies.append(DependencyInfo(name=pkg, version=str(ver), dep_type="dev", source_file=path_str))
                        if "vite" in pkg: build_tools.add("Vite")
                        if "webpack" in pkg: build_tools.add("Webpack")
                        if "tailwind" in pkg: libraries.add("TailwindCSS")
                        if "typescript" in pkg: libraries.add("TypeScript")
                except Exception as exc:
                    logger.debug("Failed parsing %s: %s", path_str, exc)

        # Python: requirements.txt
        elif filename in ("requirements.txt", "requirements-dev.txt", "requirements.in"):
            package_managers.add("pip")
            content = _read_file_safe(repo_root, path_str)
            if content:
                for line in content.splitlines():
                    line = line.strip()
                    if line and not line.startswith("#") and not line.startswith("-"):
                        # Extract pkg and version: pkg==1.0.0 or pkg>=1.0
                        m = re.match(r"^([a-zA-Z0-9_\-\.]+)(.*)$", line)
                        if m:
                            pkg_name = m.group(1).strip()
                            ver = m.group(2).strip()
                            dependencies.append(DependencyInfo(name=pkg_name, version=ver, dep_type="direct", source_file=path_str))
                            pkg_lower = pkg_name.lower()
                            if "fastapi" in pkg_lower: frameworks.add("FastAPI")
                            elif "django" in pkg_lower: frameworks.add("Django")
                            elif "flask" in pkg_lower: frameworks.add("Flask")
                            elif "sqlalchemy" in pkg_lower: libraries.add("SQLAlchemy")
                            elif "pydantic" in pkg_lower: libraries.add("Pydantic")
                            elif "torch" in pkg_lower: libraries.add("PyTorch")
                            elif "transformers" in pkg_lower: libraries.add("HuggingFace Transformers")
                            elif "faiss" in pkg_lower: libraries.add("FAISS Vector Index")
                            elif "groq" in pkg_lower: libraries.add("Groq SDK")
                            elif "uvicorn" in pkg_lower: build_tools.add("Uvicorn ASGI Server")
                            else:
                                libraries.add(pkg_name)

        # Python: pyproject.toml
        elif filename == "pyproject.toml":
            package_managers.add("Poetry / Flit / Pip")
            content = _read_file_safe(repo_root, path_str)
            if content:
                for match in re.finditer(r'([a-zA-Z0-9_\-\.]+)\s*=\s*["\']([^"\']+)["\']', content):
                    pkg_name, ver = match.group(1), match.group(2)
                    if pkg_name not in ("name", "version", "description", "authors", "python"):
                        dependencies.append(DependencyInfo(name=pkg_name, version=ver, dep_type="direct", source_file=path_str))
                        libraries.add(pkg_name)

        # Go: go.mod
        elif filename == "go.mod":
            package_managers.add("Go Modules")
            build_tools.add("Go Build")
            frameworks.add("Go Runtime")
            content = _read_file_safe(repo_root, path_str)
            if content:
                for m in re.finditer(r'^\s*([a-zA-Z0-9_\-\./]+)\s+([v0-9\.\-\+a-zA-Z]+)', content, re.MULTILINE):
                    dependencies.append(DependencyInfo(name=m.group(1), version=m.group(2), dep_type="direct", source_file=path_str))
                    libraries.add(m.group(1).split("/")[-1])

        # Rust: Cargo.toml
        elif filename == "cargo.toml":
            package_managers.add("Cargo")
            build_tools.add("Cargo Build")
            frameworks.add("Rust Runtime")
            content = _read_file_safe(repo_root, path_str)
            if content:
                for match in re.finditer(r'([a-zA-Z0-9_\-\.]+)\s*=\s*(?:\{.*version\s*=\s*["\']([^"\']+)["\']|["\']([^"\']+)["\'])', content):
                    pkg_name = match.group(1)
                    ver = match.group(2) or match.group(3) or ""
                    dependencies.append(DependencyInfo(name=pkg_name, version=ver, dep_type="direct", source_file=path_str))
                    libraries.add(pkg_name)

        # Java: pom.xml
        elif filename == "pom.xml":
            package_managers.add("Maven")
            build_tools.add("Maven Build")
            content = _read_file_safe(repo_root, path_str)
            if content:
                if "spring" in content.lower(): frameworks.add("Spring Boot")
                for m in re.finditer(r'<dependency>\s*<groupId>([^<]+)</groupId>\s*<artifactId>([^<]+)</artifactId>(?:\s*<version>([^<]+)</version>)?', content, re.DOTALL):
                    dep_name = f"{m.group(1)}:{m.group(2)}"
                    dependencies.append(DependencyInfo(name=dep_name, version=m.group(3) or "", dep_type="direct", source_file=path_str))
                    libraries.add(m.group(2))

    return dependencies, frameworks, libraries, build_tools, package_managers


# ─────────────────────────────────────────────────────────────────────────────
# 2. AST Classes & Functions Extraction
# ─────────────────────────────────────────────────────────────────────────────

def _extract_classes_and_functions(symbols: list, repo_files: list) -> tuple[List[ClassInfo], List[FunctionInfo]]:
    """Extract structured details for all classes and functions."""
    file_map = {rf.id: rf.path for rf in repo_files}
    classes: List[ClassInfo] = []
    functions: List[FunctionInfo] = []

    for sym in symbols:
        file_path = file_map.get(sym.file_id, "unknown")
        source = sym.source_code or ""

        if sym.symbol_type == "class":
            # Extract methods
            method_matches = re.findall(r'(?:def|async def|public|private|protected|fn)\s+([a-zA-Z0-9_]+)\s*\(', source)
            # Extract class bases/inheritance
            base_match = re.search(r'class\s+[a-zA-Z0-9_]+\s*\(([^)]+)\)', source)
            bases = [b.strip() for b in base_match.group(1).split(",")] if base_match else []
            # Extract docstring
            doc_match = re.search(r'"""([\s\S]*?)"""|\'\'\'([\s\S]*?)\'\'\'', source)
            docstring = (doc_match.group(1) or doc_match.group(2) or "").strip() if doc_match else ""

            # Fields / attributes
            field_matches = re.findall(r'(\b[a-zA-Z0-9_]+)\s*[:=]\s*(?:Column|Field|int|str|bool|float|list|dict|db\.)', source)

            classes.append(ClassInfo(
                name=sym.name,
                file_path=file_path,
                methods=method_matches[:12],
                fields=field_matches[:10],
                bases=bases,
                docstring=docstring[:200],
            ))

        elif sym.symbol_type in ("function", "method"):
            # Extract signature
            sig_match = re.search(r'(?:def|async def|function|fn)\s+[a-zA-Z0-9_]+\s*\(([^)]*)\)(?:\s*->\s*([^:]+))?', source)
            sig = ""
            if sig_match:
                params = sig_match.group(1).strip()
                ret = sig_match.group(2).strip() if sig_match.group(2) else "None"
                sig = f"({params}) -> {ret}"

            # Extract docstring
            doc_match = re.search(r'"""([\s\S]*?)"""|\'\'\'([\s\S]*?)\'\'\'', source)
            docstring = (doc_match.group(1) or doc_match.group(2) or "").strip() if doc_match else ""

            # Extract calls
            calls = re.findall(r'\b([a-zA-Z0-9_]{3,})\(', source)
            cleaned_calls = [c for c in calls if c not in ("print", "len", "range", "int", "str", "list", "dict", sym.name)][:6]

            functions.append(FunctionInfo(
                name=sym.name,
                file_path=file_path,
                signature=sig,
                docstring=docstring[:200],
                calls=cleaned_calls,
            ))

    return classes, functions


# ─────────────────────────────────────────────────────────────────────────────
# 3. API Routes & Endpoints Extraction
# ─────────────────────────────────────────────────────────────────────────────

def _extract_api_routes(symbols: list, repo_files: list, repo_root: Path | None) -> List[ApiEndpoint]:
    """Scan code symbols and router files for REST API endpoints."""
    endpoints: List[ApiEndpoint] = []
    file_map = {rf.id: rf.path for rf in repo_files}

    # Regex patterns for various frameworks
    fastapi_pattern = re.compile(r'@(?:app|router)\.(get|post|put|delete|patch|options|head)\(\s*["\']([^"\']+)["\']', re.IGNORECASE)
    flask_pattern = re.compile(r'@(?:app|bp|api)\.route\(\s*["\']([^"\']+)["\'](?:,\s*methods=\[([^\]]+)\])?', re.IGNORECASE)
    express_pattern = re.compile(r'(?:app|router)\.(get|post|put|delete|patch)\(\s*["\']([^"\']+)["\']', re.IGNORECASE)
    spring_pattern = re.compile(r'@(GetMapping|PostMapping|PutMapping|DeleteMapping|RequestMapping)\(\s*(?:value\s*=\s*)?["\']([^"\']+)["\']', re.IGNORECASE)

    for sym in symbols:
        source = sym.source_code or ""
        file_path = file_map.get(sym.file_id, "unknown")

        for method, path in fastapi_pattern.findall(source):
            endpoints.append(ApiEndpoint(http_method=method.upper(), path=path, handler_name=sym.name, file_path=file_path, description=f"FastAPI handler `{sym.name}`"))

        for path, methods_str in flask_pattern.findall(source):
            methods = [m.strip(" '\"") for m in methods_str.split(",")] if methods_str else ["GET"]
            for m in methods:
                endpoints.append(ApiEndpoint(http_method=m.upper(), path=path, handler_name=sym.name, file_path=file_path, description=f"Flask route `{sym.name}`"))

        for method, path in express_pattern.findall(source):
            endpoints.append(ApiEndpoint(http_method=method.upper(), path=path, handler_name=sym.name, file_path=file_path, description=f"Express handler `{sym.name}`"))

        for annot, path in spring_pattern.findall(source):
            m = annot.replace("Mapping", "").upper() or "GET"
            endpoints.append(ApiEndpoint(http_method=m, path=path, handler_name=sym.name, file_path=file_path, description=f"Spring controller `{sym.name}`"))

    return endpoints[:35]


# ─────────────────────────────────────────────────────────────────────────────
# 4. Database Models & Schema Extraction
# ─────────────────────────────────────────────────────────────────────────────

def _extract_database_models(symbols: list, repo_files: list) -> List[DbModelInfo]:
    """Extract ORM models, tables, columns, and foreign key relationships."""
    db_models: List[DbModelInfo] = []
    file_map = {rf.id: rf.path for rf in repo_files}

    for sym in symbols:
        if sym.symbol_type == "class":
            source = sym.source_code or ""
            is_orm = any(k in source for k in ("Column(", "Field(", "__tablename__", "Base", "models.Model", "@Entity", "new Schema"))
            if is_orm:
                file_path = file_map.get(sym.file_id, "unknown")
                # Extract columns/fields
                col_defs = re.findall(r'(\b[a-zA-Z0-9_]+)\s*=\s*(?:Column|Field|db\.Column)\(([^)]*)\)', source)
                fields = []
                pks = []
                for name, col_args in col_defs:
                    if "primary_key=True" in col_args or "primary_key = True" in col_args:
                        pks.append(name)
                        fields.append(f"{name} (PK)")
                    else:
                        type_match = re.search(r'(String|Integer|Text|Boolean|DateTime|Float|ForeignKey\([^)]+\))', col_args)
                        col_type = type_match.group(1) if type_match else "Field"
                        fields.append(f"{name}: {col_type}")

                # Django style fields
                django_cols = re.findall(r'(\b[a-zA-Z0-9_]+)\s*=\s*models\.([a-zA-Z0-9_]+Field)\(', source)
                for name, ftype in django_cols:
                    fields.append(f"{name}: {ftype}")

                # Relationships
                rels = re.findall(r'(\b[a-zA-Z0-9_]+)\s*=\s*relationship\(["\']([^"\']+)["\']', source)
                rel_strings = [f"{r[0]} -> {r[1]}" for r in rels]

                db_models.append(DbModelInfo(
                    model_name=sym.name,
                    file_path=file_path,
                    fields=fields[:12],
                    primary_keys=pks,
                    relationships=rel_strings,
                ))

    return db_models[:20]


# ─────────────────────────────────────────────────────────────────────────────
# 5. Testing & DevOps Extraction
# ─────────────────────────────────────────────────────────────────────────────

def _extract_testing_and_devops(repo_root: Path | None, repo_files: list, symbols: list) -> tuple[TestDetails, DevOpsDetails]:
    """Scan test suites, test runners, Docker, and CI/CD pipelines."""
    file_paths = [rf.path.replace("\\", "/") for rf in repo_files]
    test_files = [p for p in file_paths if "test" in p.lower() or "spec" in p.lower()]

    test_frameworks = set()
    test_commands = []
    test_functions = []

    # Check for test configuration files
    for p in file_paths:
        name = p.split("/")[-1].lower()
        if name in ("pytest.ini", "conftest.py", "setup.cfg") or any(f.endswith(".py") for f in test_files):
            test_frameworks.add("PyTest")
            test_commands.append("pytest -v")
        if name in ("jest.config.js", "jest.config.ts", "vitest.config.ts"):
            test_frameworks.add("Jest / Vitest")
            test_commands.append("npm test")
        if name == "pom.xml":
            test_frameworks.add("JUnit")
            test_commands.append("mvn test")
        if name == "cargo.toml":
            test_frameworks.add("Rust Test")
            test_commands.append("cargo test")

    for sym in symbols:
        if sym.name.startswith("test_") or "test" in sym.name.lower():
            test_functions.append(sym.name)

    testing = TestDetails(
        test_frameworks=sorted(list(test_frameworks)) or ["PyTest / Native Tests"],
        test_files_count=len(test_files),
        test_files=test_files[:15],
        test_functions=test_functions[:20],
        test_commands=list(set(test_commands)) or ["pytest", "npm test"],
    )

    # DevOps scanning
    ci_files = []
    ci_stages = []
    docker_files = []
    base_images = []
    exposed_ports = []
    services = []

    for p in file_paths:
        name = p.split("/")[-1].lower()
        if "dockerfile" in name or name.startswith("dockerfile"):
            docker_files.append(p)
            content = _read_file_safe(repo_root, p)
            if content:
                for from_line in re.findall(r'FROM\s+([^\s\n]+)', content, re.IGNORECASE):
                    base_images.append(from_line)
                for port in re.findall(r'EXPOSE\s+([0-9]+)', content, re.IGNORECASE):
                    exposed_ports.append(port)

        elif "docker-compose" in name:
            docker_files.append(p)
            content = _read_file_safe(repo_root, p)
            if content:
                svc_matches = re.findall(r'^\s{2,4}([a-zA-Z0-9_\-]+):\s*$', content, re.MULTILINE)
                services.extend(svc_matches)

        elif ".github/workflows" in p or ".gitlab-ci" in name:
            ci_files.append(p)
            content = _read_file_safe(repo_root, p)
            if content:
                job_names = re.findall(r'(?:job|name|stage):\s*["\']?([^"\'\n]+)["\']?', content, re.IGNORECASE)
                ci_stages.extend([j.strip() for j in job_names if len(j.strip()) < 30][:6])

    devops = DevOpsDetails(
        ci_files=ci_files,
        ci_stages=sorted(list(set(ci_stages))),
        docker_files=docker_files,
        base_images=sorted(list(set(base_images))),
        exposed_ports=sorted(list(set(exposed_ports))),
        services=sorted(list(set(services))),
    )

    return testing, devops


# ─────────────────────────────────────────────────────────────────────────────
# 6. Security & Environment Configuration Extraction
# ─────────────────────────────────────────────────────────────────────────────

def _extract_security_and_config(repo_root: Path | None, repo_files: list, symbols: list) -> SecurityDetails:
    """Extract environment variables, authentication handlers, and security measures."""
    config_vars = []
    auth_symbols = []
    auth_mechanisms = set()
    security_patterns = set()

    for rf in repo_files:
        path_str = rf.path.replace("\\", "/")
        filename = path_str.split("/")[-1].lower()

        if filename.startswith(".env") or filename in ("config.py", "settings.py", "config.json", "application.yml"):
            content = _read_file_safe(repo_root, path_str)
            if content:
                for line in content.splitlines():
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        var = line.split("=", 1)[0].strip()
                        if var and var not in config_vars:
                            config_vars.append(var)

    for sym in symbols:
        name_lower = sym.name.lower()
        source_lower = (sym.source_code or "").lower()

        if any(k in name_lower for k in ("auth", "token", "jwt", "login", "password", "session", "oauth", "cors", "permission")):
            auth_symbols.append(sym.name)
            if "jwt" in source_lower: auth_mechanisms.add("JWT (JSON Web Token)")
            if "oauth" in source_lower: auth_mechanisms.add("OAuth 2.0")
            if "bcrypt" in source_lower or "argon" in source_lower: auth_mechanisms.add("Bcrypt / Password Hashing")
            if "cors" in source_lower: security_patterns.add("CORS Middleware Restriction")
            if "api_key" in source_lower or "apikey" in source_lower: auth_mechanisms.add("API Key Authorization")

    return SecurityDetails(
        auth_symbols=auth_symbols[:15],
        auth_mechanisms=sorted(list(auth_mechanisms)),
        config_vars=config_vars[:25],
        security_patterns=sorted(list(security_patterns)),
    )


# ─────────────────────────────────────────────────────────────────────────────
# 7. Directory & Module Purpose Breakdown
# ─────────────────────────────────────────────────────────────────────────────

def _analyze_directory_hierarchy(repo_files: list, symbols: list) -> List[DirectoryInfo]:
    """Group files and symbols by folder and deduce purpose."""
    file_map = {rf.id: rf.path for rf in repo_files}
    dir_files: Dict[str, List[str]] = {}
    dir_syms: Dict[str, List[str]] = {}

    for rf in repo_files:
        parts = rf.path.replace("\\", "/").split("/")
        d = parts[0] if len(parts) > 1 else "."
        dir_files.setdefault(d, []).append(rf.path)
        if len(parts) > 2:
            sub_d = f"{parts[0]}/{parts[1]}"
            dir_files.setdefault(sub_d, []).append(rf.path)

    for sym in symbols:
        path = file_map.get(sym.file_id, "")
        parts = path.replace("\\", "/").split("/")
        d = parts[0] if len(parts) > 1 else "."
        dir_syms.setdefault(d, []).append(sym.name)
        if len(parts) > 2:
            sub_d = f"{parts[0]}/{parts[1]}"
            dir_syms.setdefault(sub_d, []).append(sym.name)

    purposes = {
        "frontend": "Frontend single-page user interface application & client components",
        "backend": "Backend REST API server, data processing, and business services",
        "src": "Core application source code and business domain logic",
        "api": "REST API route definitions & HTTP request controllers",
        "routers": "FastAPI / Express route handlers & request routing",
        "models": "Database ORM schemas, entity definitions & data transfer models",
        "services": "Domain business logic services & external client integrations",
        "utils": "Utility helper functions, formatting, and shared modules",
        "components": "Reusable UI components & visual interface elements",
        "vectorstore": "FAISS vector database indexing & semantic embeddings search",
        "rag": "Retrieval-Augmented Generation query processing & prompt construction",
        "docgen": "Automated technical documentation generation & multi-format export pipeline",
        "codefix": "AI code repair, diff generation & sandboxed test validation engine",
        "voice": "Voice recognition, Whisper transcription & audio processing module",
        "gitops": "Git version control operations & automated PR generation",
        "tests": "Automated test suite (unit tests, integration tests & mocks)",
        "test": "Automated test suite",
        "docs": "Generated project technical documentation and manuals",
        "config": "Application configuration files and environment settings",
        "scripts": "Build automation, deployment, and maintenance scripts",
        "storage": "Local persistent file storage, repositories, and index artifacts",
    }

    result = []
    for d_path, files in sorted(dir_files.items()):
        base_name = d_path.split("/")[-1].lower()
        purpose = purposes.get(base_name, f"Source module directory containing {len(files)} files")
        result.append(DirectoryInfo(
            path=d_path,
            purpose=purpose,
            file_count=len(files),
            key_files=[Path(p).name for p in files[:6]],
            symbols=dir_syms.get(d_path, [])[:8],
        ))

    return result[:18]


# ─────────────────────────────────────────────────────────────────────────────
# 8. Main Analyzer Entry Point
# ─────────────────────────────────────────────────────────────────────────────

def analyze_repository(repo_id: str, db) -> RepoKnowledgeGraph:
    """
    Main entry point: Extracts full structured repository knowledge graph.
    Uses SQLite database tables (Repo, RepoFile, Symbol) and on-disk files.
    """
    from models import Repo, RepoFile, Symbol

    repo = db.query(Repo).filter(Repo.id == repo_id).first()
    if not repo:
        raise ValueError(f"Repo {repo_id!r} not found")

    repo_files = db.query(RepoFile).filter(RepoFile.repo_id == repo_id).all()
    symbols = db.query(Symbol).filter(Symbol.repo_id == repo_id).all()

    repo_root = _find_repo_root(repo_id)

    # 1. Languages distribution
    languages: Dict[str, int] = {}
    for rf in repo_files:
        lang = rf.language or "other"
        languages[lang] = languages.get(lang, 0) + 1

    # 2. Dependencies & Frameworks
    dependencies, frameworks, libraries, build_tools, package_managers = _parse_dependencies(repo_root, repo_files)

    # 3. Entry points
    entry_points = []
    for rf in repo_files:
        name = Path(rf.path).name
        if name in ("main.py", "app.py", "server.py", "index.ts", "index.tsx", "main.tsx", "server.js", "app.js", "main.go", "Main.java"):
            entry_points.append(rf.path)

    # 4. AST Classes & Functions
    classes, functions = _extract_classes_and_functions(symbols, repo_files)

    # 5. APIs & Models
    api_endpoints = _extract_api_routes(symbols, repo_files, repo_root)
    db_models = _extract_database_models(symbols, repo_files)

    # 6. Testing & DevOps
    testing, devops = _extract_testing_and_devops(repo_root, repo_files, symbols)

    # 7. Security & Config
    security = _extract_security_and_config(repo_root, repo_files, symbols)

    # 8. Directory Structure
    directory_structure = _analyze_directory_hierarchy(repo_files, symbols)

    # 9. Call Graph
    file_map = {rf.id: rf.path for rf in repo_files}
    symbol_names = {sym.name for sym in symbols if len(sym.name) > 2}
    call_graph: List[SymbolRelationship] = []

    for sym in symbols[:40]:
        source = sym.source_code or ""
        file_path = file_map.get(sym.file_id, "unknown")
        calls = [t for t in symbol_names if t != sym.name and re.search(r'\b' + re.escape(t) + r'\b', source)][:6]
        imports = re.findall(r'from\s+([\w\.]+)\s+import|import\s+([\w\.]+)', source)
        flat_imports = [i[0] or i[1] for i in imports if i[0] or i[1]][:5]
        call_graph.append(SymbolRelationship(
            symbol_name=sym.name,
            symbol_type=sym.symbol_type,
            file_path=file_path,
            calls=calls,
            called_by=[],
            imports=flat_imports,
        ))

    # Infer App Type
    lang_names = list(languages.keys())
    primary_lang = lang_names[0] if lang_names else "Python"
    app_type = f"{primary_lang} Application"
    if "FastAPI" in frameworks and "React" in frameworks:
        app_type = "Full-Stack Web Application (FastAPI Backend + React Frontend)"
    elif "FastAPI" in frameworks:
        app_type = "REST API Backend Service (FastAPI)"
    elif "React" in frameworks:
        app_type = "Single Page Web Application (React)"
    elif "Flask" in frameworks:
        app_type = "Flask Web Application"
    elif "Django" in frameworks:
        app_type = "Django Web Application"
    elif "Spring Boot" in frameworks:
        app_type = "Spring Boot Microservice"

    project_purpose = (
        f"Automated software engineering codebase containing {len(repo_files)} files across "
        f"{', '.join(lang_names[:3])} implementing {app_type} architecture."
    )

    return RepoKnowledgeGraph(
        repo_id=repo_id,
        repo_name=repo.name,
        project_purpose=project_purpose,
        app_type=app_type,
        languages=languages,
        frameworks=sorted(list(frameworks)),
        libraries=sorted(list(libraries))[:25],
        build_tools=sorted(list(build_tools)),
        package_managers=sorted(list(package_managers)),
        entry_points=entry_points or ["main.py", "index.ts"],
        directory_structure=directory_structure,
        manifest_dependencies=dependencies,
        classes=classes,
        functions=functions,
        api_endpoints=api_endpoints,
        db_models=db_models,
        symbols_graph=call_graph,
        devops=devops,
        testing=testing,
        security=security,
        total_files=len(repo_files),
        total_symbols=len(symbols),
        # Backwards compatibility attributes
        config_vars=security.config_vars,
        test_frameworks=testing.test_frameworks,
        test_files_count=testing.test_files_count,
        devops_files=devops.ci_files + devops.docker_files,
    )
