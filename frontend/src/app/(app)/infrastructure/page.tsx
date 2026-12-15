"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { getUser } from "@/lib/auth";
import { getSelectedProjectId, PROJECT_CHANGE_EVENT } from "@/lib/project";
import type { ConnectorHealth, ProjectStatus } from "@/lib/types";
import { Card, EmptyState, ErrorState, Loading, StatusBadge } from "@/components/ui";

const INTEGRATION_LABELS: Record<string, string> = {
  prometheus: "Prometheus",
  loki: "Loki",
  app_health: "App Health",
  github: "GitHub",
};

const TARGETS = [
  { name: "prometheus", label: "Prometheus", desc: "Metrics store & query engine" },
  { name: "loki", label: "Loki", desc: "Log aggregation & search" },
  { name: "shoppulse", label: "Connected App", desc: "Monitored application API" },
  { name: "github", label: "GitHub", desc: "Repository & commit metadata" },
] as const;

export default function InfrastructurePage() {
  // Legacy env-global connector view is the admin ShopPulse demo target.
  const isAdmin = Boolean(getUser()?.is_admin);
  const [projectId, setProjectId] = useState<string | null>(null);
  const [projectStatus, setProjectStatus] = useState<ProjectStatus | null>(null);

  useEffect(() => {
    const sync = () => {
      const pid = getSelectedProjectId();
      setProjectId(pid);
      setProjectStatus(null);
      if (pid) api.getProjectStatus(pid).then(setProjectStatus).catch(() => {});
    };
    sync();
    window.addEventListener(PROJECT_CHANGE_EVENT, sync);
    return () => window.removeEventListener(PROJECT_CHANGE_EVENT, sync);
  }, []);

  const [health, setHealth] = useState<Record<string, ConnectorHealth | null> | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const [details, setDetails] = useState<Record<string, unknown> | null>(null);
  const [build, setBuild] = useState<Record<string, unknown> | null>(null);
  const [invHealth, setInvHealth] = useState<{ engine: string; status: string; mcp_reachable: boolean; mcp_tools_available: number; detail: string | null } | null>(null);
  const [repo, setRepo] = useState<Record<string, unknown> | null>(null);
  const [commits, setCommits] = useState<{ commits?: { sha?: string; commit?: { message?: string }; author?: { login?: string }; commit_date?: string }[] } | null>(null);

  const load = useCallback(async () => {
    if (!isAdmin) { setLoading(false); return; }
    setLoading(true); setError(null);
    const out: Record<string, ConnectorHealth | null> = {};
    await Promise.all(TARGETS.map(async (t) => {
      try { out[t.name] = await api.connectorHealth(t.name); }
      catch { out[t.name] = { status: "unreachable" }; }
    }));
    setHealth(out);
    setLoading(false);
    // supplementary Connected App data (best-effort)
    api.shoppulseHealthDetails().then(setDetails).catch(() => setDetails(null));
    api.shoppulseBuild().then(setBuild).catch(() => setBuild(null));
    api.investigationHealth().then(setInvHealth).catch(() => setInvHealth(null));
    api.githubCommits(5).then(setCommits).catch(() => setCommits(null));
    api.githubRepository().then(setRepo).catch(() => setRepo(null));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAdmin]);

  useEffect(() => { load(); }, [load]);

  if (!isAdmin) {
    return (
      <div className="space-y-5">
        <header>
          <h1 className="text-2xl font-bold accent-text">Infrastructure</h1>
          <p className="text-sm text-gray-500">Integration status for the selected project</p>
        </header>
        {!projectId ? (
          <Card>
            <EmptyState message="No project selected — pick a project on the Projects page to see its infrastructure" />
            <p className="text-center -mt-6 pb-4">
              <Link href="/projects" className="text-xs text-emerald-400 hover:text-emerald-300">Go to Projects →</Link>
            </p>
          </Card>
        ) : !projectStatus ? <Loading /> : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {projectStatus.integrations.map((i) => (
              <Card key={i.type} title={INTEGRATION_LABELS[i.type] ?? i.type.replace(/_/g, " ")}>
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <StatusBadge status={i.status === "connected" ? "ok" : i.status === "auth_failed" ? "degraded" : "unreachable"} />
                  </div>
                  <p className="text-xs text-gray-500 capitalize">{i.status.replace(/_/g, " ")}</p>
                  {i.detail && <p className="text-xs text-gray-600">{i.detail}</p>}
                </div>
              </Card>
            ))}
            {!projectStatus.integrations.length && (
              <Card><EmptyState message="No integrations configured for this project" /></Card>
            )}
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <header>
        <h1 className="text-2xl font-bold accent-text">Infrastructure</h1>
        <p className="text-sm text-gray-500">Connector health and Connected App application state</p>
      </header>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {TARGETS.map((t) => {
          const h = health?.[t.name];
          const ok = h ? Boolean(h.reachable ?? h.healthy ?? h.status === "ok") : null;
          return (
            <Card key={t.name} title={t.label}>
              {loading ? <Loading /> : (
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <StatusBadge status={ok === null ? "unreachable" : ok ? "ok" : "degraded"} />
                    {typeof h?.latency_ms === "number" && (
                      <span className="text-xs text-gray-500">{h.latency_ms}ms</span>
                    )}
                  </div>
                  <p className="text-xs text-gray-500">{t.desc}</p>
                  {h?.detail != null && String(h.detail) !== "ok" && String(h.detail) !== h?.status && (
                    <p className="text-xs text-gray-600">{String(h.detail)}</p>
                  )}
                </div>
              )}
            </Card>
          );
        })}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <Card title="Connected App health details" className="lg:col-span-2">
          {details ? <HealthDetails data={details} /> : <p className="text-sm text-gray-500">Unavailable</p>}
        </Card>
        <div className="space-y-4">
          <Card title="Build info">
            {build ? (
              <dl className="space-y-1.5 text-sm">
                {Object.entries(build)
                  .filter(([k]) => !/sha|git/i.test(k))
                  .flatMap(([k, v]) =>
                  typeof v === "object" && v !== null
                    ? Object.entries(v as Record<string, unknown>)
                        .filter(([sk]) => !/sha|git/i.test(sk))
                        .map(([sk, sv]) => (
                        <div key={`${k}.${sk}`} className="flex justify-between gap-2">
                          <dt className="text-xs text-gray-500">{sk.replace(/_/g, " ")}</dt>
                          <dd className="text-xs text-gray-300 truncate max-w-[140px]">{String(sv)}</dd>
                        </div>))
                    : [(
                        <div key={k} className="flex justify-between gap-2">
                          <dt className="text-xs text-gray-500">{k.replace(/_/g, " ")}</dt>
                          <dd className="text-xs text-gray-300 truncate max-w-[140px]">{String(v)}</dd>
                        </div>)]
                )}
              </dl>
            ) : <p className="text-sm text-gray-500">Unavailable</p>}
          </Card>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <Card title="Investigation engine / MCP">
          {invHealth ? (
            <dl className="space-y-1.5 text-sm">
              <EngineRow k="engine" v={invHealth.engine} />
              <EngineRow k="status" v={invHealth.status} />
              <EngineRow k="mcp reachable" v={String(invHealth.mcp_reachable)} />
              <EngineRow k="mcp tools" v={String(invHealth.mcp_tools_available)} />
              {invHealth.detail && <EngineRow k="detail" v={invHealth.detail} />}
            </dl>
          ) : <p className="text-sm text-gray-500">Unavailable</p>}
          <p className="text-[10px] text-gray-600 mt-3">
            Read-only MCP tool surface — the agent can observe but never write.
          </p>
        </Card>
        <Card title="GitHub repository">
          {repo ? (
            <dl className="space-y-1.5 text-sm">
              {Object.entries(repo).slice(0, 8).map(([k, v]) => (
                <EngineRow key={k} k={k.replace(/_/g, " ")} v={typeof v === "object" ? JSON.stringify(v) : String(v)} />
              ))}
            </dl>
          ) : <p className="text-sm text-gray-500">Repository data unavailable</p>}
        </Card>
      </div>

      <Card title="Recent commits">
        {commits?.commits?.length ? (
          <table className="w-full text-sm">
            <tbody>
              {commits.commits.map((c) => (
                <tr key={c.sha} className="border-b border-edge/50 last:border-0">
                  <td className="py-2 font-mono text-xs text-gray-500">{c.sha?.slice(0, 7)}</td>
                  <td className="py-2 text-gray-300 truncate max-w-md">{c.commit?.message?.split("\n")[0]}</td>
                  <td className="py-2 text-xs text-gray-500">{c.author?.login ?? "—"}</td>
                  <td className="py-2 text-xs text-gray-600">{c.commit_date ? new Date(c.commit_date).toLocaleDateString() : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <p className="text-sm text-gray-500">No commit data</p>}
      </Card>
    </div>
  );
}

function EngineRow({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex justify-between gap-3">
      <dt className="text-xs text-gray-500 capitalize">{k}</dt>
      <dd className="text-xs text-gray-300 truncate max-w-[60%]">{v}</dd>
    </div>
  );
}

function HealthDetails({ data }: { data: Record<string, unknown> }) {
  return (
    <div className="space-y-3">
      {Object.entries(data).map(([k, v]) => (
        <div key={k}>
          <p className="text-xs font-medium text-gray-400 mb-1.5">{k.replace(/_/g, " ")}</p>
          <HealthValue value={v} depth={0} />
        </div>
      ))}
    </div>
  );
}

function HealthValue({ value, depth }: { value: unknown; depth: number }) {
  if (value === null || value === undefined) {
    return <span className="text-xs text-gray-600">—</span>;
  }
  if (typeof value === "boolean") {
    return (
      <span className={`inline-flex items-center gap-1.5 text-xs font-medium ${value ? "text-emerald-400" : "text-red-400"}`}>
        <span className={`w-1.5 h-1.5 rounded-full ${value ? "bg-emerald-400" : "bg-red-400"}`} />
        {value ? "ok" : "fail"}
      </span>
    );
  }
  if (typeof value === "number") {
    return <span className="text-xs text-gray-300 tabular-nums">{value}</span>;
  }
  if (typeof value === "string") {
    return <span className="text-xs text-gray-300 break-all">{value}</span>;
  }
  if (Array.isArray(value)) {
    if (!value.length) return <span className="text-xs text-gray-600">none</span>;
    return (
      <ul className="space-y-1">
        {value.slice(0, 10).map((item, i) => (
          <li key={i} className="text-xs text-gray-400 flex gap-2">
            <span className="text-gray-600">•</span>
            <HealthValue value={item} depth={depth + 1} />
          </li>
        ))}
        {value.length > 10 && <li className="text-[10px] text-gray-600">+{value.length - 10} more</li>}
      </ul>
    );
  }
  if (typeof value === "object") {
    return (
      <dl className={`space-y-1.5 ${depth > 0 ? "ml-3 pl-3 border-l border-edge/60" : ""}`}>
        {Object.entries(value as Record<string, unknown>).map(([k, v]) => (
          <div key={k} className="flex justify-between gap-3">
            <dt className="text-xs text-gray-500 shrink-0">{k.replace(/_/g, " ")}</dt>
            <dd className="text-xs text-right min-w-0">
              <HealthValue value={v} depth={depth + 1} />
            </dd>
          </div>
        ))}
      </dl>
    );
  }
  return <span className="text-xs text-gray-500">{String(value)}</span>;
}
