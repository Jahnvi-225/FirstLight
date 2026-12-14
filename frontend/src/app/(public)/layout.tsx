import Link from "next/link";
import { Activity } from "lucide-react";

export default function PublicLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="min-h-screen flex flex-col">
      <header className="border-b border-edge bg-panel backdrop-blur sticky top-0 z-10">
        <div className="max-w-6xl mx-auto px-6 h-16 flex items-center justify-between">
          <Link href="/" className="flex items-center gap-3">
            <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-emerald-400 to-cyan-500 flex items-center justify-center">
              <Activity className="w-4 h-4 text-slate-950" strokeWidth={2.5} />
            </div>
            <span className="font-bold tracking-tight text-lg accent-text">FirstLight</span>
          </Link>
          <nav className="flex items-center gap-3 text-sm">
            <Link href="/login" className="text-gray-400 hover:text-gray-100 px-3 py-2 rounded-lg hover:bg-white/[0.04] transition-colors">
              Log in
            </Link>
            <Link href="/register" className="bg-gradient-to-r from-emerald-500 to-cyan-500 hover:from-emerald-400 hover:to-cyan-400 text-white font-medium rounded-lg px-4 py-2 shadow-lg shadow-emerald-500/20 transition-all">
              Get Started
            </Link>
          </nav>
        </div>
      </header>
      <main className="flex-1">{children}</main>
      <footer className="border-t border-edge py-6 text-center text-xs text-gray-600">
        FirstLight — AI-assisted DevOps investigation. Read-only integrations; recommendations only, no automated remediation.
      </footer>
    </div>
  );
}
