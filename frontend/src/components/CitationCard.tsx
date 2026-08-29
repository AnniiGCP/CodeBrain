import { useState } from "react";
import type { Citation } from "../types";

interface Props {
  citation: Citation;
  repoId?: string;
  onFixClick?: (citation: Citation) => void;
}

export default function CitationCard({ citation, onFixClick }: Props) {
  const [expanded, setExpanded] = useState(false);
  const lineRef = `${citation.file_path}:${citation.start_line}`;

  return (
    <div className="mt-1 border border-gray-700 rounded-lg overflow-hidden text-xs">
      <div className="flex items-center gap-1 bg-gray-800/60">
        <button
          onClick={() => setExpanded((e) => !e)}
          className="flex-1 flex items-center gap-2 px-3 py-2 hover:bg-gray-700/60 transition-colors text-left"
        >
          <span className="text-blue-400 font-mono truncate flex-1">{lineRef}</span>
          <span className="text-gray-400 shrink-0 capitalize">{citation.symbol_type}</span>
          <span className="text-gray-500 ml-1">{expanded ? "▲" : "▼"}</span>
        </button>
        {onFixClick && (
          <button
            onClick={() => onFixClick(citation)}
            title="Open Fix Panel for this symbol"
            className="px-2 py-1.5 mr-1 text-yellow-400 hover:text-yellow-300 hover:bg-yellow-900/30 rounded transition-colors text-xs font-medium"
          >
            🔧
          </button>
        )}
      </div>
      {expanded && (
        <pre className="bg-gray-950 text-gray-300 overflow-x-auto p-3 text-xs leading-relaxed max-h-64">
          <code>{citation.source_code}</code>
        </pre>
      )}
    </div>
  );
}
