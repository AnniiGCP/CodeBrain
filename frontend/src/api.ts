import type {
  User,
  RepoSummary,
  RepoFilesResponse,
  Citation,
  FixResult,
  ValidationResult,
  ExplainResult,
  TranscribeResponse,
  ApplyFixRequest,
  ApplyFixResponse,
  PipelineStatusResponse,
  ErrorReport,
  ErrorReportsResponse,
  GenerateErrorFixResponse,
  ApplyErrorFixResponse,
  DocSectionItem,
  DocValidationSummary,
  MasterDocsResponse,
  CommitDocsResponse,
  AutomationLogResponse,
} from "./types";

export const API_BASE = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

let onUnauthorizedCallback: (() => void) | null = null;

export function setOnUnauthorizedCallback(cb: () => void) {
  onUnauthorizedCallback = cb;
}

/**
 * Universal authenticated fetch helper that attaches credentials (cookies)
 * and globally catches 401 Unauthorized responses.
 */
export async function apiFetch(input: string | URL | Request, init: RequestInit = {}): Promise<Response> {
  const options: RequestInit = {
    ...init,
    credentials: init.credentials ?? "include",
  };
  const res = await fetch(input, options);
  if (res.status === 401) {
    if (onUnauthorizedCallback) {
      onUnauthorizedCallback();
    }
  }
  return res;
}

// ── Auth & Identity ──────────────────────────────────────────────────────────

export async function getCurrentUser(): Promise<User | null> {
  const res = await apiFetch(`${API_BASE}/me`);
  if (res.status === 401) return null;
  if (!res.ok) {
    throw new Error(`Failed to fetch current user: ${res.statusText}`);
  }
  return res.json();
}

export async function logout(): Promise<void> {
  await apiFetch(`${API_BASE}/logout`, { method: "POST" });
}

export async function devLogin(username = "dev_user"): Promise<User> {
  const res = await apiFetch(`${API_BASE}/auth/dev-login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      github_id: `dev_${username.toLowerCase()}`,
      github_username: username,
      github_avatar_url: `https://github.com/${username}.png`,
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "Dev login failed");
  }
  const data = await res.json();
  return data.user;
}

// ── Repos ────────────────────────────────────────────────────────────────────

export async function fetchRepos(): Promise<RepoSummary[]> {
  const res = await apiFetch(`${API_BASE}/repos/`);
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function uploadRepo(file: File): Promise<RepoSummary> {
  const form = new FormData();
  form.append("file", file);
  const res = await apiFetch(`${API_BASE}/repos/upload`, {
    method: "POST",
    body: form,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "Upload failed");
  }
  return res.json();
}

export async function connectGithubRepo(
  url: string,
  accessToken?: string
): Promise<RepoSummary> {
  const res = await apiFetch(`${API_BASE}/repos/github`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url, access_token: accessToken || undefined }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "Clone failed");
  }
  return res.json();
}

export async function fetchRepoFiles(repoId: string): Promise<RepoFilesResponse> {
  const res = await apiFetch(`${API_BASE}/repos/${repoId}/files`);
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function deleteRepo(repoId: string): Promise<void> {
  const res = await apiFetch(`${API_BASE}/repos/${repoId}`, { method: "DELETE" });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "Delete failed");
  }
}

// ── Pipeline ──────────────────────────────────────────────────────────────────

export async function fetchPipelineStatus(repoId: string): Promise<PipelineStatusResponse> {
  const res = await apiFetch(`${API_BASE}/repos/${repoId}/pipeline-status`);
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function retriggerPipeline(repoId: string): Promise<{ status: string }> {
  const res = await apiFetch(`${API_BASE}/repos/${repoId}/pipeline/run`, { method: "POST" });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "Pipeline retrigger failed");
  }
  return res.json();
}

export async function triggerEmbed(repoId: string): Promise<{ status: string }> {
  const res = await apiFetch(`${API_BASE}/repos/${repoId}/embed`, { method: "POST" });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "Embed failed");
  }
  return res.json();
}

export async function fetchEmbedStatus(
  repoId: string
): Promise<{ status: string; stats?: unknown; error?: string }> {
  const res = await apiFetch(`${API_BASE}/repos/${repoId}/embed/status`);
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function searchRepo(
  repoId: string,
  query: string,
  topK = 8
): Promise<{ repo_id: string; query: string; results: any[] }> {
  const res = await apiFetch(`${API_BASE}/repos/${repoId}/search`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ query, top_k: topK }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "Search failed");
  }
  return res.json();
}

// ── RAG streaming ask ────────────────────────────────────────────────────────

export interface AskStreamCallbacks {
  onCitations: (citations: Citation[]) => void;
  onErrorReports?: (reports: ErrorReport[]) => void;
  onToken: (token: string) => void;
  onDone: () => void;
  onError: (err: string) => void;
}

/**
 * Streams the /ask response. Parses the leading [CONTEXT] metadata line,
 * fires onCitations() and onErrorReports() once, then fires onToken() for every subsequent chunk.
 * Supports optional imageFile attachment for vision diagnosis.
 */
export async function streamAsk(
  repoId: string,
  query: string,
  topK: number,
  callbacks: AskStreamCallbacks,
  imageFile?: File | Blob
): Promise<void> {
  let fetchOptions: RequestInit;

  if (imageFile) {
    const formData = new FormData();
    formData.append("query", query);
    formData.append("top_k", String(topK));
    formData.append("image", imageFile);
    fetchOptions = {
      method: "POST",
      body: formData,
    };
  } else {
    fetchOptions = {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, top_k: topK }),
    };
  }

  const res = await apiFetch(`${API_BASE}/repos/${repoId}/ask`, fetchOptions);

  if (!res.ok || !res.body) {
    const text = await res.text().catch(() => res.statusText);
    callbacks.onError(text);
    return;
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let citationsParsed = false;

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });

      // Process the buffer line-by-line — handle citations envelope then free text
      let newlineIdx: number;
      while ((newlineIdx = buffer.indexOf("\n")) !== -1) {
        const line = buffer.slice(0, newlineIdx);
        buffer = buffer.slice(newlineIdx + 1);

        if (!citationsParsed && line.startsWith("data: [CONTEXT]")) {
          try {
            const jsonStr = line.slice("data: [CONTEXT]".length).trim();
            const meta = JSON.parse(jsonStr) as { citations?: Citation[]; error_reports?: ErrorReport[] };
            if (meta.citations) callbacks.onCitations(meta.citations);
            if (meta.error_reports && callbacks.onErrorReports) {
              callbacks.onErrorReports(meta.error_reports);
            }
          } catch {
            // malformed metadata — skip
          }
          citationsParsed = true;
          continue;
        }

        if (line) {
          callbacks.onToken(line);
        }
      }

      // Flush remaining buffer (no trailing newline yet)
      if (buffer && citationsParsed) {
        callbacks.onToken(buffer);
        buffer = "";
      }
    }
  } finally {
    reader.releaseLock();
    callbacks.onDone();
  }
}

// ── Codefix ───────────────────────────────────────────────────────────────────

export async function explainSymbol(symbolId: number): Promise<ExplainResult> {
  const res = await apiFetch(`${API_BASE}/symbols/${symbolId}/explain`, { method: "POST" });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "Explain failed");
  }
  return res.json();
}

export async function generateFix(
  symbolId: number,
  issueDescription: string
): Promise<FixResult> {
  const res = await apiFetch(`${API_BASE}/symbols/${symbolId}/fix`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ issue_description: issueDescription }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "Fix generation failed");
  }
  return res.json();
}

export async function validatePatch(
  repoId: string,
  filePath: string,
  diff: string
): Promise<ValidationResult> {
  const res = await apiFetch(`${API_BASE}/repos/${repoId}/validate-patch`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ file_path: filePath, diff }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "Validation failed");
  }
  return res.json();
}

// ── Voice ─────────────────────────────────────────────────────────────────────

/**
 * Send a recorded audio Blob to the backend /voice/transcribe endpoint.
 * Returns the transcribed text plus intent classification metadata.
 */
export async function transcribeAudio(audioBlob: Blob, filename = "audio.webm"): Promise<TranscribeResponse> {
  const form = new FormData();
  form.append("audio", audioBlob, filename);
  const res = await apiFetch(`${API_BASE}/voice/transcribe`, {
    method: "POST",
    body: form,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "Transcription failed");
  }
  return res.json();
}

// ── GitOps — apply fix as branch + PR ─────────────────────────────────────────

export async function applyFix(repoId: string, request: ApplyFixRequest): Promise<ApplyFixResponse> {
  const res = await apiFetch(`${API_BASE}/repos/${repoId}/apply-fix`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "Apply fix failed");
  }
  return res.json();
}

// ── DocGen ───────────────────────────────────────────────────────────────────

export async function generateReadme(repoId: string): Promise<{ repo_id: string; readme: string }> {
  const res = await apiFetch(`${API_BASE}/repos/${repoId}/docs/readme`, { method: "POST" });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "README generation failed");
  }
  return res.json();
}

export async function generateMasterDocs(repoId: string): Promise<MasterDocsResponse> {
  const res = await apiFetch(`${API_BASE}/repos/${repoId}/docs/master`, { method: "POST" });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "Master documentation generation failed");
  }
  return res.json();
}

export async function fetchDocSections(repoId: string): Promise<{
  repo_id: string;
  has_docs: boolean;
  master_content: string;
  sections: DocSectionItem[];
  validation_summary?: DocValidationSummary;
}> {
  const res = await apiFetch(`${API_BASE}/repos/${repoId}/docs/sections`);
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function triggerDocExport(repoId: string): Promise<{ repo_id: string; status: string }> {
  const res = await apiFetch(`${API_BASE}/repos/${repoId}/docs/export`, { method: "POST" });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "Doc export failed");
  }
  return res.json();
}

export async function fetchDocExportStatus(repoId: string): Promise<{
  repo_id: string;
  status: string;
  result?: { total_symbols: number; documented_symbols: number; doc_files: { path: string; size: number }[]; errors: string[] };
  error?: string;
}> {
  const res = await apiFetch(`${API_BASE}/repos/${repoId}/docs/export/status`);
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export function getDocDownloadUrl(repoId: string): string {
  return `${API_BASE}/repos/${repoId}/docs/download/zip`;
}

export function getFormatDownloadUrl(repoId: string, format: "pdf" | "md" | "zip"): string {
  return `${API_BASE}/repos/${repoId}/docs/download/${format}`;
}

export async function commitDocsToRepo(repoId: string): Promise<CommitDocsResponse> {
  const res = await apiFetch(`${API_BASE}/repos/${repoId}/docs/commit-to-repo`, {
    method: "POST",
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "Failed to commit documentation to repository");
  }
  return res.json();
}

// ── Error Reports (Issues tab) ────────────────────────────────────────────────

export async function fetchErrorReports(
  repoId: string,
  severity?: string,
  fixStatus?: string,
): Promise<ErrorReportsResponse> {
  const params = new URLSearchParams();
  if (severity) params.set("severity", severity);
  if (fixStatus) params.set("fix_status", fixStatus);
  const qs = params.toString() ? `?${params.toString()}` : "";
  const res = await apiFetch(`${API_BASE}/repos/${repoId}/errors${qs}`);
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function generateErrorFix(
  repoId: string,
  errorId: string,
): Promise<GenerateErrorFixResponse> {
  const res = await apiFetch(`${API_BASE}/repos/${repoId}/errors/${errorId}/generate-fix`, {
    method: "POST",
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "Generate fix failed");
  }
  return res.json();
}

export async function applyErrorFix(
  repoId: string,
  errorId: string,
): Promise<ApplyErrorFixResponse> {
  const res = await apiFetch(`${API_BASE}/repos/${repoId}/errors/${errorId}/apply-fix`, {
    method: "POST",
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "Apply fix failed");
  }
  return res.json();
}

export async function rejectErrorFix(
  repoId: string,
  errorId: string,
): Promise<{ error_id: string; fix_status: string }> {
  const res = await apiFetch(`${API_BASE}/repos/${repoId}/errors/${errorId}/reject`, {
    method: "POST",
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "Reject failed");
  }
  return res.json();
}

export async function regenerateErrorFix(
  repoId: string,
  errorId: string,
): Promise<{ error_id: string; status: string }> {
  const res = await apiFetch(`${API_BASE}/repos/${repoId}/errors/${errorId}/regenerate`, {
    method: "POST",
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "Regenerate failed");
  }
  return res.json();
}

// ── Automation Log ───────────────────────────────────────────────────────────

export async function fetchAutomationLog(repoId: string): Promise<AutomationLogResponse> {
  const res = await apiFetch(`${API_BASE}/repos/${repoId}/automation-log`);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail ?? "Failed to fetch automation log");
  }
  return res.json();
}
