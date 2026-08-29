import { Link, useLocation } from "react-router-dom";
import { User, LogOut, Code, Book } from "lucide-react";
import type { User as UserType } from "../types";
import { logout } from "../api";

interface NavigationProps {
  user: UserType | null;
  onLogout: () => void;
}

export default function Navigation({ user, onLogout }: NavigationProps) {
  const location = useLocation();

  const handleLogout = async () => {
    try {
      await logout();
    } catch {
      // ignore
    } finally {
      onLogout();
    }
  };

  return (
    <nav className="h-12 w-full bg-[#1e1e1e] border-b border-[#3c3c3c] flex items-center justify-between px-4 shrink-0 shadow-sm z-10">
      <div className="flex items-center gap-6">
        <Link to="/dashboard" className="flex items-center gap-2 text-white font-bold text-lg tracking-tight hover:text-blue-400 transition-colors">
          <div className="bg-blue-600 p-1.5 rounded-md">
            <Code size={18} className="text-white" />
          </div>
          CodeBrain
        </Link>
        <div className="flex items-center gap-1">
          <Link
            to="/dashboard"
            className={`px-3 py-1.5 rounded-md text-sm font-medium transition-colors ${
              location.pathname === "/dashboard"
                ? "bg-[#3c3c3c] text-white"
                : "text-gray-400 hover:text-gray-200 hover:bg-[#2d2d2d]"
            }`}
          >
            Dashboard
          </Link>
          <Link
            to="/docs"
            className={`px-3 py-1.5 rounded-md text-sm font-medium transition-colors flex items-center gap-1.5 ${
              location.pathname.startsWith("/docs")
                ? "bg-[#3c3c3c] text-white"
                : "text-gray-400 hover:text-gray-200 hover:bg-[#2d2d2d]"
            }`}
          >
            <Book size={14} />
            Documentation
          </Link>
        </div>
      </div>
      <div className="flex items-center gap-4">
        {user ? (
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-2 text-sm text-gray-300 bg-[#2d2d2d] px-2.5 py-1 rounded-full border border-[#3c3c3c]">
              <User size={14} />
              <span>{user.username}</span>
            </div>
            <button
              onClick={handleLogout}
              className="flex items-center gap-1.5 text-sm text-gray-400 hover:text-red-400 transition-colors px-2 py-1 rounded-md hover:bg-[#2d2d2d]"
              title="Log Out"
            >
              <LogOut size={16} />
              <span className="hidden sm:inline">Logout</span>
            </button>
          </div>
        ) : null}
      </div>
    </nav>
  );
}
