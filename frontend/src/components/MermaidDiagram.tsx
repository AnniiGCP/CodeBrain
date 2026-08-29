import { useEffect, useRef, useState } from "react";
import mermaid from "mermaid";

mermaid.initialize({
  startOnLoad: false,
  theme: "dark",
  securityLevel: "loose",
  suppressErrorRendering: true,
  fontFamily: "ui-sans-serif, system-ui, sans-serif",
});

interface MermaidDiagramProps {
  chart: string;
}

function sanitizeMermaidChart(rawChart: string): string {
  let cleaned = rawChart.trim();

  // Strip markdown code fences if present inside
  cleaned = cleaned.replace(/```mermaid/gi, "").replace(/```/g, "").trim();

  const hasSequenceSyntax = cleaned.includes("participant ") || cleaned.includes("->>") || cleaned.includes("activate ");

  if (hasSequenceSyntax) {
    // If sequence elements exist, force sequenceDiagram header
    if (/^(graph|flowchart)\s+[A-Za-z]+/i.test(cleaned)) {
      cleaned = "sequenceDiagram\n" + cleaned.replace(/^(graph|flowchart)\s+[A-Za-z]+\s*\n?/i, "");
    }
  } else if (/^(graph|flowchart)\s+[A-Za-z]+/i.test(cleaned)) {
    // In flowchart/graph mode, replace sequence arrows ->> with -->
    cleaned = cleaned.replace(/->>/g, "-->");
    // Quote node labels containing unquoted parentheses
    cleaned = cleaned.replace(/\[\s*([^"\]\n]*?\([^\]\n]*?\)[^"\]\n]*?)\s*\]/g, '["$1"]');
  }

  return cleaned;
}

export default function MermaidDiagram({ chart }: MermaidDiagramProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [svgContent, setSvgContent] = useState<string>("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let isMounted = true;
    const sanitized = sanitizeMermaidChart(chart);
    const id = `mermaid-${Math.random().toString(36).substring(2, 9)}`;

    mermaid
      .render(id, sanitized)
      .then((res) => {
        if (isMounted) {
          setSvgContent(res.svg);
          setError(null);
        }
      })
      .catch((err) => {
        if (isMounted) {
          console.warn("Mermaid render error:", err);
          setError("Failed to render diagram");
        }
      });

    return () => {
      isMounted = false;
      // Cleanup any error elements Mermaid attached to document body
      document.querySelectorAll(`[id^="${id}"]`).forEach((el) => el.remove());
      document.querySelectorAll('.mermaid-error-svg, [id^="dmermaid"]').forEach((el) => el.remove());
    };
  }, [chart]);

  if (error) {
    return (
      <div className="my-4 p-4 bg-gray-900 border border-yellow-900/50 rounded-xl font-mono text-xs text-gray-300">
        <div className="text-yellow-400 font-semibold mb-2 flex items-center gap-2">
          <span>📊</span> Flowchart & Architecture Blueprint:
        </div>
        <pre className="text-blue-300 bg-gray-950 p-3 rounded-lg overflow-x-auto border border-gray-800">
          {chart}
        </pre>
      </div>
    );
  }

  return (
    <div
      ref={containerRef}
      className="my-6 p-6 bg-gray-900/90 border border-gray-800 rounded-2xl flex justify-center items-center overflow-x-auto shadow-xl"
      dangerouslySetInnerHTML={{ __html: svgContent }}
    />
  );
}
