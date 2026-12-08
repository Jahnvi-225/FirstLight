"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { Plus } from "lucide-react";
import { api } from "@/lib/api";
import type { InvestigationListItem, InvestigationListResponse } from "@/lib/types";
import { Card, ConfidenceBar, EmptyState, ErrorState, Loading, SeverityBadge, StatusBadge } from "@/components/ui";

export default function InvestigationsPage() {
  const [data, setData] = useState<InvestigationListResponse | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const [offset, setOffset] = useState(0);
  const limit = 15;

  const load = useCallback(() => {
    setLoading(true); setError(null);
    api.listInvestigations({ limit, offset })
      .then(setData).catch(setError).finally(() => setLoading(false));
  }, [offset]);

  useEffect(() => { load(); }, [load]);

  return (
    <div className="space-y-5">
      <header className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold accent-text">Investigations</h1>
          <p className="text-sm text-gray-500">Persisted investigation history</p>
        </div>
        <Link href="/investigations/new"
          className="inline-flex items-center gap-1.5 text-sm bg-gradient-to-r from-emerald-500 to-cyan-500 hover:from-emerald-400 hover:to-cyan-400 shadow-lg shadow-emerald-500/20 text-white rounded px-3 py-2">
          <Plus className="w-4 h-4" /> New
        </Link>
      </header>

      <Card>
        {loading ? <Loading /> : error ? <ErrorState error={error} onRetry={load} />
          : !data?.items.length ? <EmptyState message="No investigations yet — run your first one" /> : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs text-gray-500 border-b border-edge">
                    <th className="pb-2 pr-3">ID</th>
                    <th className="pb-2 pr-3">Type</th>
                    <th className="pb-2 pr-3">Mode</th>
                    <th className="pb-2 pr-3">Status</th>
                    <th className="pb-2 pr-3">Duration</th>
                    <th className="pb-2 text-right">Confidence</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((i: InvestigationListItem) => (
                    <tr key={i.id} className="border-b border-edge/50 last:border-0 hover:bg-gray-800/40">
                      <td className="py-2.5 pr-3">
                        <Link href={`/investigations/${i.id}`} className="font-mono text-xs text-sky-400 hover:underline">{i.id}</Link>
                        <div className="text-xs text-gray-500 truncate max-w-[300px]">{i.incident_description}</div>
                      </td>
                      <td className="py-2.5 pr-3"><SeverityBadge severity={i.severity} /><span className="ml-2 text-xs text-gray-500">{i.incident_type}</span></td>
                      <td className="py-2.5 pr-3 text-xs text-gray-400">{i.mode}</td>
                      <td className="py-2.5 pr-3"><StatusBadge status={i.status} /></td>
                      <td className="py-2.5 pr-3 text-xs text-gray-500">{i.duration_seconds != null ? `${i.duration_seconds.toFixed(1)}s` : "—"}</td>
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
