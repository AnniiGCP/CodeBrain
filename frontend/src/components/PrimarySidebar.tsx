import type { FC } from "react";
import { useState } from "react";
import {
  FolderPlus,
  ChevronRight,
  ChevronDown,
  RefreshCw,
  Trash2,
  GitPullRequest,
  AlertCircle,
  AlertTriangle,
  Search as SearchIcon,
  Wand2,
  ExternalLink,
  BookOpen,
} from "lucide-react";
import type {
  RepoSummary,
  FileNode,
  ErrorReport,
} from "../types";
import { searchRepo } from "../api";
import FileTree from "./FileTree";

interface PrimarySidebarProps {
  activeTab: "explorer" | "search" | "git" | "issues" | "docs" | null;
  repos: RepoSummary[];
  activeRepo: RepoSummary | null;
  onSelectRepo: (repo: RepoSummary) => void;
  onDeleteRepo: (repo: RepoSummary) => void;
  onOpenConnectModal: () => void;
  onRetryPipeline: () => void;
  fileTree: FileNode[];
  onSelectFile: (path: string, line?: number) => void;
  errors: ErrorReport[];
  onTriggerFix: (error: ErrorReport) => void;
  docSections: any[];
  onSelectDocSection: (section: any) => void;
  onOpenPR: () => void;
}

const PrimarySidebar: FC<PrimarySidebarProps> = ({
  activeTab,
  repos,
  activeRepo,
  onSelectRepo,
  onDeleteRepo,
  onOpenConnectModal,
  onRetryPipeline,
  fileTree,
  onSelectFile,
  errors,
  onTriggerFix,
  docSections,
  onSelectDocSection,
  onOpenPR,
}) => {
  if (!activeTab) return null;

  // Search view state
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<any[]>([]);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState("");

  const handleSearchSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeRepo || !searchQuery.trim()) return;
    setSearching(true);
    setSearchError("");
    try {
      const res = await searchRepo(activeRepo.repo_id, searchQuery.trim(), 12);
      setSearchResults(res.results || []);
    } catch (err: any) {
      setSearchError(err.message || "Search failed.");
    } finally {
      setSearching(false);
    }
  };

  // Group errors by file
  const errorsByFile: Record<string, ErrorReport[]> = {};
  for (const err of errors) {
    const file = err.file_path || "General";
    if (!errorsByFile[file]) errorsByFile[file] = [];
    errorsByFile[file].push(err);
  }

  // Expanded files in problems tree
  const [expandedFiles, setExpandedFiles] = useState<Record<string, boolean>>({});
  const toggleFileExpand = (file: string) => {
    setExpandedFiles((prev) => ({ ...prev, [file]: !prev[file] }));
  };

  // File tree wrapper
  const rootNode: FileNode = {
    name: activeRepo?.name || "root",
    type: "directory",
    children: fileTree,
  };

  return (
    <div className="h-full w-full bg-[#252526] text-[#cccccc] flex flex-col select-none overflow-hidden border-r border-[#1e1e1e]">
      {/* ── 1. EXPLORER SIDEBAR ─────────────────────────────────────────── */}
      {activeTab === "explorer" && (
        <div className="flex flex-col h-full">
          {/* Header */}
          <div className="px-4 py-2.5 flex items-center justify-between text-xs font-semibold uppercase tracking-wider text-[#858585] border-b border-[#3c3c3c]">
            <span>Explorer</span>
            <button
              onClick={onOpenConnectModal}
              title="Connect New Repository"
              className="p-1 hover:text-white hover:bg-[#333333] rounded transition-colors text-[#cccccc]"
            >
              <FolderPlus size={16} />
            </button>
          </div>

          {/* Connected Repositories Selector */}
          <div className="p-3 border-b border-[#3c3c3c] bg-[#1e1e1e]/40">
            <div className="text-[11px] font-semibold text-[#858585] uppercase mb-1.5 flex items-center justify-between">
              <span>Repository</span>
              <span className="text-[10px] lowercase text-[#007acc]">{repos.length} loaded</span>
            </div>
            {repos.length === 0 ? (
              <button
                onClick={onOpenConnectModal}
                className="w-full py-1.5 px-2.5 text-xs bg-[#007acc] hover:bg-[#0098ff] text-white rounded font-medium flex items-center justify-center gap-1.5 transition-colors"
              >
                <FolderPlus size={14} /> Connect Repo
              </button>
            ) : (
              <div className="flex flex-col gap-1.5">
                <select
                  value={activeRepo?.repo_id || ""}
                  onChange={(e) => {
                    const r = repos.find((repo) => repo.repo_id === e.target.value);
                    if (r) onSelectRepo(r);
                  }}
                  className="w-full bg-[#3c3c3c] text-white text-xs px-2.5 py-1.5 rounded border border-[#555555] focus:outline-none focus:border-[#007acc]"
                >
                  {repos.map((r) => (
                    <option key={r.repo_id} value={r.repo_id}>
                      {r.source_type === "github" ? "🐙" : "📦"} {r.name}
                    </option>
                  ))}
                </select>

                {/* Active Repo Actions & Pipeline State */}
                {activeRepo && (
                  <div className="flex items-center justify-between text-[11px] text-[#858585] px-0.5">
                    <span className="flex items-center gap-1">
                      <span
                        className={`w-2 h-2 rounded-full ${
                          activeRepo.pipeline_status === "DONE"
                            ? "bg-green-500"
                            : activeRepo.pipeline_status === "FAILED"
                            ? "bg-red-500"
                            : "bg-yellow-500 animate-pulse"
                        }`}
                      />
                      {activeRepo.pipeline_status || "PENDING"}
                    </span>
                    <div className="flex items-center gap-2">
                      <button
                        onClick={onRetryPipeline}
                        title="Re-run pipeline"
                        className="hover:text-white"
                      >
                        <RefreshCw size={12} />
                      </button>
                      <button
                        onClick={() => onDeleteRepo(activeRepo)}
                        title="Delete repository"
                        className="hover:text-red-400"
                      >
                        <Trash2 size={12} />
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* File Tree */}
          <div className="flex-1 overflow-y-auto p-2">
            <div className="text-[11px] font-semibold text-[#858585] uppercase px-2 py-1 mb-1">
              Files ({fileTree.length})
            </div>
            {fileTree.length > 0 ? (
              <FileTree tree={rootNode} onSelectFile={(path) => onSelectFile(path)} />
            ) : (
              <div className="p-4 text-center text-xs text-[#858585]">
                {activeRepo ? "No files indexed yet." : "Connect a repository to explore files."}
              </div>
            )}
          </div>
        </div>
      )}

      {/* ── 2. SEARCH SIDEBAR ───────────────────────────────────────────── */}
      {activeTab === "search" && (
        <div className="flex flex-col h-full">
          <div className="px-4 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#858585] border-b border-[#3c3c3c]">
            Semantic Code Search
          </div>
          <div className="p-3 border-b border-[#3c3c3c]">
            <form onSubmit={handleSearchSubmit} className="relative">
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search symbols or functions…"
                className="w-full bg-[#3c3c3c] text-white text-xs pl-8 pr-3 py-1.5 rounded border border-[#555555] focus:outline-none focus:border-[#007acc]"
              />
              <SearchIcon size={14} className="absolute left-2.5 top-2 text-[#858585]" />
            </form>
          </div>

          <div className="flex-1 overflow-y-auto p-2">
            {searching && (
              <div className="p-4 text-center text-xs text-[#858585] animate-pulse">
                Searching vector index…
              </div>
            )}
            {searchError && (
              <div className="p-3 text-xs text-red-400 bg-red-950/30 rounded border border-red-900/50">
                {searchError}
              </div>
            )}
            {!searching && searchResults.length > 0 && (
              <div className="space-y-1">
                <div className="text-[11px] text-[#858585] uppercase px-2 py-1">
                  {searchResults.length} Results Found
                </div>
                {searchResults.map((r, idx) => (
                  <div
                    key={idx}
                    onClick={() => onSelectFile(r.file_path, r.start_line || 1)}
                    className="p-2 hover:bg-[#2a2d2e] rounded cursor-pointer border border-transparent hover:border-[#3c3c3c] transition-colors"
                  >
                    <div className="flex items-center justify-between text-xs font-medium text-white mb-0.5">
                      <span className="truncate">{r.name || r.symbol_type}</span>
                      <span className="text-[10px] text-[#007acc] font-mono">
                        {Math.round((r.score || 0) * 100)}% match
                      </span>
                    </div>
                    <p className="text-[11px] text-[#858585] truncate font-mono">
                      {r.file_path}:{r.start_line || 1}
                    </p>
                    {r.source_code && (
                      <pre className="text-[10px] text-gray-400 bg-[#1e1e1e] p-1.5 rounded mt-1.5 overflow-x-hidden line-clamp-2 font-mono">
                        {r.source_code.trim()}
                      </pre>
                    )}
                  </div>
                ))}
              </div>
            )}
            {!searching && searchResults.length === 0 && !searchError && (
              <div className="p-4 text-center text-xs text-[#858585]">
                {activeRepo ? "Enter a query to search embedded symbols." : "Connect a repo first."}
              </div>
            )}
          </div>
        </div>
      )}

      {/* ── 3. SOURCE CONTROL SIDEBAR ───────────────────────────────────── */}
      {activeTab === "git" && (
        <div className="flex flex-col h-full">
          <div className="px-4 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#858585] border-b border-[#3c3c3c] flex items-center justify-between">
            <span>Source Control</span>
            <span className="text-[11px] text-[#007acc]">GitOps</span>
          </div>

          <div className="p-3 border-b border-[#3c3c3c]">
            <div className="text-xs text-white font-medium mb-1">
              {activeRepo ? activeRepo.name : "No repository active"}
            </div>
            <p className="text-[11px] text-[#858585] mb-3">
              Branch: <span className="font-mono text-white">main</span>
            </p>
            <button
              onClick={onOpenPR}
              disabled={!activeRepo}
              className="w-full py-1.5 px-3 bg-[#007acc] hover:bg-[#0098ff] disabled:opacity-50 text-white rounded text-xs font-medium flex items-center justify-center gap-1.5 transition-colors"
            >
              <GitPullRequest size={14} /> Open Pull Request
            </button>
          </div>

          <div className="flex-1 overflow-y-auto p-3">
            <div className="text-[11px] font-semibold text-[#858585] uppercase mb-2">
              Ready & Applied Fixes
            </div>
            {errors.filter((e) => ["READY_TO_APPLY", "APPLIED", "APPLIED_LOCAL", "OPEN"].includes(e.fix_status)).length > 0 ? (
              <div className="space-y-1.5">
                {errors
                  .filter((e) => ["READY_TO_APPLY", "APPLIED", "APPLIED_LOCAL", "OPEN"].includes(e.fix_status))
                  .map((e) => (
                    <div
                      key={e.id}
                      className="p-2 rounded bg-[#1e1e1e] border border-[#3c3c3c] text-xs"
                    >
                      <div className="flex items-center justify-between mb-1">
                        <span className="font-medium text-white truncate">{e.file_path}</span>
                        <span
                          className={`text-[10px] px-1.5 py-0.5 rounded font-mono font-bold ${
                            e.fix_status === "OPEN"
                              ? "bg-purple-900/60 text-purple-300"
                              : e.fix_status.startsWith("APPLIED")
                              ? "bg-green-900/60 text-green-300"
                              : "bg-blue-900/60 text-blue-300"
                          }`}
                        >
                          {e.fix_status}
                        </span>
                      </div>
                      <p className="text-[11px] text-gray-400 line-clamp-1">{e.message}</p>
                      {e.pr_url && (
                        <a
                          href={e.pr_url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 text-[11px] text-[#007acc] hover:underline mt-1"
                        >
                          <ExternalLink size={10} /> View PR #{e.pr_id}
                        </a>
                      )}
                    </div>
                  ))}
              </div>
            ) : (
              <div className="text-xs text-[#858585] text-center p-4">
                No active pull requests or pending patches.
              </div>
            )}
          </div>
        </div>
      )}

      {/* ── 4. ISSUES / PROBLEMS TREE ───────────────────────────────────── */}
      {activeTab === "issues" && (
        <div className="flex flex-col h-full">
          <div className="px-4 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#858585] border-b border-[#3c3c3c] flex items-center justify-between">
            <span>Problems</span>
            <span className="text-[11px] text-orange-400">{errors.length} Issues</span>
          </div>

          <div className="flex-1 overflow-y-auto p-2">
            {Object.keys(errorsByFile).length === 0 ? (
              <div className="p-6 text-center text-xs text-[#858585]">
                {activeRepo ? "No problems detected in codebase ✓" : "Connect a repository to scan issues."}
              </div>
            ) : (
              <div className="space-y-1">
                {Object.entries(errorsByFile).map(([filePath, fileErrors]) => {
                  const isExpanded = expandedFiles[filePath] ?? true;
                  return (
                    <div key={filePath} className="border-b border-[#333333]/50 pb-1">
                      {/* File Header */}
                      <button
                        onClick={() => toggleFileExpand(filePath)}
                        className="w-full flex items-center gap-1.5 py-1 px-1.5 hover:bg-[#2a2d2e] rounded text-left text-xs font-medium text-[#cccccc]"
                      >
                        {isExpanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                        <span className="truncate flex-1 font-mono text-[11px]">{filePath}</span>
                        <span className="bg-[#3c3c3c] text-[10px] text-gray-300 font-bold px-1.5 py-0.2 rounded-full">
                          {fileErrors.length}
                        </span>
                      </button>

                      {/* File Errors List */}
                      {isExpanded && (
                        <div className="pl-4 pr-1 py-1 space-y-1.5">
                          {fileErrors.map((err) => (
                            <div
                              key={err.id}
                              className="p-2 rounded bg-[#1e1e1e] hover:bg-[#202324] border border-[#3c3c3c] text-xs transition-colors"
                            >
                              <div className="flex items-start gap-1.5 justify-between">
                                <div
                                  onClick={() => onSelectFile(err.file_path, err.line || 1)}
                                  className="cursor-pointer flex-1"
                                >
                                  <div className="flex items-center gap-1 text-[11px] font-semibold text-white">
                                    {err.severity === "error" ? (
                                      <AlertCircle size={12} className="text-red-400 shrink-0" />
                                    ) : (
                                      <AlertTriangle size={12} className="text-yellow-400 shrink-0" />
                                    )}
                                    <span>Line {err.line || "?"}</span>
                                    <span className="text-[#858585] font-mono text-[10px]">
                                      [{err.rule_id}]
                                    </span>
                                  </div>
                                  <p className="text-[11px] text-gray-300 mt-1 leading-snug">
                                    {err.message}
                                  </p>
                                </div>
                                <button
                                  onClick={() => onTriggerFix(err)}
                                  title="Generate & Review Fix"
                                  className="px-2 py-1 bg-[#007acc] hover:bg-[#0098ff] text-white rounded text-[11px] font-medium shrink-0 flex items-center gap-1 transition-colors"
                                >
                                  <Wand2 size={12} /> Fix it
                                </button>
                              </div>
                              {err.explanation && (
                                <p className="text-[10px] text-gray-400 mt-1.5 border-t border-[#333333] pt-1 leading-tight line-clamp-2">
                                  💡 {err.explanation}
                                </p>
                              )}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}

      {/* ── 5. DOCUMENTATION TREE ───────────────────────────────────────── */}
      {activeTab === "docs" && (
        <div className="flex flex-col h-full">
          <div className="px-4 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#858585] border-b border-[#3c3c3c]">
            Documentation Suite
          </div>

          <div className="flex-1 overflow-y-auto p-2">
            {docSections.length === 0 ? (
              <div className="p-6 text-center text-xs text-[#858585]">
                {activeRepo
                  ? "No doc sections generated yet. Trigger from Command Palette or Docs panel."
                  : "Connect a repository first."}
              </div>
            ) : (
              <div className="space-y-1">
                {docSections.map((sec) => (
                  <button
                    key={sec.section_number}
                    onClick={() => onSelectDocSection(sec)}
                    className="w-full p-2 hover:bg-[#2a2d2e] rounded flex items-center justify-between text-left text-xs transition-colors border border-transparent hover:border-[#3c3c3c]"
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <BookOpen size={14} className="text-[#007acc] shrink-0" />
                      <span className="truncate text-[#cccccc] font-medium">
                        {sec.section_number}. {sec.title}
                      </span>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      {sec.has_diagram && (
                        <span className="text-[9px] bg-purple-900/60 text-purple-300 px-1 rounded font-bold">
                          Diagram
                        </span>
                      )}
                      <span
                        className={`w-2 h-2 rounded-full ${
                          sec.status === "fully_generated"
                            ? "bg-green-500"
                            : sec.status === "fallback"
                            ? "bg-yellow-500"
                            : "bg-red-500"
                        }`}
                        title={sec.status}
                      />
                    </div>
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};

export default PrimarySidebar;
