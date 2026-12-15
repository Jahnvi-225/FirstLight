"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { getSelectedProjectId, PROJECT_CHANGE_EVENT } from "@/lib/project";
import { incidentTypeLabel } from "@/lib/types";
import type { InvestigationListItem, InvestigationListResponse } from "@/lib/types";
import { Card, ConfidenceBar, EmptyState, ErrorState, Loading, SeverityBadge, StatusBadge } from "@/components/ui";

const TYPES = ["", "auto", "api_failure", "api_5xx", "latency", "db_issue", "payment_failure",
  "deployment_regression", "container_failure", "job_failure", "unknown"];
const STATUSES = ["", "queued", "investigating", "completed", "failed"];

export default function IncidentsPage() {
  const [data, setData] = useState<InvestigationListResponse | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const [type, setType] = useState("");
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const limit = 15;

  const [projectId, setProjectId] = useState<string | null>(null);

  useEffect(() => {
    const sync = () => setProjectId(getSelectedProjectId());
    sync();
    window.addEventListener(PROJECT_CHANGE_EVENT, sync);
    return () => window.removeEventListener(PROJECT_CHANGE_EVENT, sync);
  }, []);

  const load = useCallback(() => {
    if (!projectId) { setData({ items: [], total: 0, limit, offset }); setLoading(false); return; }
    setLoading(true); setError(null);
    api.listInvestigations({
      limit, offset,
      incident_type: type || undefined,
      status: status || undefined,
      project_id: projectId,
    }).then(setData).catch(setError).finally(() => setLoading(false));
  }, [type, status, offset, projectId]);

  useEffect(() => { load(); }, [load]);

  return (
    <div className="space-y-5">
      <header className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold accent-text">Incidents</h1>
          <p className="text-sm text-gray-500">Reported incidents and their investigation status</p>
        </div>
        <Link href="/investigations/new"
          className="text-sm bg-gradient-to-r from-emerald-500 to-cyan-500 hover:from-emerald-400 hover:to-cyan-400 shadow-lg shadow-emerald-500/20 text-white rounded px-3 py-2">
          New investigation
        </Link>
      </header>

      <Card>
        <div className="flex flex-wrap gap-3 mb-4">
          <select value={type} onChange={(e) => { setType(e.target.value); setOffset(0); }}
            className="bg-gray-900 border border-edge rounded px-2 py-1.5 text-sm">
            {TYPES.map((t) => <option key={t} value={t}>{t ? incidentTypeLabel(t) : "All types"}</option>)}
          </select>
          <select value={status} onChange={(e) => { setStatus(e.target.value); setOffset(0); }}
            className="bg-gray-900 border border-edge rounded px-2 py-1.5 text-sm">
            {STATUSES.map((s) => <option key={s} value={s}>{s ? s.charAt(0).toUpperCase() + s.slice(1) : "All statuses"}</option>)}
          </select>
        </div>

        {loading ? <Loading /> : error ? <ErrorState error={error} onRetry={load} />
          : !projectId ? <EmptyState message="No project selected — pick a project on the Projects page to see its incidents" />
          : !data?.items.length ? <EmptyState message="No incidents recorded for this project" /> : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs text-gray-500 border-b border-edge">
                    <th className="pb-2 pr-3">ID</th>
                    <th className="pb-2 pr-3">Type</th>
                    <th className="pb-2 pr-3">Severity</th>
                    <th className="pb-2 pr-3">Services</th>
                    <th className="pb-2 pr-3">Status</th>
                    <th className="pb-2 pr-3">Detected</th>
                    <th className="pb-2 text-right">Confidence</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((i: InvestigationListItem) => (
                    <tr key={i.id} className="border-b border-edge/50 last:border-0 hover:bg-gray-800/40">
                      <td className="py-2.5 pr-3">
                        <Link href={`/investigations/${i.id}`} className="font-mono text-xs text-sky-400 hover:underline">{i.id}</Link>
                      </td>
                      <td className="py-2.5 pr-3 text-xs">{incidentTypeLabel(i.incident_type)}</td>
                      <td className="py-2.5 pr-3"><SeverityBadge severity={i.severity} /></td>
                      <td className="py-2.5 pr-3 text-xs text-gray-400">{i.affected_services.join(", ") || "—"}</td>
                      <td className="py-2.5 pr-3"><StatusBadge status={i.status} /></td>
                      <td className="py-2.5 pr-3 text-xs text-gray-500">{new Date(i.created_at * 1000).toLocaleString()}</td>
                      <td className="py-2.5 text-right">{i.confidence != null ? <ConfidenceBar value={i.confidence} /> : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

        {data && data.total > limit && (
          <div className="flex items-center justify-between mt-4 text-xs text-gray-500">
            <span>{offset + 1}–{Math.min(offset + limit, data.total)} of {data.total}</span>
            <div className="flex gap-2">
              <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - limit))}
                className="border border-edge rounded px-3 py-1 disabled:opacity-40 hover:bg-gray-800">Prev</button>
              <button disabled={offset + limit >= data.total} onClick={() => setOffset(offset + limit)}
                className="border border-edge rounded px-3 py-1 disabled:opacity-40 hover:bg-gray-800">Next</button>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
