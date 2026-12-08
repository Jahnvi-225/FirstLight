"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity, Boxes, GitBranch, LayoutDashboard, Radar, Settings, Siren,
} from "lucide-react";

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
    <aside className="w-56 shrink-0 bg-sidebar border-r border-edge flex flex-col">
      <div className="px-5 py-5 border-b border-edge">
        <div className="flex items-center gap-2">
          <Activity className="w-5 h-5 text-emerald-400" />
          <span className="font-semibold tracking-tight">OpsPilot</span>
        </div>
        <p className="text-xs text-gray-500 mt-1">AI investigation console</p>
      </div>
      <nav className="flex-1 py-3 px-3 space-y-1">
        {NAV.map(({ href, label, icon: Icon }) => {
          const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
          return (
            <Link
              key={href}
              href={href}
              className={`flex items-center gap-3 px-3 py-2 rounded-md text-sm transition-colors ${
                active
                  ? "bg-gray-800 text-white"
                  : "text-gray-400 hover:text-gray-200 hover:bg-gray-800/60"
              }`}
            >
              <Icon className="w-4 h-4" />
              {label}
            </Link>
          );
        })}
      </nav>
      <div className="px-5 py-4 border-t border-edge text-xs text-gray-600">
        local dev · read-only
      </div>
    </aside>
  );
}
