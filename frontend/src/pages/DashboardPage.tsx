import { useState, useEffect, useCallback, useRef } from "react";
import type {
  RepoSummary,
  FileNode,
  Citation,
  FixResult,
  PipelineStatusResponse,
  ErrorReport,
  User,
} from "../types";
import {
  fetchRepos,
  fetchRepoFiles,
  deleteRepo,
  fetchPipelineStatus,
  retriggerPipeline,
  fetchErrorReports,
  generateErrorFix,
  applyErrorFix,
  fetchDocSections,
  generateMasterDocs,
  applyFix,
} from "../api";
import ConnectRepoModal from "../components/ConnectRepoModal";
import ActivityBar from "../components/ActivityBar";
import type { SidebarTab } from "../components/ActivityBar";
import PrimarySidebar from "../components/PrimarySidebar";
import EditorArea from "../components/EditorArea";
import type { EditorTab } from "../components/EditorArea";
import BottomPanel from "../components/BottomPanel";
import type { BottomTabType } from "../components/BottomPanel";
import StatusBar from "../components/StatusBar";
import CommandPalette from "../components/CommandPalette";
import type { CommandItem } from "../components/CommandPalette";
import ChatPanel from "../components/ChatPanel";
import Navigation from "../components/Navigation";
import {
  FolderPlus,
  RefreshCw,
  BookOpen,
  Search,
  AlertTriangle,
  ListOrdered,
  LogOut,
  ChevronRight,
  ChevronLeft,
  MessageSquare
} from "lucide-react";
import { useNavigate } from "react-router-dom";

interface DashboardPageProps {
  user: User;
  onLogout: () => void;
}

export default function DashboardPage({ user, onLogout }: DashboardPageProps) {
  const navigate = useNavigate();

  // Repos state
  const [repos, setRepos] = useState<RepoSummary[]>([]);
  const [activeRepo, setActiveRepo] = useState<RepoSummary | null>(null);
  const [fileTree, setFileTree] = useState<FileNode[]>([]);
  const [showConnectModal, setShowConnectModal] = useState(false);

  // Pipeline state map
  const [pipelineStatuses, setPipelineStatuses] = useState<Record<string, PipelineStatusResponse>>({});
  const pollingRef = useRef<Record<string, ReturnType<typeof setInterval>>>({});

  // Layout states
  const [activeSidebarTab, setActiveSidebarTab] = useState<SidebarTab>("explorer");
  const [sidebarWidth] = useState(280);
  const [rightPanelWidth] = useState(380);
  const [bottomPanelHeight] = useState(200);
  const [isRightPanelOpen, setIsRightPanelOpen] = useState(true);
  const [isBottomPanelOpen, setIsBottomPanelOpen] = useState(true);
  const [activeBottomTab, setActiveBottomTab] = useState<BottomTabType>("problems");

  // Multi-tab Editor state
  const [tabs, setTabs] = useState<EditorTab[]>([]);
  const [activeTabId, setActiveTabId] = useState<string | null>(null);

  // Issues & Doc state
  const [errors, setErrors] = useState<ErrorReport[]>([]);
  const [docSections, setDocSections] = useState<any[]>([]);
  const [terminalLogs, setTerminalLogs] = useState<{
    command?: string;
    output?: string;
    passed?: boolean;
    error?: string;
  } | null>(null);
  const [isApplyingFix, setIsApplyingFix] = useState(false);
  const [aiActive, setAiActive] = useState(false);

  // Command Palette
  const [isCommandPaletteOpen, setIsCommandPaletteOpen] = useState(false);

  // 2. Polling helper for pipeline status
  const startPolling = useCallback((repoId: string) => {
    if (pollingRef.current[repoId]) return;

    pollingRef.current[repoId] = setInterval(async () => {
      try {
        const s = await fetchPipelineStatus(repoId);
        setPipelineStatuses((prev) => ({ ...prev, [repoId]: s }));

        if (["DONE", "FAILED"].includes(s.pipeline_status)) {
          clearInterval(pollingRef.current[repoId]);
          delete pollingRef.current[repoId];

          // Refresh errors and docs when pipeline completes
          if (s.pipeline_status === "DONE") {
            fetchErrorReports(repoId)
              .then((res) => setErrors(res.errors || []))
              .catch(() => {});
            fetchDocSections(repoId)
              .then((res) => setDocSections(res.sections || []))
              .catch(() => {});
          }
        }
      } catch {
        // ignore transient network errors
      }
    }, 2000);
  }, []);

  // 3. Load repos
  useEffect(() => {
    fetchRepos()
      .then((list) => {
        setRepos(list);
        if (list.length > 0 && !activeRepo) {
          setActiveRepo(list[0]);
        }
        list.forEach((r) => {
          if (r.pipeline_status && !["DONE", "FAILED"].includes(r.pipeline_status)) {
            startPolling(r.repo_id);
          }
        });
      })
      .catch((err) => console.error("Failed to load repos:", err));

    return () => {
      Object.values(pollingRef.current).forEach(clearInterval);
    };
  }, [startPolling]);

  // 4. Load active repo files, errors, and docs
  useEffect(() => {
    if (!activeRepo) {
      setFileTree([]);
      setErrors([]);
      setDocSections([]);
      return;
    }

    const repoId = activeRepo.repo_id;

    // Fetch files
    fetchRepoFiles(repoId)
      .then((data) => {
        const nodes = Array.isArray(data.tree)
          ? data.tree
          : data.tree?.children || [data.tree];
        setFileTree(nodes);
      })
      .catch(console.error);

    // Fetch errors
    fetchErrorReports(repoId)
      .then((res) => setErrors(res.errors || []))
      .catch(() => setErrors([]));

    // Fetch docs
    fetchDocSections(repoId)
      .then((res) => setDocSections(res.sections || []))
      .catch(() => setDocSections([]));

    // Fetch pipeline status
    fetchPipelineStatus(repoId)
      .then((s) => {
        setPipelineStatuses((prev) => ({ ...prev, [repoId]: s }));
        if (!["DONE", "FAILED"].includes(s.pipeline_status)) {
          startPolling(repoId);
        }
      })
      .catch(console.error);
  }, [activeRepo, startPolling]);

  // 5. Global Keyboard Shortcuts (Ctrl+B, Ctrl+J, Ctrl+Shift+P)
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "p") {
        e.preventDefault();
        setIsCommandPaletteOpen((prev) => !prev);
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "b") {
        e.preventDefault();
        setActiveSidebarTab((prev) => (prev ? null : "explorer"));
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "j") {
        e.preventDefault();
        setIsBottomPanelOpen((prev) => !prev);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  // ── Tab Management Helpers ──────────────────────────────────────────────────

  const openFileTab = useCallback((filePath: string, line?: number, content = "") => {
    const id = `file:${filePath}`;
    setTabs((prev) => {
      const existing = prev.find((t) => t.id === id);
      if (existing) {
        return prev.map((t) => (t.id === id ? { ...t, targetLine: line } : t));
      }
      return [
        ...prev,
        {
          id,
          type: "file",
          title: filePath.split("/").pop() || filePath,
          filePath,
          content: content || `// ${filePath}\n// Loaded from repository index\n`,
          targetLine: line,
        },
      ];
    });
    setActiveTabId(id);
  }, []);

  const openDocTab = useCallback((section: any) => {
    const id = `doc:${section.section_number}`;
    setTabs((prev) => {
      const existing = prev.find((t) => t.id === id);
      if (existing) return prev;
      return [
        ...prev,
        {
          id,
          type: "doc",
          title: `${section.section_number}. ${section.title}`,
          docSection: section,
          content: section.content,
        },
      ];
    });
    setActiveTabId(id);
  }, []);

  const openDiffTab = useCallback((diff: string, title: string, errorId?: string, fixResult?: FixResult) => {
    const id = `diff:${errorId || Date.now()}`;
    setTabs((prev) => {
      const existing = prev.find((t) => t.id === id);
      if (existing) return prev;
      return [
        ...prev,
        {
          id,
          type: "diff",
          title: `Diff: ${title}`,
          diff,
          errorId,
          fixResult,
        },
      ];
    });
    setActiveTabId(id);
  }, []);

  const handleCloseTab = useCallback((id: string) => {
    setTabs((prev) => {
      const filtered = prev.filter((t) => t.id !== id);
      if (activeTabId === id) {
        setActiveTabId(filtered.length > 0 ? filtered[filtered.length - 1].id : null);
      }
      return filtered;
    });
  }, [activeTabId]);

  // ── Actions & Handlers ──────────────────────────────────────────────────────

  const handleTriggerFix = async (err: ErrorReport) => {
    if (!activeRepo) return;
    const repoId = activeRepo.repo_id;
    setAiActive(true);
    setIsBottomPanelOpen(true);
    setActiveBottomTab("terminal");
    try {
      const res = await generateErrorFix(repoId, err.id);
      setTerminalLogs({
        command: res.test_command || "pytest sandbox validation",
        output: res.output || "Fix generated and validated in sandbox container.",
        passed: res.passed,
        error: res.error || undefined,
      });
      // Refresh error item in list
      setErrors((prev) =>
        prev.map((item) =>
          item.id === err.id
            ? {
                ...item,
                fix_status: res.fix_status,
                explanation: res.explanation ?? null,
                suggested_fix: res.suggested_fix ?? null,
              }
            : item
        )
      );
      // Open diff tab
      openDiffTab(res.suggested_fix || "", err.file_path || "Patch", err.id, {
        symbol_id: err.symbol_id || 0,
        file_path: err.file_path,
        language: err.language || "python",
        diff: res.suggested_fix || "",
        model_used: "router",
      });
    } catch (e: any) {
      setTerminalLogs({
        command: "generate-fix",
        output: "",
        passed: false,
        error: e.message || "Failed to generate fix",
      });
    } finally {
      setAiActive(false);
    }
  };

  const handleApplyFix = async (fix: FixResult, errorId?: string) => {
    if (!activeRepo) return;
    const repoId = activeRepo.repo_id;
    setIsApplyingFix(true);
    try {
      if (errorId) {
        const res = await applyErrorFix(repoId, errorId);
        setTerminalLogs({
          command: "apply-fix & git commit",
          output: res.output || `Fix applied successfully. Status: ${res.fix_status}`,
          passed: res.passed,
          error: res.error || undefined,
        });
        setErrors((prev) =>
          prev.map((e) =>
            e.id === errorId
              ? { ...e, fix_status: res.fix_status, pr_url: res.pr_url, pr_id: (res as any).pr_id ?? (res as any).pr_number }
              : e
          )
        );
      } else {
        const res = await applyFix(repoId, {
          diff: fix.diff,
          file_path: fix.file_path,
          pr_title: `Fix ${fix.file_path}`,
          pr_body: "Automated fix applied via CodeBrain IDE",
        });
        setTerminalLogs({
          command: "gitops apply-fix",
          output: `Branch '${res.branch_name}' created. PR URL: ${res.pr_url || "Local applied"}`,
          passed: true,
        });
      }
    } catch (err: any) {
      setTerminalLogs({
        command: "apply-fix",
        output: "",
        passed: false,
        error: err.message || "Failed to apply fix",
      });
    } finally {
      setIsApplyingFix(false);
    }
  };

  const handleGenerateMasterDocs = async () => {
    if (!activeRepo) return;
    const repoId = activeRepo.repo_id;
    setAiActive(true);
    setIsBottomPanelOpen(true);
    setActiveBottomTab("output");
    try {
      const res = await generateMasterDocs(repoId);
      setDocSections(res.sections || []);
      navigate("/docs");
    } catch (e: any) {
      console.error(e);
    } finally {
      setAiActive(false);
    }
  };

  const handleCitationClick = (citation: Citation) => {
    openFileTab(
      citation.file_path,
      citation.start_line,
      citation.source_code ? `// ${citation.file_path}\n\n${citation.source_code}` : ""
    );
  };

  // Command palette commands
  const commands: CommandItem[] = [
    {
      id: "connect_repo",
      title: "Connect Repository",
      category: "Repository",
      icon: FolderPlus,
      action: () => setShowConnectModal(true),
      shortcut: "Ctrl+Shift+N",
    },
    {
      id: "detect_errors",
      title: "Run Analysis & Detect Errors",
      category: "Pipeline",
      icon: RefreshCw,
      action: () => {
        if (activeRepo) {
          retriggerPipeline(activeRepo.repo_id);
          setIsBottomPanelOpen(true);
          setActiveBottomTab("output");
        }
      },
    },
    {
      id: "generate_docs",
      title: "Generate Master Documentation Suite",
      category: "Documentation",
      icon: BookOpen,
      action: handleGenerateMasterDocs,
    },
    {
      id: "search_code",
      title: "Search Codebase (Semantic)",
      category: "Search",
      icon: Search,
      action: () => setActiveSidebarTab("search"),
      shortcut: "Ctrl+Shift+F",
    },
    {
      id: "view_problems",
      title: "View Problems Panel",
      category: "View",
      icon: AlertTriangle,
      action: () => {
        setIsBottomPanelOpen(true);
        setActiveBottomTab("problems");
      },
    },
    {
      id: "view_output",
      title: "View Pipeline Output",
      category: "View",
      icon: ListOrdered,
      action: () => {
        setIsBottomPanelOpen(true);
        setActiveBottomTab("output");
      },
    },
    {
      id: "logout",
      title: "Log Out",
      category: "Account",
      icon: LogOut,
      action: onLogout,
    },
  ];

  const activeRepoId = activeRepo ? activeRepo.repo_id : "";
  const currentPipelineData = activeRepoId ? pipelineStatuses[activeRepoId] || null : null;
  const errorCount = errors.filter((e) => e.severity === "error").length;
  const warningCount = errors.filter((e) => e.severity === "warning").length;

  return (
    <div className="h-screen w-screen flex flex-col bg-[#1e1e1e] text-[#cccccc] select-none overflow-hidden font-sans">
      <Navigation user={user} onLogout={onLogout} />
      
      {/* ── Main IDE Layout (Activity Bar + Sidebar + Editor + AI Chat) ────────── */}
      <div className="flex-1 flex overflow-hidden">
        {/* 1. Activity Bar (48px fixed) */}
        <ActivityBar
          activeTab={activeSidebarTab}
          onTabChange={(tab) => setActiveSidebarTab(tab)}
          errorCount={errors.length}
          user={user}
          onLogout={onLogout}
          onOpenCommandPalette={() => setIsCommandPaletteOpen(true)}
        />

        {/* 2. Primary Sidebar (Resizable & Collapsible) */}
        {activeSidebarTab && (
          <div
            style={{ width: `${sidebarWidth}px` }}
            className="h-full flex shrink-0 relative bg-[#252526] border-r border-[#1e1e1e]"
          >
            <PrimarySidebar
              activeTab={activeSidebarTab}
              repos={repos}
              activeRepo={activeRepo}
              onSelectRepo={(r) => setActiveRepo(r)}
              onDeleteRepo={(r) => {
                if (confirm(`Remove repository ${r.name}?`)) {
                  deleteRepo(r.repo_id).then(() => {
                    setRepos((prev) => prev.filter((item) => item.repo_id !== r.repo_id));
                    setActiveRepo(null);
                  });
                }
              }}
              onOpenConnectModal={() => setShowConnectModal(true)}
              onRetryPipeline={() => {
                if (activeRepo) retriggerPipeline(activeRepo.repo_id);
              }}
              fileTree={fileTree}
              onSelectFile={(path, line) => openFileTab(path, line)}
              errors={errors}
              onTriggerFix={handleTriggerFix}
              docSections={docSections}
              onSelectDocSection={(sec) => openDocTab(sec)}
              onOpenPR={() => {
                if (errors.length > 0) handleTriggerFix(errors[0]);
              }}
            />
          </div>
        )}

        {/* 3. Center Workspace (Editor Area + Bottom Panel) */}
        <div className="flex-1 flex flex-col overflow-hidden bg-[#1e1e1e]">
          {/* Editor Area */}
          <div className="flex-1 overflow-hidden">
            <EditorArea
              tabs={tabs}
              activeTabId={activeTabId}
              onSelectTab={(id) => setActiveTabId(id)}
              onCloseTab={handleCloseTab}
              onApplyFix={handleApplyFix}
              onRejectFix={(errorId) => {
                setTabs((prev) => prev.filter((t) => t.errorId !== errorId));
              }}
              isApplyingFix={isApplyingFix}
            />
          </div>

          {/* Bottom Panel (Resizable & Collapsible) */}
          {isBottomPanelOpen && (
            <div
              style={{ height: `${bottomPanelHeight}px` }}
              className="w-full shrink-0 border-t border-[#3c3c3c] bg-[#1e1e1e]"
            >
              <BottomPanel
                activeTab={activeBottomTab}
                onTabChange={(tab) => setActiveBottomTab(tab)}
                onClose={() => setIsBottomPanelOpen(false)}
                errors={errors}
                pipelineData={currentPipelineData}
                terminalLogs={terminalLogs}
                onSelectProblem={(filePath, line) => openFileTab(filePath, line)}
                onTriggerFix={handleTriggerFix}
              />
            </div>
          )}
        </div>

        {/* 4. Right Panel (Persistent AI Copilot Chat) */}
        {isRightPanelOpen && activeRepo && (
          <aside
            style={{ width: `${rightPanelWidth}px` }}
            className="h-full flex flex-col bg-[#252526] border-l border-[#3c3c3c] shrink-0 overflow-hidden"
            aria-label="AI Assistant"
          >
            <div className="px-3 py-2 bg-[#2d2d2d] border-b border-[#3c3c3c] flex items-center justify-between text-xs font-semibold text-[#cccccc]">
              <span className="flex items-center gap-1.5">
                <MessageSquare size={14} className="text-[#007acc]" />
                <span>CodeBrain Copilot</span>
              </span>
              <button
                onClick={() => setIsRightPanelOpen(false)}
                title="Collapse AI Panel"
                className="p-1 hover:text-white rounded"
              >
                <ChevronRight size={14} />
              </button>
            </div>
            <div className="flex-1 overflow-hidden p-2">
              <ChatPanel
                repo={activeRepo}
                onFixClick={handleCitationClick}
              />
            </div>
          </aside>
        )}

        {/* Floating reopen button if right panel is collapsed */}
        {!isRightPanelOpen && activeRepo && (
          <button
            onClick={() => setIsRightPanelOpen(true)}
            title="Open AI Copilot"
            className="absolute right-2 top-2 z-20 p-2 bg-[#007acc] hover:bg-[#0098ff] text-white rounded-md shadow-lg transition-all"
          >
            <ChevronLeft size={16} />
          </button>
        )}
      </div>

      {/* 5. Status Bar (22px bottom strip) */}
      <StatusBar
        activeRepo={activeRepo}
        pipelineData={currentPipelineData}
        errorCount={errorCount}
        warningCount={warningCount}
        user={user}
        aiActive={aiActive}
        onOpenIssues={() => {
          setIsBottomPanelOpen(true);
          setActiveBottomTab("problems");
        }}
        onOpenOutput={() => {
          setIsBottomPanelOpen(true);
          setActiveBottomTab("output");
        }}
      />

      {/* 6. Command Palette Modal */}
      <CommandPalette
        isOpen={isCommandPaletteOpen}
        onClose={() => setIsCommandPaletteOpen(false)}
        commands={commands}
      />

      {/* 7. Connect Repository Modal */}
      {showConnectModal && (
        <ConnectRepoModal
          onClose={() => setShowConnectModal(false)}
          onRepoAdded={(repo) => {
            setRepos((prev) => [repo, ...prev]);
            setActiveRepo(repo);
            setShowConnectModal(false);
            startPolling(repo.repo_id);
          }}
        />
      )}
    </div>
  );
}
