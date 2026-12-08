"use client";

import { ReactNode } from "react";
import { AlertTriangle, Loader2, RefreshCw } from "lucide-react";
import { ApiRequestError } from "@/lib/api";

export function SeverityBadge({ severity }: { severity: string }) {
  const colors: Record<string, string> = {
    critical: "bg-red-500/15 text-red-400 border-red-500/30",
    high: "bg-orange-500/15 text-orange-400 border-orange-500/30",
    medium: "bg-amber-500/15 text-amber-400 border-amber-500/30",
    low: "bg-sky-500/15 text-sky-400 border-sky-500/30",
  };
  return (
    <span className={`inline-flex px-2 py-0.5 rounded border text-xs font-medium capitalize ${colors[severity] ?? colors.medium}`}>
      {severity}
    </span>
  );
}

export function StatusBadge({ status }: { status: string }) {
  const colors: Record<string, string> = {
    completed: "bg-emerald-500/15 text-emerald-400 border-emerald-500/30",
    investigating: "bg-blue-500/15 text-blue-400 border-blue-500/30",
    failed: "bg-red-500/15 text-red-400 border-red-500/30",
    ok: "bg-emerald-500/15 text-emerald-400 border-emerald-500/30",
    degraded: "bg-amber-500/15 text-amber-400 border-amber-500/30",
    unreachable: "bg-red-500/15 text-red-400 border-red-500/30",
  };
  return (
    <span className={`inline-flex px-2 py-0.5 rounded border text-xs font-medium capitalize ${colors[status] ?? "bg-gray-700/40 text-gray-300 border-gray-600"}`}>
      {status}
    </span>
  );
}

export function Card({ title, children, action, className = "" }: {
  title?: string; children: ReactNode; action?: ReactNode; className?: string;
}) {
  return (
    <section className={`bg-panel border border-edge rounded-lg ${className}`}>
      {(title || action) && (
        <header className="flex items-center justify-between px-4 py-3 border-b border-edge">
          <h2 className="text-sm font-medium text-gray-300">{title}</h2>
          {action}
        </header>
      )}
      <div className="p-4">{children}</div>
    </section>
  );
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 text-gray-400 text-sm py-6 justify-center">
      <Loader2 className="w-4 h-4 animate-spin" /> {label}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const msg = error instanceof ApiRequestError
    ? `${error.code}: ${error.message}`
    : error instanceof Error ? error.message : "Unexpected error";
  return (
    <div className="flex flex-col items-center gap-2 py-8 text-center">
      <AlertTriangle className="w-6 h-6 text-amber-400" />
      <p className="text-sm text-gray-400 max-w-md">{msg}</p>
      {onRetry && (
        <button onClick={onRetry}
          className="mt-1 inline-flex items-center gap-1.5 text-xs text-gray-300 border border-edge rounded px-3 py-1.5 hover:bg-gray-800">
          <RefreshCw className="w-3.5 h-3.5" /> Retry
        </button>
      )}
    </div>
  );
}

export function EmptyState({ message }: { message: string }) {
  return <p className="text-sm text-gray-500 py-6 text-center">{message}</p>;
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
  const color = pct >= 70 ? "bg-emerald-500" : pct >= 40 ? "bg-amber-500" : "bg-gray-500";
  return (
    <div className="flex items-center gap-2">
      <div className="w-24 h-1.5 bg-gray-800 rounded-full overflow-hidden">
        <div className={`h-full ${color}`} style={{ width: `${pct}%` }} />
      </div>
      <span className="text-xs text-gray-400 tabular-nums">{pct}%</span>
    </div>
  );
}
