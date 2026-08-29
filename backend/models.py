import uuid
from datetime import datetime, timezone

from sqlalchemy import Column, String, Integer, DateTime, ForeignKey, Enum, Text, Boolean
from sqlalchemy.orm import relationship

from database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


# Pipeline status values
PIPELINE_STATUSES = (
    "PENDING",
    "CLONING",
    "PARSING",
    "EMBEDDING",
    "ANALYZING",
    "DETECTING_ERRORS",
    "AUTO_FIXING",
    "DONE",
    "FAILED",
)

# Fix lifecycle statuses
FIX_STATUSES = ("PENDING", "GENERATING", "READY", "APPLIED", "REJECTED", "FAILED")


class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, default=_uuid)
    github_id = Column(String, unique=True, nullable=False, index=True)
    github_username = Column(String, nullable=False, index=True)
    github_avatar_url = Column(String, nullable=True)
    encrypted_github_token = Column(Text, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    repos = relationship("Repo", back_populates="user", cascade="all, delete-orphan")


class Repo(Base):
    __tablename__ = "repos"

    id = Column(String, primary_key=True, default=_uuid)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    source_type = Column(Enum("upload", "github", name="source_type_enum"), nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    # CI Workflow detection & setup
    detected_ci = Column(Boolean, default=False, server_default="0", nullable=False)
    detected_ci_files = Column(Text, nullable=True)
    needs_ci_setup = Column(Boolean, default=False, server_default="0", nullable=False)

    # Auto-pipeline tracking
    pipeline_status = Column(
        String,
        nullable=False,
        default="PENDING",
        server_default="PENDING",
    )
    pipeline_error = Column(Text, nullable=True)
    pipeline_meta = Column(Text, nullable=True)

    user = relationship("User", back_populates="repos")
    files = relationship("RepoFile", back_populates="repo", cascade="all, delete-orphan")
    error_reports = relationship("ErrorReport", back_populates="repo", cascade="all, delete-orphan")
    automation_logs = relationship("AutomationLog", back_populates="repo", cascade="all, delete-orphan")


class RepoFile(Base):
    __tablename__ = "repo_files"

    id = Column(String, primary_key=True, default=_uuid)
    repo_id = Column(String, ForeignKey("repos.id"), nullable=False)
    path = Column(String, nullable=False)
    language = Column(String, nullable=True)
    size = Column(Integer, nullable=False)
    content_hash = Column(String, nullable=False)

    repo = relationship("Repo", back_populates="files")
    symbols = relationship("Symbol", back_populates="file", cascade="all, delete-orphan")


class Symbol(Base):
    """
    Represents a code symbol extracted from a file — function, class, method, etc.
    Each Symbol is the unit that gets embedded and stored in FAISS.
    """
    __tablename__ = "symbols"

    id = Column(Integer, primary_key=True, autoincrement=True)
    file_id = Column(String, ForeignKey("repo_files.id"), nullable=False)
    repo_id = Column(String, ForeignKey("repos.id"), nullable=False, index=True)

    symbol_type = Column(String, nullable=False)
    name = Column(String, nullable=False)
    source_code = Column(Text, nullable=False)

    embedded_file_hash = Column(String, nullable=True)

    file = relationship("RepoFile", back_populates="symbols")


class ErrorReport(Base):
    """
    One row per detected issue from the error-detection scanner.
    Stores the AI-generated explanation and fix diff alongside issue metadata.
    """
    __tablename__ = "error_reports"

    id = Column(String, primary_key=True, default=_uuid)
    repo_id = Column(String, ForeignKey("repos.id"), nullable=False, index=True)
    symbol_id = Column(Integer, ForeignKey("symbols.id"), nullable=True)

    # Issue metadata (mirrors the scanner's issue dict)
    rule_id = Column(String, nullable=False)
    severity = Column(String, nullable=False)   # "error" | "warning" | "info"
    message = Column(Text, nullable=False)
    file_path = Column(String, nullable=False)
    symbol_name = Column(String, nullable=True)
    symbol_type = Column(String, nullable=True)
    language = Column(String, nullable=True)
    line = Column(Integer, nullable=True)

    # AI-generated artefacts (populated async after detection)
    explanation = Column(Text, nullable=True)       # from explainer.py
    suggested_fix = Column(Text, nullable=True)     # unified diff from fixer.py
    fix_model = Column(String, nullable=True)

    # Fix lifecycle: PENDING → GENERATING → READY → APPLIED | REJECTED | FAILED
    fix_status = Column(String, nullable=False, default="PENDING", server_default="PENDING")
    fix_error = Column(Text, nullable=True)

    # GitOps & Auto-Fix tracking
    branch_name = Column(String, nullable=True)
    pr_url = Column(String, nullable=True)
    pr_id = Column(Integer, nullable=True)
    # pr_status: NONE | OPEN | MERGED | FAILED_PIPELINE
    pr_status = Column(String, nullable=False, default="NONE", server_default="NONE")
    auto_fix_attempted = Column(Integer, nullable=False, default=0, server_default="0")

    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    repo = relationship("Repo", back_populates="error_reports")
    automation_logs = relationship("AutomationLog", back_populates="error_report", cascade="all, delete-orphan")


class AutomationLog(Base):
    """
    Chronological log of every automated fix attempt and pipeline outcome.
    """
    __tablename__ = "automation_logs"

    id = Column(String, primary_key=True, default=_uuid)
    repo_id = Column(String, ForeignKey("repos.id"), nullable=False, index=True)
    error_id = Column(String, ForeignKey("error_reports.id"), nullable=True, index=True)

    # Stage: DETECTED | FIX_GENERATED | SANDBOX_PASSED | SANDBOX_FAILED | BRANCH_PUSHED | PR_OPENED | PIPELINE_PASSED | PIPELINE_FAILED | MERGED | SKIPPED
    stage = Column(String, nullable=False)
    # Outcome: SUCCESS | FAILED | INFO
    outcome = Column(String, nullable=False)
    message = Column(Text, nullable=False)
    details = Column(Text, nullable=True)

    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    repo = relationship("Repo", back_populates="automation_logs")
    error_report = relationship("ErrorReport", back_populates="automation_logs")

