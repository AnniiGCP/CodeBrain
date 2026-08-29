import type { FC } from "react";
import { useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  Terminal as TerminalIcon,
  ListOrdered,
  X,
  Wand2,
} from "lucide-react";
import type { ErrorReport, PipelineStatusResponse } from "../types";

export type BottomTabType = "problems" | "output" | "terminal";

interface BottomPanelProps {
  activeTab: BottomTabType;
  onTabChange: (tab: BottomTabType) => void;
  onClose: () => void;
  errors: ErrorReport[];
  pipelineData: PipelineStatusResponse | null;
  terminalLogs?: { command?: string; output?: string; passed?: boolean; error?: string } | null;
  onSelectProblem: (filePath: string, line?: number) => void;
  onTriggerFix: (error: ErrorReport) => void;
}

const BottomPanel: FC<BottomPanelProps> = ({
  activeTab,
  onTabChange,
  onClose,
  errors,
  pipelineData,
  terminalLogs,
  onSelectProblem,
  onTriggerFix,
}) => {
  const [severityFilter, setSeverityFilter] = useState<string>("all");

  const filteredErrors = errors.filter((e) => {
    if (severityFilter === "error") return e.severity === "error";
    if (severityFilter === "warning") return e.severity === "warning";
    return true;
  });

  const errorCount = errors.filter((e) => e.severity === "error").length;
  const warningCount = errors.filter((e) => e.severity === "warning").length;

  return (
    <div className="h-full w-full bg-[#1e1e1e] flex flex-col border-t border-[#3c3c3c] text-xs select-none">
      {/* ── Tab Header Bar ────────────────────────────────────────────── */}
      <div className="flex items-center justify-between bg-[#252526] border-b border-[#3c3c3c] px-2 h-8 shrink-0">
        <div className="flex items-center gap-1">
          {/* Problems Tab */}
          <button
            onClick={() => onTabChange("problems")}
            className={`flex items-center gap-1.5 px-3 h-8 border-b-2 transition-colors ${
              activeTab === "problems"
                ? "border-[#007acc] text-white font-medium bg-[#1e1e1e]"
                : "border-transparent text-[#858585] hover:text-[#cccccc]"
            }`}
          >
            <span>Problems</span>
            <div className="flex items-center gap-1 text-[10px]">
              {errorCount > 0 && (
                <span className="flex items-center gap-0.5 text-red-400 font-bold">
                  <AlertCircle size={11} /> {errorCount}
                </span>
              )}
              {warningCount > 0 && (
                <span className="flex items-center gap-0.5 text-yellow-400 font-bold">
                  <AlertTriangle size={11} /> {warningCount}
                </span>
              )}
            </div>
          </button>

          {/* Output Tab */}
          <button
            onClick={() => onTabChange("output")}
            className={`flex items-center gap-1.5 px-3 h-8 border-b-2 transition-colors ${
              activeTab === "output"
                ? "border-[#007acc] text-white font-medium bg-[#1e1e1e]"
                : "border-transparent text-[#858585] hover:text-[#cccccc]"
            }`}
          >
            <ListOrdered size={13} />
            <span>Output</span>
            {pipelineData?.pipeline_status && (
              <span className="text-[10px] text-[#007acc] font-mono font-bold">
                [{pipelineData.pipeline_status}]
              </span>
            )}
          </button>

          {/* Terminal / Sandbox Tab */}
          <button
            onClick={() => onTabChange("terminal")}
            className={`flex items-center gap-1.5 px-3 h-8 border-b-2 transition-colors ${
              activeTab === "terminal"
                ? "border-[#007acc] text-white font-medium bg-[#1e1e1e]"
                : "border-transparent text-[#858585] hover:text-[#cccccc]"
            }`}
          >
            <TerminalIcon size={13} />
            <span>Terminal</span>
            {terminalLogs && (
              <span
                className={`w-2 h-2 rounded-full ${
                  terminalLogs.passed ? "bg-green-500" : "bg-red-500"
                }`}
              />
            )}
          </button>
        </div>

        {/* Panel controls */}
        <div className="flex items-center gap-1 text-[#858585]">
          <button
            onClick={onClose}
            title="Close Panel (Ctrl+J)"
            className="p-1 hover:text-white hover:bg-[#333333] rounded"
          >
            <X size={14} />
          </button>
        </div>
      </div>

      {/* ── Content View ──────────────────────────────────────────────── */}
      <div className="flex-1 overflow-y-auto p-2 bg-[#1e1e1e] font-mono">
        {/* Problems Tab Content */}
        {activeTab === "problems" && (
          <div>
            {/* Filter bar */}
            <div className="flex items-center gap-2 mb-2 px-1 text-[11px] font-sans">
              <span className="text-[#858585]">Filter:</span>
              <button
                onClick={() => setSeverityFilter("all")}
                className={`px-2 py-0.5 rounded text-[10px] font-medium ${
                  severityFilter === "all" ? "bg-[#007acc] text-white" : "bg-[#2d2d2d] text-gray-400"
                }`}
              >
                All ({errors.length})
              </button>
              <button
                onClick={() => setSeverityFilter("error")}
                className={`px-2 py-0.5 rounded text-[10px] font-medium ${
                  severityFilter === "error" ? "bg-red-800 text-white" : "bg-[#2d2d2d] text-gray-400"
                }`}
              >
                Errors ({errorCount})
              </button>
              <button
                onClick={() => setSeverityFilter("warning")}
                className={`px-2 py-0.5 rounded text-[10px] font-medium ${
                  severityFilter === "warning" ? "bg-yellow-800 text-white" : "bg-[#2d2d2d] text-gray-400"
                }`}
              >
                Warnings ({warningCount})
              </button>
            </div>

            {filteredErrors.length === 0 ? (
              <div className="p-6 text-center text-xs text-[#858585] font-sans">
                No problems detected matching current filter.
              </div>
            ) : (
              <div className="space-y-1">
                {filteredErrors.map((err) => (
                  <div
                    key={err.id}
                    className="flex items-center justify-between p-1.5 hover:bg-[#2a2d2e] rounded cursor-pointer border border-transparent hover:border-[#3c3c3c] text-xs transition-colors"
                  >
                    <div
                      onClick={() => onSelectProblem(err.file_path, err.line || 1)}
                      className="flex items-center gap-2 min-w-0 flex-1"
                    >
                      {err.severity === "error" ? (
                        <AlertCircle size={13} className="text-red-400 shrink-0" />
                      ) : (
                        <AlertTriangle size={13} className="text-yellow-400 shrink-0" />
                      )}
                      <span className="text-white truncate font-sans">{err.message}</span>
                      <span className="text-[#858585] text-[11px] font-mono shrink-0">
                        {err.file_path}:{err.line || 1}
                      </span>
                      <span className="text-[10px] text-gray-500 font-mono shrink-0">
                        [{err.rule_id}]
                      </span>
                    </div>

                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        onTriggerFix(err);
                      }}
                      className="px-2 py-0.5 bg-[#007acc] hover:bg-[#0098ff] text-white rounded text-[10px] font-medium shrink-0 ml-2 font-sans flex items-center gap-1"
                    >
                      <Wand2 size={11} /> Fix
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Output Tab Content */}
        {activeTab === "output" && (
          <div className="space-y-2 p-2 text-xs">
            <div className="flex items-center justify-between border-b border-[#3c3c3c] pb-1.5 font-sans">
              <span className="text-[#858585] font-semibold">Repository Ingestion & Analysis Log</span>
              <span className="text-[#007acc] font-bold">
                {pipelineData?.pipeline_status || "PENDING"}
              </span>
            </div>

            <div className="space-y-1 text-gray-300 font-mono text-[11px]">
              <p className="text-gray-500">[{new Date().toLocaleTimeString()}] Pipeline Service Active</p>
              {pipelineData?.message && (
                <p className="text-blue-400">
                  [{pipelineData.pipeline_status}] {pipelineData.message}
                </p>
              )}
              {pipelineData?.error && (
                <p className="text-red-400 font-bold bg-red-950/30 p-2 rounded border border-red-900/50">
                  ERROR: {pipelineData.error}
                </p>
              )}
              {pipelineData?.meta_summary && (
                <div className="p-2.5 bg-[#252526] rounded border border-[#3c3c3c] space-y-1 mt-2 text-[11px]">
                  <p className="text-white font-bold font-sans">Analysis Summary:</p>
                  <p>• Total Files Indexed: {pipelineData.meta_summary.total_files || 0}</p>
                  <p>• Symbols Extracted: {pipelineData.meta_summary.total_symbols || 0}</p>
                  <p>• Code Issues Detected: {pipelineData.meta_summary.total_issues || 0}</p>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Terminal Tab Content */}
        {activeTab === "terminal" && (
          <div className="space-y-2 p-2 text-xs font-mono">
            {terminalLogs ? (
              <div className="space-y-2">
                <div className="flex items-center justify-between border-b border-[#3c3c3c] pb-1 font-sans">
                  <span className="text-gray-400 font-bold">Sandbox Test Execution</span>
                  <span
                    className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                      terminalLogs.passed
                        ? "bg-green-900/60 text-green-300 border border-green-800"
                        : "bg-red-900/60 text-red-300 border border-red-800"
                    }`}
                  >
                    {terminalLogs.passed ? "PASSED ✓" : "FAILED ✗"}
                  </span>
                </div>

                {terminalLogs.command && (
                  <div className="text-[#007acc]">
                    <span className="text-gray-500">$ </span>
                    {terminalLogs.command}
                  </div>
                )}

                {terminalLogs.output && (
                  <pre className="p-2.5 bg-[#141414] rounded border border-[#333333] text-gray-300 overflow-x-auto whitespace-pre-wrap text-[11px]">
                    {terminalLogs.output}
                  </pre>
                )}

                {terminalLogs.error && (
                  <pre className="p-2.5 bg-red-950/20 rounded border border-red-900/50 text-red-400 overflow-x-auto whitespace-pre-wrap text-[11px]">
                    {terminalLogs.error}
                  </pre>
                )}
              </div>
            ) : (
              <div className="text-gray-500 p-4 text-center font-sans">
                No sandbox test command active. Validate a fix in Issues to view container output.
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

export default BottomPanel;
