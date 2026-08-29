import { Link, useNavigate } from "react-router-dom";
import { Code, Zap, BookOpen, GitMerge, ArrowRight } from "lucide-react";
import type { User } from "../types";
import { useState, useEffect } from "react";
import LoginScreen from "../components/LoginScreen";

interface HomePageProps {
  user: User | null;
  authLoading: boolean;
  onDevLoginSuccess: (u: User) => void;
}

export default function HomePage({ user, authLoading, onDevLoginSuccess }: HomePageProps) {
  const navigate = useNavigate();
  const [showLogin, setShowLogin] = useState(false);

  // If user is already logged in and tried to click login, just go to dashboard
  useEffect(() => {
    if (showLogin && user) {
      navigate("/dashboard");
    }
  }, [showLogin, user, navigate]);

  if (showLogin && !user) {
    return <LoginScreen onDevLoginSuccess={onDevLoginSuccess} />;
  }


  const handleGetStarted = () => {
    if (user) {
      navigate("/dashboard");
    } else {
      setShowLogin(true);
    }
  };

  return (
    <div className="min-h-screen w-full bg-[#1e1e1e] text-[#cccccc] font-sans overflow-y-auto">
      {/* Simple Header */}
      <nav className="h-16 flex items-center justify-between px-8 border-b border-[#3c3c3c]">
        <div className="flex items-center gap-3">
          <div className="bg-blue-600 p-2 rounded-lg shadow-lg shadow-blue-900/20">
            <Code size={24} className="text-white" />
          </div>
          <span className="text-white font-bold text-xl tracking-tight">CodeBrain</span>
        </div>
        <div>
          {user ? (
            <Link
              to="/dashboard"
              className="px-4 py-2 bg-[#2d2d2d] hover:bg-[#3c3c3c] text-white rounded-md font-medium transition-colors border border-[#3c3c3c]"
            >
              Go to Dashboard
            </Link>
          ) : (
            <button
              onClick={() => setShowLogin(true)}
              className="text-gray-300 hover:text-white font-medium transition-colors"
            >
              Log In
            </button>
          )}
        </div>
      </nav>

      {/* Hero Section */}
      <main className="max-w-5xl mx-auto px-6 pt-24 pb-16 flex flex-col items-center text-center">
        <h1 className="text-5xl md:text-6xl font-extrabold text-white tracking-tight mb-6 leading-tight">
          Understand, Fix, and Document <br className="hidden md:block" />
          <span className="text-transparent bg-clip-text bg-gradient-to-r from-blue-400 to-cyan-400">
            Your Entire Codebase
          </span>
        </h1>
        <p className="text-xl text-gray-400 mb-10 max-w-3xl">
          CodeBrain is an AI-powered IDE that connects directly to your GitHub repositories. 
          It automatically analyzes your code, detects errors, suggests fixes, and generates comprehensive documentation.
        </p>

        <button
          onClick={handleGetStarted}
          disabled={authLoading}
          className="group flex items-center gap-2 bg-blue-600 hover:bg-blue-500 text-white px-8 py-4 rounded-full font-bold text-lg transition-all transform hover:scale-105 shadow-[0_0_20px_rgba(37,99,235,0.3)] disabled:opacity-50 disabled:cursor-not-allowed"
        >
          {authLoading ? "Loading..." : user ? "Go to Dashboard" : "Connect with GitHub"}
          <ArrowRight className="group-hover:translate-x-1 transition-transform" />
        </button>

        {/* Feature Highlights */}
        <div className="grid md:grid-cols-2 gap-8 mt-32 w-full text-left">
          <div className="bg-[#252526] p-8 rounded-2xl border border-[#3c3c3c] hover:border-blue-500/50 transition-colors">
            <div className="bg-blue-900/30 w-12 h-12 rounded-lg flex items-center justify-center mb-6">
              <Zap className="text-blue-400" size={24} />
            </div>
            <h3 className="text-xl font-bold text-white mb-3">Automatic Code Analysis</h3>
            <p className="text-gray-400 leading-relaxed">
              Instantly analyzes your repository structure and code to build a complete semantic understanding of your project.
            </p>
          </div>

          <div className="bg-[#252526] p-8 rounded-2xl border border-[#3c3c3c] hover:border-blue-500/50 transition-colors">
            <div className="bg-red-900/30 w-12 h-12 rounded-lg flex items-center justify-center mb-6">
              <Code className="text-red-400" size={24} />
            </div>
            <h3 className="text-xl font-bold text-white mb-3">AI-Assisted Error Fixing</h3>
            <p className="text-gray-400 leading-relaxed">
              Detects bugs and linting errors automatically, providing inline AI suggestions that you can apply with one click.
            </p>
          </div>

          <div className="bg-[#252526] p-8 rounded-2xl border border-[#3c3c3c] hover:border-blue-500/50 transition-colors">
            <div className="bg-emerald-900/30 w-12 h-12 rounded-lg flex items-center justify-center mb-6">
              <BookOpen className="text-emerald-400" size={24} />
            </div>
            <h3 className="text-xl font-bold text-white mb-3">Auto-Generated Documentation</h3>
            <p className="text-gray-400 leading-relaxed">
              Creates exhaustive, 16-section master documentation suites for your codebase with Mermaid flowcharts included.
            </p>
          </div>

          <div className="bg-[#252526] p-8 rounded-2xl border border-[#3c3c3c] hover:border-blue-500/50 transition-colors">
            <div className="bg-purple-900/30 w-12 h-12 rounded-lg flex items-center justify-center mb-6">
              <GitMerge className="text-purple-400" size={24} />
            </div>
            <h3 className="text-xl font-bold text-white mb-3">GitHub CI/CD Integration</h3>
            <p className="text-gray-400 leading-relaxed">
              Seamlessly integrates with your existing workflow. Fixes are opened as Pull Requests directly in your repository.
            </p>
          </div>
        </div>
      </main>

      {/* Footer */}
      <footer className="border-t border-[#3c3c3c] py-8 text-center text-sm text-gray-500">
        <p>&copy; {new Date().getFullYear()} CodeBrain. AI-Powered IDE.</p>
      </footer>
    </div>
  );
}
