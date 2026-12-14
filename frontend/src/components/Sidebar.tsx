"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import {
  Activity, Boxes, FolderKanban, LayoutDashboard, LogOut, Settings, Siren,
} from "lucide-react";
import ThemeToggle from "./ThemeToggle";
import { api } from "@/lib/api";
import { getUser, logout } from "@/lib/auth";
import { getSelectedProjectId, PROJECT_CHANGE_EVENT } from "@/lib/project";
import type { Project } from "@/lib/types";

const NAV = [
  { href: "/dashboard", label: "Overview", icon: LayoutDashboard },
  { href: "/projects", label: "Projects", icon: FolderKanban },
  { href: "/infrastructure", label: "Infrastructure", icon: Boxes },
  { href: "/incidents", label: "Incidents", icon: Siren },
  { href: "/settings", label: "Settings", icon: Settings },
];

export default function Sidebar() {
  const pathname = usePathname();
  const user = typeof window !== "undefined" ? getUser() : null;
  const [projects, setProjects] = useState<Project[]>([]);
  const [selected, setSelected] = useState<string>("");

  useEffect(() => {
    let cancelled = false;
    const load = () => {
      api.listProjects().then((list) => {
        if (cancelled) return;
        setProjects(list);
        const cur = getSelectedProjectId();
        setSelected(cur && list.some((p) => p.id === cur) ? cur : "");
      }).catch(() => {});
    };
    load();
    window.addEventListener(PROJECT_CHANGE_EVENT, load);
    return () => { cancelled = true; window.removeEventListener(PROJECT_CHANGE_EVENT, load); };
  }, []);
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
      {selected && (
        <div className="px-3 pb-2">
          <label className="block text-[10px] uppercase tracking-wider text-gray-600 mb-1 px-1">
            Active project
          </label>
          <Link href="/projects"
            className="flex items-center justify-between gap-2 bg-gray-900 border border-edge rounded-lg px-2.5 py-2 text-xs text-gray-200 hover:border-emerald-500/50 transition-colors">
            <span className="truncate">{projects.find((p) => p.id === selected)?.name ?? "Project"}</span>
            <span className="text-gray-600 shrink-0">change →</span>
          </Link>
        </div>
      )}
      <nav className="flex-1 py-4 px-3 space-y-1">
        {NAV.map(({ href, label, icon: Icon }) => {
          const active = pathname.startsWith(href);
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
              <Icon className={`w-[18px] h-[18px] transition-colors ${active ? "text-emerald-300" : "text-gray-500 group-hover:text-gray-300"}`} />
              {label}
              {active && <span className="ml-auto w-1.5 h-1.5 rounded-full bg-emerald-400" />}
            </Link>
          );
        })}
      </nav>
      <div className="px-5 py-4 border-t border-white/[0.06] space-y-3">
        <div className="flex items-center justify-between">
          <span className="relative flex h-2 w-2">
            <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-60" />
            <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500" />
          </span>
          <div className="flex items-center gap-2">
            <ThemeToggle />
            <button onClick={logout} title="Sign out"
              className="text-gray-500 hover:text-red-400 transition-colors">
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        </div>
        {user && <p className="text-[11px] text-gray-600 truncate">{user.email}</p>}
      </div>
    </aside>
  );
}
