"use client";

import { ReactNode } from "react";
import { AlertTriangle, Loader2, RefreshCw } from "lucide-react";
import { ApiRequestError } from "@/lib/api";

export function SeverityBadge({ severity }: { severity: string }) {
  const styles: Record<string, string> = {
    critical: "bg-red-500/15 text-red-300 border-red-500/40 shadow-[0_0_12px_rgba(239,68,68,0.15)]",
    high: "bg-orange-500/15 text-orange-300 border-orange-500/40",
    medium: "bg-amber-500/15 text-amber-300 border-amber-500/40",
    low: "bg-sky-500/15 text-sky-300 border-sky-500/40",
  };
  return (
    <span className={`inline-flex px-2.5 py-0.5 rounded-full border text-[11px] font-semibold uppercase tracking-wide ${styles[severity] ?? styles.medium}`}>
      {severity}
    </span>
  );
}

export function StatusBadge({ status }: { status: string }) {
  const styles: Record<string, string> = {
    queued: "bg-indigo-500/15 text-indigo-300 border-indigo-500/40",
    completed: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
    investigating: "bg-blue-500/15 text-blue-300 border-blue-500/40 animate-pulse",
    failed: "bg-red-500/15 text-red-300 border-red-500/40",
    ok: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
    degraded: "bg-amber-500/15 text-amber-300 border-amber-500/40",
    unreachable: "bg-red-500/15 text-red-300 border-red-500/40",
  };
  return (
    <span className={`inline-flex px-2.5 py-0.5 rounded-full border text-[11px] font-semibold capitalize ${styles[status] ?? "bg-gray-700/40 text-gray-300 border-gray-600"}`}>
      {status}
    </span>
  );
}

export function Card({ title, children, action, className = "" }: {
  title?: string; children: ReactNode; action?: ReactNode; className?: string;
}) {
  return (
    <section className={`card-surface ${className}`}>
      {(title || action) && (
        <header className="flex items-center justify-between px-5 py-3.5 border-b border-white/[0.05]">
          <h2 className="text-sm font-semibold text-gray-200 tracking-wide">{title}</h2>
          {action}
        </header>
      )}
      <div className="p-5">{children}</div>
    </section>
  );
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2.5 text-gray-400 text-sm py-8 justify-center">
      <Loader2 className="w-4 h-4 animate-spin text-emerald-400" /> {label}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const msg = error instanceof ApiRequestError
    ? `${error.code}: ${error.message}`
    : error instanceof Error ? error.message : "Unexpected error";
  return (
    <div className="flex flex-col items-center gap-3 py-10 text-center">
      <div className="w-10 h-10 rounded-full bg-amber-500/10 border border-amber-500/30 flex items-center justify-center">
        <AlertTriangle className="w-5 h-5 text-amber-400" />
      </div>
      <p className="text-sm text-gray-400 max-w-md">{msg}</p>
      {onRetry && (
        <button onClick={onRetry}
          className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-300 border border-emerald-500/30 rounded-lg px-3 py-1.5 hover:bg-emerald-500/10 transition-colors">
          <RefreshCw className="w-3.5 h-3.5" /> Retry
        </button>
      )}
    </div>
  );
}

export function EmptyState({ message }: { message: string }) {
  return <p className="text-sm text-gray-500 py-8 text-center">{message}</p>;
}

export function Skeleton({ className = "" }: { className?: string }) {
  return <div className={`animate-pulse rounded bg-gray-800/70 ${className}`} />;
}

export function Unavailable({ label }: { label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-gray-500">
      <span className="w-1.5 h-1.5 rounded-full bg-gray-600" /> {label} unavailable
    </span>
  );
}

export function ConfidenceBar({ value }: { value: number }) {
  const pct = Math.round(Math.min(1, Math.max(0, value)) * 100);
  const bar = pct >= 70 ? "from-emerald-500 to-teal-400" : pct >= 40 ? "from-amber-500 to-orange-400" : "from-gray-500 to-gray-400";
  return (
    <div className="flex items-center gap-2.5">
      <div className="w-28 h-2 bg-gray-800/80 rounded-full overflow-hidden border border-white/[0.04]">
        <div className={`h-full bg-gradient-to-r ${bar} rounded-full transition-all`} style={{ width: `${pct}%` }} />
      </div>
      <span className="text-xs font-semibold text-gray-300 tabular-nums">{pct}%</span>
    </div>
  );
}
