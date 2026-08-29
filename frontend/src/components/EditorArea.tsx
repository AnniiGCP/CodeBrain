import type { FC } from "react";
import { useRef, useEffect } from "react";
import Editor from "@monaco-editor/react";
import { X, FileCode, BookOpen, GitCompare, Check, ExternalLink } from "lucide-react";
import MermaidDiagram from "./MermaidDiagram";
import DiffViewer from "./DiffViewer";
import type { FixResult } from "../types";

export type EditorTabType = "file" | "doc" | "diff";

export interface EditorTab {
  id: string;
  type: EditorTabType;
  title: string;
  filePath?: string;
  content?: string;
  language?: string;
  targetLine?: number;
  docSection?: any;
  fixResult?: FixResult;
  diff?: string;
  errorId?: string;
}

interface EditorAreaProps {
  tabs: EditorTab[];
  activeTabId: string | null;
  onSelectTab: (id: string) => void;
  onCloseTab: (id: string) => void;
  onApplyFix?: (fix: FixResult, errorId?: string) => Promise<void>;
  onRejectFix?: (errorId?: string) => void;
  onOpenPR?: () => void;
  isApplyingFix?: boolean;
}

function getLanguageFromPath(path?: string): string {
  if (!path) return "plaintext";
  const ext = path.split(".").pop()?.toLowerCase();
  switch (ext) {
    case "py":
      return "python";
    case "js":
      return "javascript";
    case "jsx":
      return "javascript";
    case "ts":
      return "typescript";
    case "tsx":
      return "typescript";
    case "json":
      return "json";
    case "md":
      return "markdown";
    case "html":
      return "html";
    case "css":
      return "css";
    case "sql":
      return "sql";
    case "sh":
      return "shell";
    case "yml":
    case "yaml":
      return "yaml";
    default:
      return "plaintext";
  }
}

const EditorArea: FC<EditorAreaProps> = ({
  tabs,
  activeTabId,
  onSelectTab,
  onCloseTab,
  onApplyFix,
  onRejectFix,
  onOpenPR,
  isApplyingFix = false,
}) => {
  const activeTab = tabs.find((t) => t.id === activeTabId);
  const editorRef = useRef<any>(null);

  // Jump to target line when activeTab or targetLine changes
  useEffect(() => {
    if (activeTab?.targetLine && editorRef.current) {
      editorRef.current.revealLineInCenter(activeTab.targetLine);
      editorRef.current.setPosition({ lineNumber: activeTab.targetLine, column: 1 });
    }
  }, [activeTab?.targetLine, activeTabId]);

  const handleEditorDidMount = (editor: any) => {
    editorRef.current = editor;
    if (activeTab?.targetLine) {
      editor.revealLineInCenter(activeTab.targetLine);
      editor.setPosition({ lineNumber: activeTab.targetLine, column: 1 });
    }
  };

  return (
    <div className="h-full w-full bg-[#1e1e1e] flex flex-col overflow-hidden select-none">
      {/* ── Tabs Bar ────────────────────────────────────────────────────── */}
      <div className="flex items-center bg-[#252526] border-b border-[#1e1e1e] overflow-x-auto shrink-0 h-9 scrollbar-none">
        {tabs.map((tab) => {
          const isActive = tab.id === activeTabId;
          return (
            <div
              key={tab.id}
              onClick={() => onSelectTab(tab.id)}
              className={`group flex items-center gap-2 px-3 h-full border-r border-[#1e1e1e] cursor-pointer text-xs transition-colors shrink-0 ${
                isActive
                  ? "bg-[#1e1e1e] text-white tab-active-top-border font-medium"
                  : "bg-[#2d2d2d] text-[#858585] hover:bg-[#2a2d2e] hover:text-[#cccccc]"
              }`}
            >
              {tab.type === "file" && <FileCode size={14} className="text-[#75beff]" />}
              {tab.type === "doc" && <BookOpen size={14} className="text-[#89d185]" />}
              {tab.type === "diff" && <GitCompare size={14} className="text-[#f48771]" />}
              <span className="truncate max-w-[160px]">{tab.title}</span>
              <button
                onClick={(e) => {
                  e.stopPropagation();
                  onCloseTab(tab.id);
                }}
                className="opacity-0 group-hover:opacity-100 p-0.5 hover:bg-[#3c3c3c] hover:text-white rounded transition-all ml-1"
              >
                <X size={12} />
              </button>
            </div>
          );
        })}
      </div>

      {/* ── Main Tab Content ────────────────────────────────────────────── */}
      <div className="flex-1 relative overflow-hidden bg-[#1e1e1e]">
        {!activeTab ? (
          /* Empty Workspace Watermark */
          <div className="h-full w-full flex flex-col items-center justify-center text-[#858585] p-6 text-center select-none">
            <div className="w-16 h-16 rounded-2xl bg-[#252526] border border-[#3c3c3c] flex items-center justify-center mb-4 text-[#007acc]">
              <FileCode size={32} />
            </div>
            <h2 className="text-sm font-semibold text-[#cccccc] mb-1">No Open Files</h2>
            <p className="text-xs text-[#858585] max-w-sm mb-4">
              Select a file from the Explorer, search symbols, or open technical documentation.
            </p>
            <div className="flex flex-col gap-1.5 text-xs text-[#666666] font-mono">
              <div>
                <span className="bg-[#2d2d2d] px-1.5 py-0.5 rounded text-gray-300">Ctrl+Shift+P</span> Command Palette
              </div>
              <div>
                <span className="bg-[#2d2d2d] px-1.5 py-0.5 rounded text-gray-300">Ctrl+Shift+F</span> Search Codebase
              </div>
              <div>
                <span className="bg-[#2d2d2d] px-1.5 py-0.5 rounded text-gray-300">Ctrl+B</span> Toggle Primary Sidebar
              </div>
            </div>
          </div>
        ) : activeTab.type === "file" ? (
          /* Monaco Code Editor */
          <Editor
            height="100%"
            language={getLanguageFromPath(activeTab.filePath)}
            theme="vs-dark"
            value={activeTab.content || ""}
            options={{
              readOnly: true,
              minimap: { enabled: true },
              fontSize: 13,
              fontFamily: "'Cascadia Code', 'Fira Code', Consolas, monospace",
              scrollBeyondLastLine: false,
              wordWrap: "on",
              automaticLayout: true,
              lineNumbers: "on",
              renderLineHighlight: "all",
            }}
            onMount={handleEditorDidMount}
          />
        ) : activeTab.type === "doc" ? (
          /* Rendered Documentation Section */
          <div className="h-full w-full overflow-y-auto p-6 text-[#cccccc] max-w-4xl mx-auto space-y-4">
            <div className="border-b border-[#3c3c3c] pb-3 flex items-center justify-between">
              <div>
                <h1 className="text-lg font-bold text-white flex items-center gap-2">
                  <BookOpen size={20} className="text-[#007acc]" />
                  {activeTab.docSection?.title || activeTab.title}
                </h1>
                <p className="text-xs text-[#858585] mt-0.5 font-mono">
                  Section {activeTab.docSection?.section_number || 1} • {activeTab.docSection?.filename}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <span
                  className={`text-xs px-2 py-0.5 rounded font-bold uppercase ${
                    activeTab.docSection?.status === "fully_generated"
                      ? "bg-green-900/60 text-green-300 border border-green-800"
                      : "bg-yellow-900/60 text-yellow-300 border border-yellow-800"
                  }`}
                >
                  {activeTab.docSection?.status || "GENERATED"}
                </span>
              </div>
            </div>

            {/* Markdown Body */}
            <div className="prose prose-invert max-w-none text-xs leading-relaxed space-y-3 whitespace-pre-wrap font-sans">
              {activeTab.docSection?.content || activeTab.content}
            </div>

            {/* Mermaid Diagram if present */}
            {activeTab.docSection?.has_diagram && (
              <div className="mt-6 border border-[#3c3c3c] rounded-xl p-4 bg-[#1e1e1e]">
                <h3 className="text-xs font-semibold text-white uppercase tracking-wider mb-2">
                  System Architecture Diagram
                </h3>
                <MermaidDiagram chart={activeTab.docSection.content} />
              </div>
            )}
          </div>
        ) : activeTab.type === "diff" ? (
          /* Diff Viewer for Automated Fixes */
          <div className="h-full w-full flex flex-col overflow-hidden bg-[#1e1e1e]">
            {/* Floating Action Bar */}
            <div className="px-4 py-2.5 bg-[#252526] border-b border-[#3c3c3c] flex items-center justify-between z-10 shrink-0">
              <div className="flex items-center gap-2">
                <GitCompare size={16} className="text-[#f48771]" />
                <span className="text-xs font-semibold text-white">{activeTab.title}</span>
                <span className="text-[11px] text-[#858585] font-mono">
                  ({activeTab.filePath || "patch.diff"})
                </span>
              </div>
              <div className="flex items-center gap-2">
                {onRejectFix && (
                  <button
                    onClick={() => onRejectFix(activeTab.errorId)}
                    className="px-3 py-1 bg-[#3c3c3c] hover:bg-[#4a4a4a] text-white rounded text-xs font-medium transition-colors"
                  >
                    Reject
                  </button>
                )}
                {onApplyFix && activeTab.fixResult && (
                  <button
                    onClick={() => onApplyFix(activeTab.fixResult!, activeTab.errorId)}
                    disabled={isApplyingFix}
                    className="px-3 py-1 bg-[#007acc] hover:bg-[#0098ff] disabled:opacity-50 text-white rounded text-xs font-medium flex items-center gap-1.5 transition-colors"
                  >
                    <Check size={14} />
                    {isApplyingFix ? "Applying & Testing…" : "Apply Fix to Repo"}
                  </button>
                )}
                {onOpenPR && (
                  <button
                    onClick={onOpenPR}
                    className="px-3 py-1 bg-purple-700 hover:bg-purple-600 text-white rounded text-xs font-medium flex items-center gap-1.5 transition-colors"
                  >
                    <ExternalLink size={14} /> Open PR
                  </button>
                )}
              </div>
            </div>

            {/* Diff content view */}
            <div className="flex-1 overflow-y-auto p-4 font-mono text-xs">
              <DiffViewer diff={activeTab.diff || activeTab.fixResult?.diff || ""} />
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
};

export default EditorArea;
