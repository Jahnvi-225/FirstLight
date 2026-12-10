"use client";

import { useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { AlertTriangle, Loader2 } from "lucide-react";
import { api, ApiRequestError } from "@/lib/api";
import { incidentTypeLabel, type IncidentType, type Severity } from "@/lib/types";
import { Card } from "@/components/ui";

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
  const [queuedId, setQueuedId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true); setError(null); setQueuedId(null);
    try {
      const res = await api.createInvestigation({
        incident_type: type,
        incident_description: description,
        severity,
        affected_services: services.split(",").map((s) => s.trim()).filter(Boolean),
        investigation_window_minutes: windowMin,
      });
      setQueuedId(res.investigation_id);
      router.push(`/investigations/${res.investigation_id}`);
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
                {TYPES.map((t) => <option key={t} value={t}>{incidentTypeLabel(t)}</option>)}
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
          <button type="submit" disabled={submitting || queuedId !== null || description.trim().length < 3}
            className="inline-flex items-center gap-2 bg-gradient-to-r from-emerald-500 to-cyan-500 hover:from-emerald-400 hover:to-cyan-400 disabled:opacity-50 text-white text-sm font-medium rounded-lg px-5 py-2.5 shadow-lg shadow-emerald-500/20 transition-all">
            {submitting && <Loader2 className="w-4 h-4 animate-spin" />}
            {submitting ? "Queueing…" : "Run investigation"}
          </button>
        </form>
      </Card>

      {(submitting || queuedId) && (
        <Card>
          <div className="flex items-center gap-3 text-sm text-gray-300 py-2">
            <Loader2 className="w-4 h-4 animate-spin text-emerald-400" />
            {queuedId
              ? <>Investigation <span className="font-mono text-xs">{queuedId}</span> queued — redirecting to live status…</>
              : "Submitting investigation to the FirstLight queue…"}
          </div>
        </Card>
      )}

      {error && (
        <Card>
          <div className="flex items-start gap-3 text-sm">
            <AlertTriangle className="w-5 h-5 text-red-400 shrink-0 mt-0.5" />
            <div>
              <p className="text-red-300 font-medium">Submission failed</p>
              <p className="text-gray-400 mt-1">{error}</p>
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
