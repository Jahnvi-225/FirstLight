"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { ConnectorHealth } from "@/lib/types";
import { Card, EmptyState, ErrorState, Loading, StatusBadge } from "@/components/ui";

export default function IntegrationsPage() {
  const [conn, setConn] = useState<Record<string, ConnectorHealth | null> | null>(null);
  const [repo, setRepo] = useState<Record<string, unknown> | null>(null);
  const [commits, setCommits] = useState<{ commits?: { sha?: string; commit?: { message?: string }; author?: { login?: string }; commit_date?: string }[] } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [invHealth, setInvHealth] = useState<{ engine: string; status: string; mcp_reachable: boolean; mcp_tools_available: number; detail: string | null } | null>(null);

  const load = useCallback(async () => {
    setLoading(true); setError(null);
    try {
      const names = ["prometheus", "loki", "shoppulse", "github"] as const;
      const out: Record<string, ConnectorHealth | null> = {};
      await Promise.all(names.map(async (n) => {
        try { out[n] = await api.connectorHealth(n); } catch { out[n] = { status: "unreachable" }; }
      }));
      setConn(out);
      api.githubCommits(5).then(setCommits).catch(() => setCommits(null));
      api.investigationHealth().then(setInvHealth).catch(() => setInvHealth(null));
      const r = await api.githubRepository().catch(() => null);
      setRepo(r);
    } catch (e) { setError(e); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => { load(); }, [load]);

  return (
    <div className="space-y-5">
      <header>
        <h1 className="text-2xl font-bold accent-text">Integrations</h1>
        <p className="text-sm text-gray-500">FirstLight read-only connectors and MCP surface</p>
      </header>

      {loading ? <Loading /> : error ? <ErrorState error={error} onRetry={load} /> : (
        <>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {Object.entries(conn ?? {}).map(([name, h]) => {
              const ok = h ? Boolean(h.reachable ?? h.healthy ?? h.status === "ok") : false;
              return (
                <Card key={name} title={name}>
                  <div className="flex items-center justify-between">
                    <StatusBadge status={ok ? "ok" : "unreachable"} />
                    <span className="text-xs text-gray-500 font-mono">/api/v1/connectors/{name}/health</span>
                  </div>
                  <pre className="mt-3 text-[11px] text-gray-500 bg-gray-950 border border-edge rounded p-2 overflow-x-auto">
                    {JSON.stringify(h, null, 1).slice(0, 800)}
                  </pre>
                </Card>
              );
            })}
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <Card title="Investigation engine / MCP">
              {invHealth ? (
                <dl className="space-y-1.5 text-sm">
                  <Row k="engine" v={invHealth.engine} />
                  <Row k="status" v={invHealth.status} />
                  <Row k="mcp reachable" v={String(invHealth.mcp_reachable)} />
                  <Row k="mcp tools" v={String(invHealth.mcp_tools_available)} />
                  {invHealth.detail && <Row k="detail" v={invHealth.detail} />}
                </dl>
              ) : <p className="text-sm text-gray-500">Unavailable</p>}
              <p className="text-[10px] text-gray-600 mt-3">
                MCP endpoint: {process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"}/mcp/ — read-only, local dev only.
              </p>
            </Card>
            <Card title="GitHub repository">
              {repo ? (
                <dl className="space-y-1.5 text-sm">
                  {Object.entries(repo).slice(0, 8).map(([k, v]) => (
                    <Row key={k} k={k.replace(/_/g, " ")} v={typeof v === "object" ? JSON.stringify(v) : String(v)} />
                  ))}
                </dl>
              ) : <EmptyState message="Repository data unavailable" />}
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
            ) : <EmptyState message="No commit data" />}
          </Card>
        </>
      )}
    </div>
  );
}

function Row({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex justify-between gap-3">
      <dt className="text-xs text-gray-500 capitalize">{k}</dt>
      <dd className="text-xs text-gray-300 truncate max-w-[60%]">{v}</dd>
    </div>
  );
}
