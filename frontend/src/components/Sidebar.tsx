"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity, Boxes, GitBranch, LayoutDashboard, Radar, Settings, Siren,
} from "lucide-react";
import ThemeToggle from "./ThemeToggle";

const NAV = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/infrastructure", label: "Infrastructure", icon: Boxes },
  { href: "/incidents", label: "Incidents", icon: Siren },
  { href: "/investigations", label: "Investigations", icon: Radar },
  { href: "/integrations", label: "Integrations", icon: GitBranch },
  { href: "/settings", label: "Settings", icon: Settings },
];

export default function Sidebar() {
  const pathname = usePathname();
  return (
    <aside className="w-60 shrink-0 bg-sidebar backdrop-blur border-r border-white/[0.06] flex flex-col sticky top-0 h-screen">
      <div className="px-5 py-6 border-b border-white/[0.06]">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-lg bg-gradient-to-br from-emerald-400 to-cyan-500 flex items-center justify-center shadow-lg shadow-emerald-500/20">
            <Activity className="w-5 h-5 text-slate-950" strokeWidth={2.5} />
          </div>
          <div>
            <span className="font-bold tracking-tight text-lg accent-text">FirstLight</span>
            <p className="text-[11px] text-gray-500 -mt-0.5">AI investigation console</p>
          </div>
        </div>
      </div>
      <nav className="flex-1 py-4 px-3 space-y-1">
        {NAV.map(({ href, label, icon: Icon }) => {
          const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
          return (
            <Link
              key={href}
              href={href}
              className={`group flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-all ${
                active
                  ? "nav-active"
                  : "text-gray-400 hover:text-gray-100 hover:bg-white/[0.04]"
              }`}
            >
              <Icon className={`w-4.5 h-4.5 w-[18px] h-[18px] transition-colors ${active ? "text-emerald-300" : "text-gray-500 group-hover:text-gray-300"}`} />
              {label}
              {active && <span className="ml-auto w-1.5 h-1.5 rounded-full bg-emerald-400" />}
            </Link>
          );
        })}
      </nav>
      <div className="px-5 py-4 border-t border-white/[0.06] space-y-3">
        <div className="flex items-center gap-2">
          <span className="relative flex h-2 w-2">
            <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-60" />
            <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500" />
          </span>
          <span className="text-xs text-gray-500">local dev · read-only</span>
        </div>
        <ThemeToggle />
      </div>
    </aside>
  );
}
