"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ArrowLeft, ChevronDown, ChevronRight, Loader2 } from "lucide-react";
import { api } from "@/lib/api";
import { incidentTypeLabel, type InvestigationDetail, type InvestigationEvidenceItem } from "@/lib/types";
import { Card, ConfidenceBar, EmptyState, ErrorState, Loading, SeverityBadge, Skeleton, StatusBadge } from "@/components/ui";

const TERMINAL = new Set(["completed", "failed"]);

export default function InvestigationDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const [id, setId] = useState<string>("");
  const [data, setData] = useState<InvestigationDetail | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const [openEvidence, setOpenEvidence] = useState<string | null>(null);
  const hasData = useRef(false);

  useEffect(() => { params.then((p) => setId(p.id)); }, [params]);

  const load = useCallback(() => {
    if (!id) return;
    setError(null);
    // Full-page loader only until the first successful fetch; later
    // refetches (poll completion, retry) update silently so the
    // skeleton -> content swap is smooth, not loader -> shimmer -> loader.
    if (!hasData.current) setLoading(true);
    api.getInvestigation(id)
      .then((d) => { hasData.current = true; setData(d); setLoading(false); })
      .catch((e) => { setError(e); setLoading(false); });
  }, [id]);

  useEffect(() => { load(); }, [load]);

  // Poll the lightweight status endpoint while the job is non-terminal;
  // fetch the full report once it reaches a terminal state. Handles
  // browser refresh mid-investigation and transient network errors.
  useEffect(() => {
    if (!id || !data || TERMINAL.has(data.status)) return;
    let stopped = false;
    const tick = async () => {
      try {
        const st = await api.getInvestigationStatus(id);
        if (!stopped && TERMINAL.has(st.status)) load();
      } catch { /* transient polling failure - keep trying */ }
    };
    const t = setInterval(tick, 2500);
    return () => { stopped = true; clearInterval(t); };
  }, [id, data?.status, load]); // eslint-disable-line react-hooks/exhaustive-deps

  if (loading) return <Loading label="Loading investigation…" />;
  if (error) return <ErrorState error={error} onRetry={load} />;
  if (!data) return <EmptyState message="Investigation not found" />;

  const pending = !TERMINAL.has(data.status);
  const report = data.report;
  const evById = new Map(data.evidence.map((e) => [e.id, e]));

  return (
    <div className="space-y-5 max-w-5xl">
      <Link href="/incidents" className="inline-flex items-center gap-1.5 text-xs text-gray-400 hover:text-white">
        <ArrowLeft className="w-3.5 h-3.5" /> Back to incidents
      </Link>

      {/* header */}
      <header className="space-y-2">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="font-mono text-lg">{data.id}</h1>
          <SeverityBadge severity={data.severity} />
          <StatusBadge status={data.status} />
        </div>
        <p className="text-sm text-gray-300">{data.incident_description}</p>
        <div className="flex flex-wrap gap-x-6 gap-y-1 text-xs text-gray-500">
          <span>type: {incidentTypeLabel(data.incident_type)}</span>
          <span>services: {data.affected_services.join(", ") || "—"}</span>
          <span>started: {new Date(data.started_at * 1000).toLocaleString()}</span>
          <span>duration: {data.duration_seconds?.toFixed(1) ?? "—"}s</span>
          <span>{data.tool_call_count} tool calls · {data.iterations} iterations</span>
          {data.llm_assisted_stages.length > 0 && (
            <span>LLM stages: {data.llm_assisted_stages.join(", ")}</span>
          )}
        </div>
      </header>

      {/* live status banner for queued/running jobs */}
      {!TERMINAL.has(data.status) && (
        <Card>
          <div className="flex items-center gap-3 text-sm">
            <Loader2 className="w-4 h-4 animate-spin text-indigo-400" />
            <div>
              <p className="text-gray-200 font-medium">
                {data.status === "queued"
                  ? "Queued — investigation engine will start shortly"
                  : "Investigating — collecting metrics, logs, health and deployment evidence"}
              </p>
              <p className="text-xs text-gray-500 mt-0.5">
                Status updates automatically · typically 5–15s once started
              </p>
            </div>
          </div>
        </Card>
      )}

      {/* report body — shimmer placeholders while the engine is still working */}
      {pending ? <ReportSkeleton /> : (<>
      {/* root cause + confidence */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <Card title="Probable root cause" className="lg:col-span-2">
          <p className="text-sm text-gray-200 leading-relaxed">
            {report?.probable_root_cause || "No report available"}
          </p>
          {report?.summary && <p className="text-xs text-gray-500 mt-3">{report.summary}</p>}
        </Card>
        <Card title="Confidence">
          <div className="flex items-center gap-3">
            <ConfidenceBar value={report?.confidence ?? 0} />
          </div>
          <p className="text-xs text-gray-500 mt-3">
            Deterministic rubric — LLM estimates never override this score.
          </p>
        </Card>
      </div>

      {/* symptoms / missing / errors */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <Card title="Observed symptoms">
          {report?.observed_symptoms?.length
            ? <ul className="text-sm text-gray-300 space-y-1.5 list-disc pl-4">{report.observed_symptoms.map((s, i) => <li key={i}>{s}</li>)}</ul>
            : <p className="text-xs text-gray-500">None recorded</p>}
        </Card>
        <Card title="Missing evidence">
          {report?.missing_evidence?.length
            ? <ul className="text-sm text-gray-300 space-y-1.5 list-disc pl-4">{report.missing_evidence.map((s, i) => <li key={i}>{s}</li>)}</ul>
            : <p className="text-xs text-gray-500">None</p>}
        </Card>
        <Card title="Investigation errors">
          {data.investigation_errors.length
            ? <ul className="text-sm text-red-300/80 space-y-1.5 list-disc pl-4">{data.investigation_errors.map((s, i) => <li key={i} className="font-mono text-xs">{s}</li>)}</ul>
            : <p className="text-xs text-gray-500">None</p>}
        </Card>
      </div>

      {/* evidence citations */}
      <Card title="Evidence citations">
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <h3 className="text-xs font-medium text-emerald-400 mb-2">Supporting ({report?.supporting_evidence.length ?? 0})</h3>
            <EvidenceIdList ids={report?.supporting_evidence ?? []} evById={evById} open={openEvidence} setOpen={setOpenEvidence} tone="support" />
          </div>
          <div>
            <h3 className="text-xs font-medium text-red-400 mb-2">Contradictory ({report?.contradictory_evidence.length ?? 0})</h3>
            <EvidenceIdList ids={report?.contradictory_evidence ?? []} evById={evById} open={openEvidence} setOpen={setOpenEvidence} tone="contra" />
          </div>
        </div>
      </Card>

      {/* timeline */}
      <Card title="Evidence timeline">
        {report?.timeline?.length ? (
          <ol className="relative border-l border-edge ml-2 space-y-4">
            {report.timeline.map((p, i) => (
              <li key={i} className="ml-4">
                <span className="absolute -left-1.5 mt-1.5 w-3 h-3 rounded-full bg-gray-600 border-2 border-gray-900" />
                <p className="text-xs text-gray-500">{new Date(p.timestamp * 1000).toLocaleString()}</p>
                <p className="text-sm text-gray-300">{p.description}</p>
                <p className="text-[10px] text-gray-600 font-mono">{p.source}{p.evidence_id ? ` · ${p.evidence_id}` : ""}</p>
              </li>
            ))}
          </ol>
        ) : <EmptyState message="No timeline points" />}
      </Card>

      {/* recommendations */}
      <Card title="Recommendations (advisory — human review required)">
        {report?.recommendations?.length ? (
          <ol className="space-y-2">
            {report.recommendations.map((r, i) => (
              <li key={i} className="flex gap-3 text-sm">
                <span className="text-gray-600 font-mono text-xs pt-0.5">{String(i + 1).padStart(2, "0")}</span>
                <span className="text-gray-300">{r}</span>
              </li>
            ))}
          </ol>
        ) : <EmptyState message="No recommendations" />}
      </Card>

      {/* full evidence store */}
      <Card title={`Collected evidence (${data.evidence.length})`}>
        <div className="space-y-2">
          {data.evidence.map((e) => (
            <EvidenceRow key={e.id} e={e} open={openEvidence === e.id}
              onToggle={() => setOpenEvidence(openEvidence === e.id ? null : e.id)} />
          ))}
          {!data.evidence.length && <EmptyState message="No evidence collected" />}
        </div>
      </Card>
      </>)}
    </div>
  );
}

function ReportSkeleton() {
  return (
    <div className="space-y-5">
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <Card title="Probable root cause" className="lg:col-span-2">
          <div className="space-y-2.5">
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-11/12" />
            <Skeleton className="h-4 w-4/5" />
            <Skeleton className="h-3 w-2/3 mt-4" />
          </div>
        </Card>
        <Card title="Confidence">
          <Skeleton className="h-2.5 w-full" />
          <Skeleton className="h-3 w-20 mt-3" />
        </Card>
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        {[0, 1, 2].map((i) => (
          <Card key={i} title={["Observed symptoms", "Missing evidence", "Investigation errors"][i]}>
            <div className="space-y-2">
              <Skeleton className="h-3.5 w-full" />
              <Skeleton className="h-3.5 w-5/6" />
              <Skeleton className="h-3.5 w-3/4" />
            </div>
          </Card>
        ))}
      </div>
      <Card title="Evidence citations">
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-24 w-full" />
        </div>
      </Card>
      <Card title="Evidence timeline">
        <div className="space-y-3">
          {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-8 w-full" />)}
        </div>
      </Card>
      <Card title="Recommendations (advisory — human review required)">
        <div className="space-y-2.5">
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-4/5" />
          <Skeleton className="h-4 w-3/5" />
        </div>
      </Card>
      <Card title="Collected evidence">
        <div className="space-y-2">
          {[0, 1, 2].map((i) => <Skeleton key={i} className="h-10 w-full" />)}
        </div>
      </Card>
    </div>
  );
}

function EvidenceIdList({ ids, evById, open, setOpen, tone }: {
  ids: string[];
  evById: Map<string, InvestigationEvidenceItem>;
  open: string | null;
  setOpen: (id: string | null) => void;
  tone: "support" | "contra";
}) {
  if (!ids.length) return <p className="text-xs text-gray-600">None</p>;
  return (
    <ul className="space-y-1">
      {ids.map((id) => {
        const e = evById.get(id);
        const isOpen = open === id;
        return (
          <li key={id}>
            <button onClick={() => setOpen(isOpen ? null : id)}
              className="flex items-center gap-1.5 text-xs font-mono text-left w-full hover:text-white">
              {isOpen ? <ChevronDown className="w-3 h-3" /> : <ChevronRight className="w-3 h-3" />}
              <span className={tone === "support" ? "text-emerald-400/80" : "text-red-400/80"}>{id}</span>
              {e && <span className="text-gray-600 font-sans">{e.source} · {e.summary.slice(0, 60)}</span>}
            </button>
            {isOpen && e && <EvidencePayload e={e} />}
          </li>
        );
      })}
    </ul>
  );
}

function EvidenceRow({ e, open, onToggle }: { e: InvestigationEvidenceItem; open: boolean; onToggle: () => void }) {
  return (
    <div className="border border-edge/60 rounded">
      <button onClick={onToggle} className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-gray-800/40">
        {open ? <ChevronDown className="w-3.5 h-3.5 text-gray-500" /> : <ChevronRight className="w-3.5 h-3.5 text-gray-500" />}
        <span className="font-mono text-xs text-sky-400">{e.id}</span>
        <span className="text-xs text-gray-400">{e.source}</span>
        <span className="text-xs text-gray-600 font-mono truncate">{e.tool}</span>
        <span className="ml-auto text-xs text-gray-500 truncate max-w-[40%]">{e.summary}</span>
        {e.truncated && <span className="text-[10px] text-amber-500">trunc</span>}
      </button>
      {open && <EvidencePayload e={e} />}
    </div>
  );
}

function EvidencePayload({ e }: { e: InvestigationEvidenceItem }) {
  return (
    <div className="px-3 pb-3 space-y-2">
      <div className="text-xs text-gray-500">query: <span className="font-mono text-gray-400">{e.query || "—"}</span></div>
      {e.error && <div className="text-xs text-red-400">error: {e.error}</div>}
      <pre className="text-[11px] text-gray-400 bg-gray-950 border border-edge rounded p-2 overflow-x-auto max-h-64">
        {JSON.stringify(e.data, null, 1).slice(0, 4000)}
      </pre>
    </div>
  );
}
