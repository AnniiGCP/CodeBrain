// Shared types for the API

export interface User {
  id: string;
  github_id: string;
  github_username: string;
  github_avatar_url: string | null;
  created_at: string;
}

export type SourceType = "upload" | "github";

export type PipelineStatus =
  | "PENDING"
  | "CLONING"
  | "PARSING"
  | "EMBEDDING"
  | "ANALYZING"
  | "DETECTING_ERRORS"
  | "AUTO_FIXING"
  | "DONE"
  | "FAILED";

export interface PipelineStatusResponse {
  repo_id: string;
  pipeline_status: PipelineStatus;
  message: string;
  error: string | null;
  meta_summary: {
    total_files: number | null;
    total_symbols: number | null;
    language_dist: Record<string, number> | null;
    total_issues: number | null;
  } | null;
}

export interface RepoSummary {
  repo_id: string;
  name: string;
  source_type: SourceType;
  created_at?: string;
  file_count: number;
  pipeline_status?: PipelineStatus;
}

export interface FileNode {
  name: string;
  type: "file" | "directory";
  path?: string;
  language?: string | null;
  size?: number;
  children?: FileNode[];
}

export interface RepoFilesResponse {
  repo_id: string;
  name: string;
  source_type: SourceType;
  tree: FileNode;
  total_files: number;
}

export interface Citation {
  index: number;
  file_path: string;
  symbol_type: string;
  name: string;
  start_line: number;
  end_line: number;
  language: string | null;
  score: number;
  source_code: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations?: Citation[];
  errorReports?: ErrorReport[];
  imageUrl?: string;
  isStreaming?: boolean;
}

export type EmbedStatus = "not_started" | "running" | "done" | "error" | "already_running";

export type DocExportStatus = "not_started" | "running" | "done" | "error" | "already_running";

export interface DocFileEntry {
  path: string;
  size: number;
}

export type DocSectionStatus = "fully_generated" | "fallback" | "failed";

export interface SectionValidationInfo {
  section_number: number;
  title: string;
  filename: string;
  status: DocSectionStatus;
  has_diagram: boolean;
  warnings?: string[];
}

export interface DocValidationSummary {
  total_sections: number;
  fully_generated: number;
  fallback: number;
  failed: number;
  sections?: Record<number, SectionValidationInfo>;
}

export interface DocSectionItem {
  section_number?: number;
  filename: string;
  title: string;
  content: string;
  status?: DocSectionStatus;
  has_diagram?: boolean;
  warnings?: string[];
}

export interface MasterDocsResponse {
  repo_id: string;
  master_readme: string;
  validation_summary?: DocValidationSummary;
  sections: DocSectionItem[];
}

export interface CommitDocsResponse {
  repo_id: string;
  status: "pr_opened" | "applied_local" | "error";
  message: string;
  branch_name?: string | null;
  commit_sha?: string | null;
  pr_url?: string | null;
  pr_number?: number | null;
  pr_status?: string | null;
  auto_merge_enabled?: boolean;
}

export interface DocExportResult {
  repo_id: string;
  status: DocExportStatus;
  result?: {
    total_symbols: number;
    documented_symbols: number;
    doc_files: DocFileEntry[];
    errors: string[];
  };
  error?: string;
}

// ── Codefix types ─────────────────────────────────────────────────────────────

export interface SymbolInfo {
  id: number;
  symbol_type: string;
  name: string;
  file_path: string;
  language: string | null;
  source_code: string;
}

export interface FixResult {
  symbol_id: number;
  file_path: string;
  language: string;
  diff: string;
  model_used: string;
}

export interface ValidationResult {
  repo_id: string;
  file_path: string;
  passed: boolean;
  test_command: string;
  exit_code: number;
  output: string;
  error: string;
}

export interface ExplainResult {
  symbol_id: number;
  explanation: string;
}

// ── Voice types ───────────────────────────────────────────────────────────────

export type VoiceIntent = "ask_question" | "explain_symbol" | "generate_fix" | "generate_docs";

export interface TranscribeResponse {
  text: string;
  intent: VoiceIntent;
  target: string;
  confidence: number;
}

// ── GitOps types ──────────────────────────────────────────────────────────────

export interface ApplyFixRequest {
  diff: string;
  file_path: string;
  branch_name?: string;
  commit_message?: string;
  pr_title?: string;
  pr_body?: string;
  base_branch?: string;
}

export interface ApplyFixResponse {
  repo_id: string;
  branch_name: string;
  commit_sha: string;
  pr_url: string;
  pr_number: number | null;
  provider: "github" | "unknown";
}

// ── Error Reports (Issues tab) ────────────────────────────────────────────────

export type FixStatus =
  | "PENDING"
  | "GENERATING"
  | "READY"
  | "READY_TO_APPLY"
  | "SANDBOX_FAILED"
  | "APPLIED"
  | "APPLIED_LOCAL"
  | "OPEN"
  | "REJECTED"
  | "FAILED";

export type PRStatus = "NONE" | "OPEN" | "OPEN_AUTO_MERGE_ENABLED" | "OPEN_MANUAL_MERGE_REQUIRED" | "OPEN_NO_CI" | "MERGED" | "FAILED_PIPELINE";

export interface ErrorReport {
  id: string;
  repo_id: string;
  symbol_id: number | null;
  rule_id: string;
  severity: "error" | "warning" | "info";
  message: string;
  file_path: string;
  symbol_name: string | null;
  symbol_type: string | null;
  language: string | null;
  line: number | null;
  explanation: string | null;
  suggested_fix: string | null;
  fix_status: FixStatus;
  fix_model: string | null;
  fix_error: string | null;
  branch_name?: string | null;
  pr_url?: string | null;
  pr_id?: number | null;
  pr_status?: PRStatus;
  auto_fix_attempted?: number;
  created_at: string;
}

export interface ErrorReportsResponse {
  repo_id: string;
  total: number;
  errors: ErrorReport[];
}

export interface GenerateErrorFixResponse {
  error_id: string;
  fix_status: FixStatus;
  passed: boolean;
  explanation?: string | null;
  suggested_fix?: string | null;
  test_command: string;
  output: string;
  error: string | null;
}

export interface ApplyErrorFixResponse {
  error_id: string;
  passed: boolean;
  fix_status: FixStatus;
  pr_status?: PRStatus;
  branch_name?: string | null;
  pr_url?: string | null;
  pr_id?: number | null;
  test_command: string;
  output: string;
  error: string;
}

// ── Automation Log Types ─────────────────────────────────────────────────────

export type AutomationStage =
  | "DETECTED"
  | "FIX_GENERATED"
  | "SANDBOX_PASSED"
  | "SANDBOX_FAILED"
  | "BRANCH_PUSHED"
  | "PR_OPENED"
  | "PIPELINE_PASSED"
  | "PIPELINE_FAILED"
  | "MERGED"
  | "SKIPPED";

export interface AutomationLogEntry {
  id: string;
  error_id: string | null;
  stage: AutomationStage;
  outcome: "SUCCESS" | "FAILED" | "INFO";
  message: string;
  details: string | null;
  created_at: string | null;
}

export interface AutomationLogSummary {
  total_issues: number;
  auto_fix_attempted: number;
  sandbox_passed: number;
  sandbox_failed: number;
  prs_opened: number;
  merged: number;
  pipeline_failed: number;
}

export interface AutomationLogResponse {
  repo_id: string;
  repo_name: string;
  summary: AutomationLogSummary;
  logs: AutomationLogEntry[];
}

