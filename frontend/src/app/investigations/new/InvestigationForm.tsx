"use client";

import { useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import { AlertTriangle, CheckCircle2, Loader2 } from "lucide-react";
import { api, ApiRequestError } from "@/lib/api";
import type { IncidentType, InvestigationResponse, Severity } from "@/lib/types";
import { Card, SeverityBadge, StatusBadge } from "@/components/ui";

const TYPES: IncidentType[] = [
  "unknown", "api_failure", "api_5xx", "latency", "db_issue",
  "payment_failure", "deployment_regression", "container_failure", "job_failure",
];
const SEVERITIES: Severity[] = ["low", "medium", "high", "critical"];
const WINDOWS = [15, 30, 60, 120, 360, 1440];

export default function InvestigationForm() {
  const router = useRouter();
  const params = useSearchParams();
  const [type, setType] = useState<IncidentType>(
    (params.get("type") as IncidentType) ?? "unknown");
  const [description, setDescription] = useState("");
  const [severity, setSeverity] = useState<Severity>("medium");
  const [services, setServices] = useState("");
  const [windowMin, setWindowMin] = useState(60);
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState<InvestigationResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true); setError(null); setResult(null);
    try {
      const res = await api.createInvestigation({
        incident_type: type,
        incident_description: description,
        severity,
        affected_services: services.split(",").map((s) => s.trim()).filter(Boolean),
        investigation_window_minutes: windowMin,
      });
      setResult(res);
    } catch (err) {
      setError(err instanceof ApiRequestError
        ? `${err.code}: ${err.message}`
        : err instanceof Error ? err.message : "Request failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="space-y-5">
      <Card title="Incident details">
        <form onSubmit={submit} className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field label="Incident type">
              <select value={type} onChange={(e) => setType(e.target.value as IncidentType)}
                className="w-full bg-gray-900 border border-edge rounded px-3 py-2 text-sm">
                {TYPES.map((t) => <option key={t} value={t}>{t.replace(/_/g, " ")}</option>)}
              </select>
            </Field>
            <Field label="Severity">
              <select value={severity} onChange={(e) => setSeverity(e.target.value as Severity)}
                className="w-full bg-gray-900 border border-edge rounded px-3 py-2 text-sm">
                {SEVERITIES.map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
            </Field>
          </div>
          <Field label="Description">
            <textarea value={description} onChange={(e) => setDescription(e.target.value)}
              required minLength={3} rows={3} placeholder="What is happening? e.g. Orders API returning HTTP 500 errors"
              className="w-full bg-gray-900 border border-edge rounded px-3 py-2 text-sm" />
          </Field>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field label="Affected services (comma-separated)">
              <input value={services} onChange={(e) => setServices(e.target.value)}
                placeholder="api, db, payment"
                className="w-full bg-gray-900 border border-edge rounded px-3 py-2 text-sm" />
            </Field>
            <Field label="Investigation window">
              <select value={windowMin} onChange={(e) => setWindowMin(Number(e.target.value))}
                className="w-full bg-gray-900 border border-edge rounded px-3 py-2 text-sm">
                {WINDOWS.map((w) => (
                  <option key={w} value={w}>
                    {w < 60 ? `${w} min` : w < 1440 ? `${w / 60} h` : "24 h"}
                  </option>
                ))}
              </select>
            </Field>
          </div>
          <button type="submit" disabled={submitting || description.trim().length < 3}
            className="inline-flex items-center gap-2 bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-sm rounded px-4 py-2">
            {submitting && <Loader2 className="w-4 h-4 animate-spin" />}
            {submitting ? "Investigating…" : "Run investigation"}
          </button>
        </form>
      </Card>

      {submitting && (
        <Card>
          <div className="flex items-center gap-3 text-sm text-gray-300 py-2">
            <Loader2 className="w-4 h-4 animate-spin text-emerald-400" />
            Investigation running — collecting metrics, logs, health and deployment
            evidence via MCP. This usually takes 5–15 seconds.
          </div>
        </Card>
      )}

      {error && (
        <Card>
          <div className="flex items-start gap-3 text-sm">
            <AlertTriangle className="w-5 h-5 text-red-400 shrink-0 mt-0.5" />
            <div>
              <p className="text-red-300 font-medium">Investigation failed</p>
              <p className="text-gray-400 mt-1">{error}</p>
            </div>
          </div>
        </Card>
      )}

      {result && (
        <Card title="Investigation complete">
          <div className="flex items-start gap-3">
            <CheckCircle2 className="w-5 h-5 text-emerald-400 shrink-0 mt-0.5" />
            <div className="flex-1 space-y-3">
              <div className="flex flex-wrap items-center gap-3 text-sm">
                <Link href={`/investigations/${result.incident_id}`}
                  className="font-mono text-xs text-sky-400 hover:underline">{result.incident_id}</Link>
                <SeverityBadge severity={result.severity} />
                <StatusBadge status={result.investigation_status} />
                {!result.persisted && (
                  <span className="text-xs text-amber-400">(not persisted — DB issue)</span>
                )}
              </div>
              <p className="text-sm text-gray-300">{result.investigation_summary}</p>
              <p className="text-sm text-gray-400">
                <span className="text-gray-500">Root cause: </span>{result.probable_root_cause}
              </p>
              <div className="flex gap-6 text-xs text-gray-500">
                <span>{result.evidence_count} evidence</span>
                <span>{result.tool_call_count} tool calls</span>
                <span>confidence {Math.round(result.confidence * 100)}%</span>
                <span>{result.execution_duration_seconds.toFixed(1)}s</span>
              </div>
              <Link href={`/investigations/${result.incident_id}`}
                className="inline-block text-sm text-emerald-400 hover:underline">
                Open full report →
              </Link>
            </div>
          </div>
        </Card>
      )}
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="block text-xs text-gray-500 mb-1.5">{label}</span>
      {children}
    </label>
  );
}
