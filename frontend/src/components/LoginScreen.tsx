import { useState } from "react";
import { API_BASE, devLogin } from "../api";
import type { User } from "../types";

interface LoginScreenProps {
  onDevLoginSuccess?: (user: User) => void;
}

export default function LoginScreen({ onDevLoginSuccess }: LoginScreenProps) {
  const [showDevModal, setShowDevModal] = useState(false);
  const [devUsername, setDevUsername] = useState("Developer");
  const [devLoading, setDevLoading] = useState(false);
  const [devError, setDevError] = useState<string | null>(null);

  const handleGitHubLogin = () => {
    // Full page navigation to backend OAuth authorization endpoint
    window.location.href = `${API_BASE}/auth/github/login`;
  };

  const handleDevSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!devUsername.trim()) return;
    setDevLoading(true);
    setDevError(null);
    try {
      const user = await devLogin(devUsername.trim());
      if (onDevLoginSuccess) {
        onDevLoginSuccess(user);
      }
    } catch (err: unknown) {
      setDevError(err instanceof Error ? err.message : "Dev login failed");
    } finally {
      setDevLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-gray-950 flex flex-col items-center justify-center p-4 text-white font-sans selection:bg-blue-600 selection:text-white relative overflow-hidden">
      {/* Background ambient glowing gradients */}
      <div className="absolute top-1/4 left-1/2 -translate-x-1/2 -translate-y-1/2 w-96 h-96 bg-blue-600/15 rounded-full blur-3xl pointer-events-none" />
      <div className="absolute bottom-1/3 left-1/3 -translate-x-1/2 w-80 h-80 bg-purple-600/15 rounded-full blur-3xl pointer-events-none" />

      {/* Main card */}
      <div className="relative z-10 w-full max-w-md bg-gray-900/80 border border-gray-800 backdrop-blur-xl rounded-2xl p-8 shadow-2xl flex flex-col items-center text-center">
        {/* App Logo */}
        <div className="w-14 h-14 rounded-2xl bg-gradient-to-tr from-blue-600 to-indigo-500 flex items-center justify-center text-xl font-bold shadow-lg shadow-blue-500/25 mb-5 ring-1 ring-white/20">
          🧠
        </div>

        {/* Title & Tagline */}
        <h1 className="text-2xl font-bold tracking-tight text-white mb-2">
          CodeBrain
        </h1>
        <p className="text-sm text-gray-400 mb-8 leading-relaxed">
          AI-Powered Codebase Understanding, Semantic Search &amp; Automated GitOps Repairs
        </p>

        {/* Primary OAuth Button: FULL PAGE REDIRECT */}
        <button
          onClick={handleGitHubLogin}
          className="w-full py-3.5 px-4 bg-gray-800 hover:bg-gray-750 active:bg-gray-700 text-white rounded-xl font-medium transition-all duration-150 flex items-center justify-center gap-3 border border-gray-700 hover:border-gray-600 shadow-md hover:shadow-lg group cursor-pointer"
        >
          {/* GitHub Octocat SVG */}
          <svg
            className="w-5 h-5 fill-current text-white group-hover:scale-105 transition-transform"
            viewBox="0 0 24 24"
          >
            <path d="M12 0C5.37 0 0 5.37 0 12c0 5.31 3.435 9.795 8.205 11.385.6.105.825-.255.825-.57 0-.285-.015-1.23-.015-2.235-3.015.555-3.795-.735-4.035-1.41-.135-.345-.72-1.41-1.23-1.695-.42-.225-1.02-.78-.015-.795.945-.015 1.62.87 1.845 1.23 1.08 1.815 2.805 1.305 3.495.99.105-.78.42-1.305.765-1.605-2.67-.3-5.46-1.335-5.46-5.925 0-1.305.465-2.385 1.23-3.225-.12-.3-.54-1.53.12-3.18 0 0 1.005-.315 3.3 1.23.96-.27 1.98-.405 3-.405s2.04.135 3 .405c2.295-1.56 3.3-1.23 3.3-1.23.66 1.65.24 2.88.12 3.18.765.84 1.23 1.905 1.23 3.225 0 4.605-2.805 5.625-5.475 5.925.435.375.81 1.095.81 2.22 0 1.605-.015 2.895-.015 3.3 0 .315.225.69.825.57A12.02 12.02 0 0024 12c0-6.63-5.37-12-12-12z" />
          </svg>
          <span>Connect with GitHub</span>
        </button>

        {/* Feature badges */}
        <div className="mt-8 pt-6 border-t border-gray-800/80 w-full grid grid-cols-3 gap-2 text-center text-xs text-gray-500">
          <div className="p-2 rounded-lg bg-gray-950/40">
            <span className="block text-gray-300 font-medium">Multi-tenant</span>
            <span>Isolated data</span>
          </div>
          <div className="p-2 rounded-lg bg-gray-950/40">
            <span className="block text-gray-300 font-medium">Sandbox</span>
            <span>Test-verified</span>
          </div>
          <div className="p-2 rounded-lg bg-gray-950/40">
            <span className="block text-gray-300 font-medium">Auto GitOps</span>
            <span>Automated PRs</span>
          </div>
        </div>

        {/* Quick Dev Login toggle for local testing */}
        <div className="mt-6 text-xs text-gray-500">
          <button
            onClick={() => setShowDevModal(!showDevModal)}
            className="text-gray-400 hover:text-blue-400 underline transition-colors cursor-pointer"
          >
            {showDevModal ? "Hide local test login" : "Local development login"}
          </button>
        </div>

        {showDevModal && (
          <form onSubmit={handleDevSubmit} className="mt-4 w-full p-3 bg-gray-950/70 border border-gray-800 rounded-xl text-left">
            <label className="block text-xs font-medium text-gray-300 mb-1">
              Dev Username:
            </label>
            <div className="flex gap-2">
              <input
                type="text"
                value={devUsername}
                onChange={(e) => setDevUsername(e.target.value)}
                className="flex-1 bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-blue-500"
                placeholder="Developer"
              />
              <button
                type="submit"
                disabled={devLoading}
                className="px-3 py-1.5 bg-blue-600 hover:bg-blue-500 text-white rounded-lg text-xs font-medium transition-colors disabled:opacity-50 cursor-pointer"
              >
                {devLoading ? "…" : "Sign In"}
              </button>
            </div>
            {devError && <p className="text-red-400 text-xs mt-1.5">{devError}</p>}
          </form>
        )}
      </div>

      {/* Footer */}
      <p className="mt-8 text-xs text-gray-600">
        CodeBrain &bull; BCG786 Major Project Phase II
      </p>
    </div>
  );
}
