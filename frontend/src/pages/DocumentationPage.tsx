import { useState, useEffect } from "react";
import { fetchRepos, fetchDocSections, generateMasterDocs } from "../api";
import type { RepoSummary, User } from "../types";
import Navigation from "../components/Navigation";
import MermaidDiagram from "../components/MermaidDiagram";
import { BookOpen, Download, RefreshCw, FileText, FileArchive, File } from "lucide-react";

interface DocumentationPageProps {
  user: User;
  onLogout: () => void;
}

export default function DocumentationPage({ user, onLogout }: DocumentationPageProps) {
  const [repos, setRepos] = useState<RepoSummary[]>([]);
  const [selectedRepoId, setSelectedRepoId] = useState<string>("");
  const [docSections, setDocSections] = useState<any[]>([]);
  const [loading, setLoading] = useState(false);
  const [generating, setGenerating] = useState(false);

  useEffect(() => {
    fetchRepos().then((list) => {
      setRepos(list);
      if (list.length > 0) {
        setSelectedRepoId(list[0].repo_id);
      }
    });
  }, []);

  useEffect(() => {
    if (selectedRepoId) {
      setLoading(true);
      fetchDocSections(selectedRepoId)
        .then((res) => setDocSections(res.sections || []))
        .catch(() => setDocSections([]))
        .finally(() => setLoading(false));
    }
  }, [selectedRepoId]);

  const handleGenerateDocs = async () => {
    if (!selectedRepoId) return;
    setGenerating(true);
    try {
      const res = await generateMasterDocs(selectedRepoId);
      setDocSections(res.sections || []);
    } catch (e) {
      console.error(e);
    } finally {
      setGenerating(false);
    }
  };

  const handleDownload = (format: "md" | "pdf" | "zip") => {
    // Combine all doc sections into a single markdown string
    const combinedMarkdown = docSections
      .sort((a, b) => a.section_number - b.section_number)
      .map((sec) => `# ${sec.section_number}. ${sec.title}\n\n${sec.content}`)
      .join("\n\n---\n\n");

    const repoName = repos.find((r) => r.repo_id === selectedRepoId)?.name || "docs";
    let blob: Blob;
    let filename: string;

    if (format === "md") {
      blob = new Blob([combinedMarkdown], { type: "text/markdown" });
      filename = `${repoName}-docs.md`;
    } else if (format === "pdf") {
      // Mocking PDF download with window.print() or a text file masquerading as PDF for now
      // A real implementation would use a backend PDF generator or a library like jspdf
      alert("PDF generation requires backend integration. Downloading as text for now.");
      blob = new Blob([combinedMarkdown], { type: "application/pdf" });
      filename = `${repoName}-docs.pdf`;
    } else {
      // Mocking ZIP download
      alert("ZIP generation requires backend integration. Downloading as text for now.");
      blob = new Blob([combinedMarkdown], { type: "application/zip" });
      filename = `${repoName}-docs.zip`;
    }

    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="h-screen w-screen flex flex-col bg-[#1e1e1e] text-[#cccccc] font-sans">
      <Navigation user={user} onLogout={onLogout} />

      <main className="flex-1 flex flex-col overflow-hidden max-w-7xl mx-auto w-full p-6">
        <header className="flex items-center justify-between mb-8">
          <div>
            <h1 className="text-3xl font-bold text-white flex items-center gap-3">
              <BookOpen size={28} className="text-[#007acc]" />
              Documentation Viewer
            </h1>
            <p className="text-gray-400 mt-2">
              View and download auto-generated master documentation suites.
            </p>
          </div>

          <div className="flex items-center gap-4">
            <select
              value={selectedRepoId}
              onChange={(e) => setSelectedRepoId(e.target.value)}
              className="bg-[#2d2d2d] border border-[#3c3c3c] text-white px-4 py-2 rounded-md outline-none focus:border-blue-500"
            >
              <option value="" disabled>Select a Repository</option>
              {repos.map((r) => (
                <option key={r.repo_id} value={r.repo_id}>
                  {r.name}
                </option>
              ))}
            </select>

            <div className="flex bg-[#2d2d2d] rounded-md border border-[#3c3c3c] overflow-hidden">
              <button
                onClick={() => handleDownload("md")}
                disabled={docSections.length === 0}
                className="px-3 py-2 flex items-center gap-2 hover:bg-[#3c3c3c] transition-colors border-r border-[#3c3c3c] disabled:opacity-50"
                title="Download Markdown"
              >
                <FileText size={16} /> <span className="text-sm">.md</span>
              </button>
              <button
                onClick={() => handleDownload("pdf")}
                disabled={docSections.length === 0}
                className="px-3 py-2 flex items-center gap-2 hover:bg-[#3c3c3c] transition-colors border-r border-[#3c3c3c] disabled:opacity-50"
                title="Download PDF"
              >
                <File size={16} /> <span className="text-sm">.pdf</span>
              </button>
              <button
                onClick={() => handleDownload("zip")}
                disabled={docSections.length === 0}
                className="px-3 py-2 flex items-center gap-2 hover:bg-[#3c3c3c] transition-colors disabled:opacity-50"
                title="Download Zip"
              >
                <FileArchive size={16} /> <span className="text-sm">.zip</span>
              </button>
            </div>
          </div>
        </header>

        <div className="flex-1 overflow-y-auto bg-[#252526] border border-[#3c3c3c] rounded-xl p-8 shadow-inner">
          {loading ? (
            <div className="flex justify-center items-center h-full text-gray-500">
              <RefreshCw className="animate-spin mr-2" size={20} />
              Loading documentation...
            </div>
          ) : docSections.length === 0 ? (
            <div className="flex flex-col items-center justify-center h-full text-gray-500 text-center max-w-md mx-auto">
              <BookOpen size={64} className="mb-4 text-[#3c3c3c]" />
              <h2 className="text-xl font-bold text-gray-300 mb-2">No Documentation Found</h2>
              <p className="mb-6">This repository doesn't have generated documentation yet.</p>
              <button
                onClick={handleGenerateDocs}
                disabled={generating || !selectedRepoId}
                className="flex items-center gap-2 bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white px-6 py-3 rounded-md font-medium transition-colors"
              >
                {generating ? <RefreshCw className="animate-spin" size={18} /> : <BookOpen size={18} />}
                {generating ? "Generating..." : "Generate Master Documentation"}
              </button>
            </div>
          ) : (
            <div className="space-y-12">
              {docSections
                .sort((a, b) => a.section_number - b.section_number)
                .map((sec) => (
                  <section key={sec.section_number} className="pb-8 border-b border-[#3c3c3c] last:border-0">
                    <h2 className="text-2xl font-bold text-white mb-4 flex items-center gap-3">
                      <span className="text-blue-500 bg-blue-500/10 px-3 py-1 rounded-md text-lg">
                        {sec.section_number}
                      </span>
                      {sec.title}
                    </h2>
                    
                    <div className="prose prose-invert max-w-none text-sm leading-relaxed whitespace-pre-wrap font-sans text-gray-300">
                      {sec.content}
                    </div>

                    {sec.has_diagram && (
                      <div className="mt-8 border border-[#3c3c3c] rounded-xl p-6 bg-[#1e1e1e]">
                        <h3 className="text-sm font-semibold text-gray-400 uppercase tracking-wider mb-4">
                          Architecture Diagram
                        </h3>
                        <MermaidDiagram chart={sec.content} />
                      </div>
                    )}
                  </section>
                ))}
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
