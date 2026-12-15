"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { api } from "@/lib/api";
import { getUser } from "@/lib/auth";
import { getSelectedProjectId, PROJECT_CHANGE_EVENT } from "@/lib/project";
import type {
  ConnectorHealth, InvestigationHealth, InvestigationListItem,
  ProjectStatus, PrometheusMatrix,
} from "@/lib/types";
import { Card, ConfidenceBar, EmptyState, ErrorState, Loading, SeverityBadge, StatusBadge } from "@/components/ui";
import { useTheme } from "@/lib/theme";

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


const CHARTS = [
  { key: "reqRate", label: "Request rate (req/s)", query: "sum(rate(shoppulse_http_requests_total[5m]))", color: "#34d399", fill: "rgba(52,211,153,0.08)" },
  { key: "errRate", label: "Error rate (err/s)", query: "sum(rate(shoppulse_http_errors_total[5m]))", color: "#fb7185", fill: "rgba(251,113,133,0.08)" },
  { key: "p95", label: "Latency p95 (s)", query: "histogram_quantile(0.95, sum(rate(shoppulse_http_request_duration_seconds_bucket[5m])) by (le))", color: "#fbbf24", fill: "rgba(251,191,36,0.08)" },
  { key: "dbWait", label: "DB pool waiting", query: "shoppulse_db_pool_waiting_queries", color: "#a78bfa", fill: "rgba(167,139,250,0.08)" },
];

export default function OverviewPage() {
  const [theme] = useTheme();
  const light = theme === "light";
  const [projectId, setProjectId] = useState<string | null>(null);
  // The env-global ShopPulse dashboard target is admin-only; other users
  // only ever see their own project-scoped data.
  const isAdmin = Boolean(getUser()?.is_admin);

  useEffect(() => {
    const sync = () => setProjectId(getSelectedProjectId());
    sync();
    window.addEventListener(PROJECT_CHANGE_EVENT, sync);
    return () => window.removeEventListener(PROJECT_CHANGE_EVENT, sync);
  }, []);

  const invHealth = useAsync(() => api.investigationHealth());
  const projectStatus = useAsync(
    () => (projectId ? api.getProjectStatus(projectId).catch(() => null) : Promise.resolve(null)),
    [projectId]);
  // Live ShopPulse charts only make sense for the shoppulse-profile project
  // on the admin demo target - everything else is project-scoped.
  const isShoppulseProject = projectStatus.data?.project.profile === "shoppulse";
  const showLegacyTarget = isAdmin && isShoppulseProject;

  const recent = useAsync(
    () => (projectId
      ? api.listInvestigations({ limit: 5, project_id: projectId })
      : Promise.resolve({ items: [], total: 0, limit: 5, offset: 0 })),
    [projectId]);
  const shoppulse = useAsync(() => (showLegacyTarget ? api.shoppulseHealthDetails().catch(() => null) : Promise.resolve(null)));
  const commits = useAsync(() => (showLegacyTarget ? api.githubCommits(3).catch(() => null) : Promise.resolve(null)));
  const projectDetail = useAsync(
    () => (projectId ? api.getProject(projectId).catch(() => null) : Promise.resolve(null)),
    [projectId]);
  const detectedCaps = Object.keys(
    (((projectDetail.data?.context as Record<string, unknown> | undefined)?.metrics as Record<string, unknown> | undefined)?.mappings as Record<string, unknown> | undefined) ?? {}
  );
  const capMappings = (((projectDetail.data?.context as Record<string, unknown> | undefined)?.metrics as Record<string, unknown> | undefined)?.mappings ?? {}) as Record<string, { queries: { name: string; instant: string }[] }>;
  const capEntries = Object.entries(capMappings);
  // Project-scoped metric charts: run each capability's PromQL as a range
  // query against THIS project's Prometheus (never the legacy target).
  const capCharts = useAsync(async () => {
    if (!projectId || !capEntries.length) return [];
    const end = Math.floor(Date.now() / 1000);
    const out: { capability: string; matrix: PrometheusMatrix | null }[] = [];
    for (const [cap, m] of capEntries) {
      const q = m.queries?.[0]?.instant;
      if (!q) continue;
      const matrix = await api.projectMetricsQueryRange(projectId, q, end - 1800, end, "60s").catch(() => null);
      out.push({ capability: cap, matrix });
    }
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, projectDetail.data]);
  // Classic metric charts now run against the SELECTED project's
  // Prometheus - same queries as before, but project-scoped.
  const charts = useAsync(async () => {
    if (!projectId) return [] as (PrometheusMatrix | null)[];
    const end = Math.floor(Date.now() / 1000);
    return Promise.all(CHARTS.map((c) =>
      api.projectMetricsQueryRange(projectId, c.query, end - 1800, end, "60s").catch(() => null)));
  }, [projectId]);
  const classicHasData = Boolean(charts.data?.some((m) => (m?.data?.result?.length ?? 0) > 0));

  const ih: InvestigationHealth | null = invHealth.data;

  if (!projectId) {
    return (
      <div className="space-y-6">
        <header>
          <h1 className="text-2xl font-bold accent-text">Overview</h1>
        </header>
        <Card>
          <EmptyState message="No project selected — pick a project on the Projects page to see its dashboard" />
          <p className="text-center -mt-6 pb-4">
            <Link href="/projects" className="text-sm text-emerald-400 hover:text-emerald-300">Go to Projects →</Link>
          </p>
        </Card>
      </div>
    );
  }

  const projectIntegrations = projectStatus.data?.integrations ?? [];
  const integrationsUp = projectIntegrations.filter((i) => i.status === "connected").length;

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-bold accent-text">Overview</h1>
        <p className="text-sm text-gray-500 mt-1">
          {projectStatus.data
            ? <>Project: <span className="text-gray-300 font-medium">{projectStatus.data.project.name}</span>
                <span className="text-gray-600"> · {projectStatus.data.project.environment}</span></>
            : "Project observability · AI investigation engine"}
        </p>
      </header>

      {/* top stat row */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <StatCard label="Engine" value={ih ? (ih.status === "ok" ? "Operational" : "Degraded") : "…"}
          sub={ih ? `${ih.mcp_tools_available} MCP tools` : undefined}
          tone={ih?.status === "ok" ? "good" : "warn"} />
        <StatCard label="MCP reachable" value={ih ? (ih.mcp_reachable ? "Yes" : "No") : "…"}
          tone={ih?.mcp_reachable ? "good" : "bad"} />
        <StatCard label="Integrations" value={projectStatus.data ? `${integrationsUp}/${projectIntegrations.length || "—"}` : "…"}
          tone={projectIntegrations.length > 0 && integrationsUp === projectIntegrations.length ? "good" : "warn"} />
        <StatCard label="Investigations" value={recent.data ? String(recent.data.total) : "…"} />
      </div>

      {/* charts — live ShopPulse metrics only on the admin demo target */}
      {!classicHasData ? (
        capCharts.data?.length ? (
          <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
            {capCharts.data.map(({ capability, matrix }, idx) => {
              const pts = matrixToPoints(matrix, "v");
              return (
                <Card key={capability} title={capability.replace(/_/g, " ")} className="min-w-0">
                  {capCharts.loading ? <Loading /> : pts.length === 0
                    ? <EmptyState message="No metric data in window" />
                    : (
                      <div className="h-44">
                        <ResponsiveContainer>
                          <LineChart data={pts} margin={{ left: -18, right: 8, top: 4, bottom: 0 }}>
                            <CartesianGrid stroke={light ? "rgba(100,116,139,0.18)" : "rgba(148,163,184,0.08)"} vertical={false} />
                            <XAxis dataKey="t" tickFormatter={(t) => new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} stroke={light ? "#94a3b8" : "#475569"} fontSize={11} tickLine={false} axisLine={false} />
                            <YAxis stroke={light ? "#94a3b8" : "#475569"} fontSize={11} tickLine={false} axisLine={false} width={40} />
                            <Tooltip contentStyle={{ background: light ? "#ffffff" : "#0d1526", border: `1px solid ${light ? "#e2e8f0" : "rgba(148,163,184,0.15)"}`, borderRadius: 8, fontSize: 12, boxShadow: "0 8px 24px rgba(0,0,0,0.15)" }} labelStyle={{ color: light ? "#64748b" : "#94a3b8" }} itemStyle={{ color: light ? "#0f172a" : "#e2e8f0" }} labelFormatter={(t) => new Date(Number(t)).toLocaleTimeString()} />
                            <Line type="monotone" dataKey="v" stroke={["#34d399", "#60a5fa", "#fbbf24", "#a78bfa", "#fb7185", "#38bdf8"][idx % 6]} dot={false} strokeWidth={2} isAnimationActive={false} />
                          </LineChart>
                        </ResponsiveContainer>
                      </div>
                    )}
                </Card>
              );
            })}
          </div>
        ) : (
        <Card title="Metric capabilities">
          {detectedCaps.length ? (
            <div className="space-y-2">
              <p className="text-xs text-gray-500">
                {detectedCaps.length} capabilities mapped — investigations query these on every run.
              </p>
              <div className="flex flex-wrap gap-1.5">
                {detectedCaps.map((c) => (
                  <span key={c} className="text-[10px] font-mono bg-emerald-500/10 text-emerald-300 border border-emerald-500/30 rounded px-1.5 py-0.5">{c}</span>
                ))}
              </div>
            </div>
          ) : (
            <EmptyState message="No metric mappings yet — use Auto-detect on the Projects page so investigations can score findings" />
          )}
        </Card>
        )
      ) : (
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
                        <CartesianGrid stroke={light ? "rgba(100,116,139,0.18)" : "rgba(148,163,184,0.08)"} vertical={false} />
                        <XAxis dataKey="t" tickFormatter={(t) => new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} stroke={light ? "#94a3b8" : "#475569"} fontSize={11} tickLine={false} axisLine={false} />
                        <YAxis stroke={light ? "#94a3b8" : "#475569"} fontSize={11} tickLine={false} axisLine={false} width={40} />
                        <Tooltip contentStyle={{ background: light ? "#ffffff" : "#0d1526", border: `1px solid ${light ? "#e2e8f0" : "rgba(148,163,184,0.15)"}`, borderRadius: 8, fontSize: 12, boxShadow: "0 8px 24px rgba(0,0,0,0.15)" }} labelStyle={{ color: light ? "#64748b" : "#94a3b8" }} itemStyle={{ color: light ? "#0f172a" : "#e2e8f0" }} labelFormatter={(t) => new Date(Number(t)).toLocaleTimeString()} />
                        <Line type="monotone" dataKey={c.key} stroke={c.color} dot={false} strokeWidth={2} isAnimationActive={false}
                          fill={c.fill} />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                )}
            </Card>
          );
        })}
      </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        {/* recent investigations */}
        <Card title="Recent investigations" className="lg:col-span-2"
          action={<Link href="/incidents" className="text-xs text-gray-400 hover:text-white">View all</Link>}>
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

        {/* right column: app health + deployments (ShopPulse) / project integrations (others) */}
        <div className="space-y-4">
          {!showLegacyTarget && (
            <Card title="Project integrations">
              {projectStatus.data ? (
                <ul className="space-y-1.5">
                  {projectStatus.data.integrations.map((i) => (
                    <li key={i.type} className="flex items-center justify-between text-sm">
                      <span className="text-gray-300 capitalize">{i.type.replace(/_/g, " ")}</span>
                      <StatusBadge status={i.status === "connected" ? "ok" : i.status === "auth_failed" ? "degraded" : "unreachable"} />
                    </li>
                  ))}
                  {!projectStatus.data.integrations.length && (
                    <li className="text-xs text-gray-500">No integrations configured</li>
                  )}
                </ul>
              ) : <Loading />}
            </Card>
          )}
          {showLegacyTarget && (
          <>
          <Card title="Connected App health">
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
          </>
          )}
        </div>
      </div>
    </div>
  );
}

function StatCard({ label, value, sub, tone = "neutral" }: {
  label: string; value: string; sub?: string; tone?: "good" | "warn" | "bad" | "neutral";
}) {
  const tones = {
    good: "from-emerald-500/10 to-teal-500/5 border-emerald-500/20",
    warn: "from-amber-500/10 to-orange-500/5 border-amber-500/20",
    bad: "from-red-500/10 to-rose-500/5 border-red-500/20",
    neutral: "from-white/[0.03] to-transparent border-white/[0.06]",
  };
  const dot = { good: "bg-emerald-400", warn: "bg-amber-400", bad: "bg-red-400", neutral: "bg-gray-500" }[tone];
  return (
    <div className={`card-surface bg-gradient-to-br ${tones[tone]} p-5`}>
      <div className="flex items-center gap-2">
        <span className={`w-1.5 h-1.5 rounded-full ${dot}`} />
        <p className="text-xs font-medium text-gray-500 uppercase tracking-wider">{label}</p>
      </div>
      <p className="text-2xl font-bold mt-2.5">{value}</p>
      {sub && <p className="text-xs text-gray-500 mt-1">{sub}</p>}
    </div>
  );
}
