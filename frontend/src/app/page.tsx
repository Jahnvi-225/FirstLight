"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { api } from "@/lib/api";
import type {
  ConnectorHealth, InvestigationHealth, InvestigationListItem,
  PrometheusMatrix,
} from "@/lib/types";
import { Card, ConfidenceBar, EmptyState, ErrorState, Loading, SeverityBadge, StatusBadge } from "@/components/ui";

interface ChartPoint { t: number; [k: string]: number }

function useAsync<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const load = useCallback(() => {
    setLoading(true); setError(null);
    fn().then(setData).catch(setError).finally(() => setLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => { load(); }, [load]);
  return { data, error, loading, reload: load };
}

function matrixToPoints(m: PrometheusMatrix | null, key: string): ChartPoint[] {
  if (!m?.data?.result?.length) return [];
  const series = m.data.result[0];
  return series.values.map(([ts, v]) => ({ t: ts * 1000, [key]: parseFloat(v) || 0 }));
}

function mergePoints(...series: ChartPoint[][]): ChartPoint[] {
  const map = new Map<number, ChartPoint>();
  for (const pts of series) {
    for (const p of pts) {
      const t = p.t;
      map.set(t, { ...map.get(t), ...p });
    }
  }
  return [...map.values()].sort((a, b) => a.t - b.t);
}

function rangeQuery(query: string, minutes = 30) {
  const end = Math.floor(Date.now() / 1000);
  return api.prometheusQueryRange(query, end - minutes * 60, end, "60s");
}

const CHARTS = [
  { key: "reqRate", label: "Request rate (req/s)", query: "sum(rate(shoppulse_http_requests_total[5m]))", color: "#34d399" },
  { key: "errRate", label: "Error rate (err/s)", query: "sum(rate(shoppulse_http_errors_total[5m]))", color: "#f87171" },
  { key: "p95", label: "Latency p95 (s)", query: "histogram_quantile(0.95, sum(rate(shoppulse_http_request_duration_seconds_bucket[5m])) by (le))", color: "#fbbf24" },
  { key: "dbWait", label: "DB pool waiting", query: "shoppulse_db_pool_waiting_queries", color: "#a78bfa" },
];

export default function OverviewPage() {
  const invHealth = useAsync(() => api.investigationHealth());
  const connHealth = useAsync(async () => {
    const names = ["prometheus", "loki", "shoppulse", "github"] as const;
    const out: Record<string, ConnectorHealth> = {};
    await Promise.all(names.map(async (n) => {
      try { out[n] = await api.connectorHealth(n); } catch { out[n] = { status: "unreachable" }; }
    }));
    return out;
  });
  const recent = useAsync(() => api.listInvestigations({ limit: 5 }));
  const shoppulse = useAsync(() => api.shoppulseHealthDetails().catch(() => null));
  const commits = useAsync(() => api.githubCommits(3).catch(() => null));
  const charts = useAsync(async () => {
    const results = await Promise.all(CHARTS.map((c) => rangeQuery(c.query).catch(() => null)));
    return results;
  });

  const ih: InvestigationHealth | null = invHealth.data;
  const integrationsUp = connHealth.data
    ? Object.values(connHealth.data).filter((c) => c.reachable ?? c.healthy ?? c.status === "ok").length
    : 0;

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-xl font-semibold">Overview</h1>
        <p className="text-sm text-gray-500">ShopPulse observability · AI investigation engine</p>
      </header>

      {/* top stat row */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <Card><Stat label="Engine" value={ih ? (ih.status === "ok" ? "Operational" : "Degraded") : "…"}
          sub={ih ? `${ih.mcp_tools_available} MCP tools` : undefined} /></Card>
        <Card><Stat label="MCP reachable" value={ih ? (ih.mcp_reachable ? "Yes" : "No") : "…"} /></Card>
        <Card><Stat label="Integrations" value={connHealth.data ? `${integrationsUp}/4` : "…"} /></Card>
        <Card><Stat label="Investigations" value={recent.data ? String(recent.data.total) : "…"} /></Card>
      </div>

      {/* charts */}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        {CHARTS.map((c, i) => {
          const pts = matrixToPoints(charts.data?.[i] ?? null, c.key);
          return (
            <Card key={c.key} title={c.label}>
              {charts.loading ? <Loading /> : pts.length === 0
                ? <EmptyState message="No metric data in window" />
                : (
                  <div className="h-44">
                    <ResponsiveContainer>
                      <LineChart data={pts} margin={{ left: -18, right: 8, top: 4, bottom: 0 }}>
                        <CartesianGrid stroke="#1f2937" vertical={false} />
                        <XAxis dataKey="t" tickFormatter={(t) => new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} stroke="#4b5563" fontSize={11} tickLine={false} />
                        <YAxis stroke="#4b5563" fontSize={11} tickLine={false} axisLine={false} />
                        <Tooltip contentStyle={{ background: "#111827", border: "1px solid #1f2937", fontSize: 12 }} labelFormatter={(t) => new Date(Number(t)).toLocaleTimeString()} />
                        <Line type="monotone" dataKey={c.key} stroke={c.color} dot={false} strokeWidth={1.5} isAnimationActive={false} />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                )}
            </Card>
          );
        })}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        {/* recent investigations */}
        <Card title="Recent investigations" className="lg:col-span-2"
          action={<Link href="/investigations" className="text-xs text-gray-400 hover:text-white">View all</Link>}>
          {recent.loading ? <Loading /> : recent.error ? <ErrorState error={recent.error} onRetry={recent.reload} />
            : !recent.data?.items.length ? <EmptyState message="No investigations yet" /> : (
              <table className="w-full text-sm">
                <tbody>
                  {recent.data.items.map((i: InvestigationListItem) => (
                    <tr key={i.id} className="border-b border-edge/60 last:border-0">
                      <td className="py-2.5 pr-3">
                        <Link href={`/investigations/${i.id}`} className="font-mono text-xs text-sky-400 hover:underline">{i.id}</Link>
                        <div className="text-xs text-gray-500 truncate max-w-[280px]">{i.incident_description}</div>
                      </td>
                      <td className="py-2.5"><SeverityBadge severity={i.severity} /></td>
                      <td className="py-2.5"><StatusBadge status={i.status} /></td>
                      <td className="py-2.5 text-right">
                        {i.confidence != null ? <ConfidenceBar value={i.confidence} /> : <span className="text-xs text-gray-600">—</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
        </Card>

        {/* right column: app health + deployments */}
        <div className="space-y-4">
          <Card title="ShopPulse health">
            {shoppulse.loading ? <Loading /> : !shoppulse.data ? <p className="text-xs text-gray-500">Unavailable</p> : (
              <dl className="space-y-1.5 text-sm">
                {Object.entries(shoppulse.data as Record<string, unknown>).slice(0, 8).map(([k, v]) => (
                  <div key={k} className="flex justify-between gap-2">
                    <dt className="text-gray-500 text-xs capitalize">{k.replace(/_/g, " ")}</dt>
                    <dd className="text-xs text-gray-300 truncate max-w-[140px]">{typeof v === "object" ? JSON.stringify(v) : String(v)}</dd>
                  </div>
                ))}
              </dl>
            )}
          </Card>
          <Card title="Recent commits">
            {commits.loading ? <Loading /> : !commits.data ? <p className="text-xs text-gray-500">GitHub unavailable</p> : (
              <ul className="space-y-2 text-sm">
                {((commits.data.commits as { sha?: string; commit?: { message?: string }; author?: { login?: string } }[]) ?? []).slice(0, 3).map((c) => (
                  <li key={c.sha} className="flex gap-2">
                    <span className="font-mono text-xs text-gray-500 pt-0.5">{c.sha?.slice(0, 7)}</span>
                    <div className="min-w-0">
                      <p className="text-xs text-gray-300 truncate">{c.commit?.message?.split("\n")[0]}</p>
                      <p className="text-[10px] text-gray-600">{c.author?.login ?? "unknown"}</p>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}

function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div>
      <p className="text-xs text-gray-500">{label}</p>
      <p className="text-lg font-semibold mt-1">{value}</p>
      {sub && <p className="text-xs text-gray-600">{sub}</p>}
    </div>
  );
}
