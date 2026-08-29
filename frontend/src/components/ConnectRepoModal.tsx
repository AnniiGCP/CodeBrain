import { useState, useRef } from "react";
import type { RepoSummary } from "../types";
import { uploadRepo, connectGithubRepo } from "../api";

interface Props {
  onRepoAdded: (repo: RepoSummary) => void;
  onClose: () => void;
}

export default function ConnectRepoModal({ onRepoAdded, onClose }: Props) {
  const [tab, setTab] = useState<"upload" | "github">("upload");
  const [githubUrl, setGithubUrl] = useState("");
  const [accessToken, setAccessToken] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const handleUpload = async () => {
    const file = fileRef.current?.files?.[0];
    if (!file) { setError("Please select a .zip file."); return; }
    setLoading(true); setError(null);
    try {
      const repo = await uploadRepo(file);
      onRepoAdded(repo);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  };

  const handleGithub = async () => {
    if (!githubUrl.trim()) { setError("Please enter a GitHub URL."); return; }
    setLoading(true); setError(null);
    try {
      const repo = await connectGithubRepo(githubUrl.trim(), accessToken || undefined);
      onRepoAdded(repo);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
      <div className="bg-gray-900 border border-gray-700 rounded-2xl shadow-2xl w-full max-w-md mx-4 overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-gray-800">
          <h2 className="text-lg font-semibold text-white">Connect Repository</h2>
          <button onClick={onClose} className="text-gray-400 hover:text-white transition-colors text-xl leading-none">
            &times;
          </button>
        </div>

        {/* Tabs */}
        <div className="flex border-b border-gray-800">
          {(["upload", "github"] as const).map((t) => (
            <button
              key={t}
              onClick={() => { setTab(t); setError(null); }}
              className={`flex-1 py-3 text-sm font-medium transition-colors ${
                tab === t
                  ? "text-blue-400 border-b-2 border-blue-400"
                  : "text-gray-400 hover:text-white"
              }`}
            >
              {t === "upload" ? "📦 Upload ZIP" : "🐙 GitHub URL"}
            </button>
          ))}
        </div>

        {/* Body */}
        <div className="p-6 space-y-4">
          {tab === "upload" ? (
            <div className="space-y-3">
              <p className="text-sm text-gray-400">
                Upload a <span className="font-mono text-gray-300">.zip</span> archive of your repository.
              </p>
              <label className="flex flex-col items-center justify-center w-full h-32 border-2 border-dashed border-gray-600 rounded-xl cursor-pointer hover:border-blue-500 transition-colors bg-gray-800/50">
                <svg className="w-8 h-8 text-gray-500 mb-2" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M3 16.5v2.25A2.25 2.25 0 005.25 21h13.5A2.25 2.25 0 0021 18.75V16.5m-13.5-9L12 3m0 0l4.5 4.5M12 3v13.5" />
                </svg>
                <span className="text-sm text-gray-400">Click to select a ZIP file</span>
                <input ref={fileRef} type="file" accept=".zip" className="hidden" />
              </label>
              <button
                id="upload-repo-btn"
                onClick={handleUpload}
                disabled={loading}
                className="w-full py-2.5 bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white rounded-lg font-medium transition-colors text-sm"
              >
                {loading ? "Uploading..." : "Upload & Ingest"}
              </button>
            </div>
          ) : (
            <div className="space-y-3">
              <p className="text-sm text-gray-400">Clone any public or private GitHub repository.</p>
              <input
                id="github-url-input"
                type="url"
                value={githubUrl}
                onChange={(e) => setGithubUrl(e.target.value)}
                placeholder="https://github.com/owner/repo"
                className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2.5 text-sm text-white placeholder-gray-500 focus:outline-none focus:border-blue-500 transition-colors"
              />
              <input
                id="github-token-input"
                type="password"
                value={accessToken}
                onChange={(e) => setAccessToken(e.target.value)}
                placeholder="Personal access token (optional, for private repos)"
                className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2.5 text-sm text-white placeholder-gray-500 focus:outline-none focus:border-blue-500 transition-colors"
              />
              <button
                id="clone-repo-btn"
                onClick={handleGithub}
                disabled={loading}
                className="w-full py-2.5 bg-purple-600 hover:bg-purple-500 disabled:opacity-50 text-white rounded-lg font-medium transition-colors text-sm"
              >
                {loading ? "Cloning (this may take a while)..." : "Clone & Ingest"}
              </button>
            </div>
          )}

          {error && (
            <p className="text-sm text-red-400 bg-red-900/20 border border-red-800 rounded-lg px-3 py-2">
              {error}
            </p>
          )}
        </div>
      </div>
    </div>
  );
}
