import type { FC } from "react";
import {
  GitBranch,
  FolderGit2,
  AlertCircle,
  AlertTriangle,
  Sparkles,
  User as UserIcon,
} from "lucide-react";
import type { RepoSummary, PipelineStatusResponse, User } from "../types";

interface StatusBarProps {
  activeRepo: RepoSummary | null;
  pipelineData: PipelineStatusResponse | null;
  errorCount: number;
  warningCount: number;
  user: User | null;
  aiActive?: boolean;
  onOpenIssues: () => void;
  onOpenOutput: () => void;
}

const StatusBar: FC<StatusBarProps> = ({
  activeRepo,
  pipelineData,
  errorCount,
  warningCount,
  user,
  aiActive = false,
  onOpenIssues,
  onOpenOutput,
}) => {
  const status = pipelineData?.pipeline_status ?? activeRepo?.pipeline_status ?? "IDLE";

  return (
    <footer
      className="h-[22px] bg-[#007acc] text-white flex items-center justify-between px-2 text-[11px] select-none shrink-0 font-sans z-30"
      aria-label="Status Bar"
    >
      {/* Left Section - Git, Repo, Pipeline & Error indicators */}
      <div className="flex items-center gap-3">
        {/* Branch / Repo */}
        <div className="flex items-center gap-1 hover:bg-white/10 px-1.5 py-0.5 rounded cursor-pointer transition-colors">
          <GitBranch size={12} />
          <span>main</span>
        </div>

        {activeRepo && (
          <div className="flex items-center gap-1 hover:bg-white/10 px-1.5 py-0.5 rounded cursor-pointer transition-colors">
            <FolderGit2 size={12} />
            <span className="font-semibold">{activeRepo.name}</span>
          </div>
        )}

        {/* Pipeline state pill */}
        <div
          onClick={onOpenOutput}
          title="Click to view pipeline logs"
          className="flex items-center gap-1 hover:bg-white/10 px-1.5 py-0.5 rounded cursor-pointer transition-colors"
        >
          <span
            className={`w-1.5 h-1.5 rounded-full ${
              status === "DONE"
                ? "bg-green-300"
                : status === "FAILED"
                ? "bg-red-300"
                : "bg-yellow-300 animate-pulse"
            }`}
          />
          <span>Pipeline: {status}</span>
        </div>

        {/* Error / Warning count */}
        <div
          onClick={onOpenIssues}
          title="Click to view Problems panel"
          className="flex items-center gap-2 hover:bg-white/10 px-1.5 py-0.5 rounded cursor-pointer transition-colors"
        >
          <span className="flex items-center gap-0.5">
            <AlertCircle size={11} /> {errorCount}
          </span>
          <span className="flex items-center gap-0.5">
            <AlertTriangle size={11} /> {warningCount}
          </span>
        </div>
      </div>

      {/* Right Section - AI Activity & User Profile */}
      <div className="flex items-center gap-3">
        {/* AI Activity */}
        <div className="flex items-center gap-1 px-1.5 py-0.5">
          <Sparkles size={12} className={aiActive ? "animate-spin text-yellow-300" : "opacity-80"} />
          <span>CodeBrain AI {aiActive ? "Generating…" : "Ready"}</span>
        </div>

        {/* User */}
        {user && (
          <div className="flex items-center gap-1 hover:bg-white/10 px-1.5 py-0.5 rounded cursor-pointer transition-colors font-medium">
            <UserIcon size={12} />
            <span>{user.github_username}</span>
          </div>
        )}
      </div>
    </footer>
  );
};

export default StatusBar;
