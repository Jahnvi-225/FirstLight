"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { ConnectorHealth } from "@/lib/types";
import { Card, ErrorState, Loading, StatusBadge } from "@/components/ui";

const TARGETS = [
  { name: "prometheus", label: "Prometheus", desc: "Metrics store & query engine" },
  { name: "loki", label: "Loki", desc: "Log aggregation & search" },
  { name: "shoppulse", label: "Connected App", desc: "Monitored application API" },
  { name: "github", label: "GitHub", desc: "Repository & commit metadata" },
] as const;

export default function InfrastructurePage() {
  const [health, setHealth] = useState<Record<string, ConnectorHealth | null> | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const [details, setDetails] = useState<Record<string, unknown> | null>(null);
  const [build, setBuild] = useState<Record<string, unknown> | null>(null);
  const [faults, setFaults] = useState<Record<string, unknown> | null>(null);

  const load = useCallback(async () => {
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
    api.shoppulseFaults().then(setFaults).catch(() => setFaults(null));
  }, []);

  useEffect(() => { load(); }, [load]);

  const activeFaults = (faults as { active_faults?: unknown[] } | null)?.active_faults ?? [];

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
                  {h?.detail != null && <p className="text-xs text-gray-600">{String(h.detail)}</p>}
                </div>
              )}
            </Card>
          );
        })}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <Card title="Connected App health details" className="lg:col-span-2">
          {details ? (
            <pre className="text-[11px] text-gray-400 bg-gray-950 border border-edge rounded p-3 overflow-x-auto max-h-80">
              {JSON.stringify(details, null, 1).slice(0, 6000)}
            </pre>
          ) : <p className="text-sm text-gray-500">Unavailable</p>}
        </Card>
        <div className="space-y-4">
          <Card title="Build info">
            {build ? (
              <dl className="space-y-1.5 text-sm">
                {Object.entries(build).flatMap(([k, v]) =>
                  typeof v === "object" && v !== null
                    ? Object.entries(v as Record<string, unknown>).map(([sk, sv]) => (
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
          <Card title={`Active faults (${Array.isArray(activeFaults) ? activeFaults.length : 0})`}>
            {Array.isArray(activeFaults) && activeFaults.length ? (
              <ul className="space-y-1 text-sm">
                {(activeFaults as { name?: string }[]).map((f, i) => (
                  <li key={i} className="font-mono text-xs text-amber-400">{f.name}</li>
                ))}
              </ul>
            ) : <p className="text-xs text-gray-500">No active faults</p>}
            <p className="text-[10px] text-gray-600 mt-3">
              Fault activation is a Connected App demo mechanism — FirstLight never writes.
            </p>
          </Card>
        </div>
      </div>
    </div>
  );
}
