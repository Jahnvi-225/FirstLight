"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { AlertTriangle, FolderKanban, Loader2 } from "lucide-react";
import Link from "next/link";
import { api, ApiRequestError } from "@/lib/api";
import { getSelectedProjectId, PROJECT_CHANGE_EVENT } from "@/lib/project";
import { type Project, type Severity } from "@/lib/types";
import { Card } from "@/components/ui";

const SEVERITIES: Severity[] = ["low", "medium", "high", "critical"];
const WINDOWS = [15, 30, 60, 120, 360, 1440];

export default function InvestigationForm() {
  const router = useRouter();
  const [description, setDescription] = useState("");
  const [severity, setSeverity] = useState<Severity>("medium");
  const [services, setServices] = useState("");
  const [windowMin, setWindowMin] = useState(60);
  const [submitting, setSubmitting] = useState(false);
  const [queuedId, setQueuedId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState<string>("");

  // Investigation is locked to the project selected on the Projects page -
  // no per-form override. Data shown/submitted is that project's only.
  useEffect(() => {
    let cancelled = false;
    const sync = () => {
      const selected = getSelectedProjectId();
      setProjectId(selected ?? "");
      if (selected) {
        api.listProjects().then((list) => {
          if (!cancelled) setProjects(list);
        }).catch(() => {});
      }
    };
    sync();
    window.addEventListener(PROJECT_CHANGE_EVENT, sync);
    return () => { cancelled = true; window.removeEventListener(PROJECT_CHANGE_EVENT, sync); };
  }, []);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true); setError(null); setQueuedId(null);
    try {
      const res = await api.createInvestigation({
        incident_type: "auto",
        incident_description: description,
        severity,
        affected_services: services.split(",").map((s) => s.trim()).filter(Boolean),
        investigation_window_minutes: windowMin,
        project_id: projectId || null,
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
            <Field label="Project">
              {projectId ? (
                <div className="w-full bg-gray-900 border border-emerald-500/40 rounded px-3 py-2 text-sm text-gray-200 flex items-center justify-between">
                  <span className="truncate">{projects.find((p) => p.id === projectId)?.name ?? projectId}</span>
                  <Link href="/projects" className="text-[11px] text-gray-500 hover:text-emerald-300 shrink-0">change on Projects →</Link>
                </div>
              ) : (
                <div className="w-full bg-gray-900 border border-edge rounded px-3 py-2 text-sm text-gray-500">
                  Default target (ShopPulse demo){" "}
                  <Link href="/projects" className="text-emerald-400 hover:text-emerald-300">select a project</Link>
                </div>
              )}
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
          {projectId && (
            <p className="text-xs text-gray-500 flex items-center gap-1.5">
              <FolderKanban className="w-3.5 h-3.5" />
              Investigation runs against <span className="text-gray-300">{projects.find((p) => p.id === projectId)?.name ?? "selected project"}</span> only.
            </p>
          )}
          {!projectId && (
            <p className="text-xs text-gray-500 flex items-center gap-1.5">
              <FolderKanban className="w-3.5 h-3.5" />
              {projects.length
                ? <>No project selected — pick one on the <Link href="/projects" className="text-emerald-400 hover:text-emerald-300">Projects</Link> page to scope this investigation, or it uses the default ShopPulse target.</>
                : <>No projects yet — investigations use the default ShopPulse target.{" "}
                    <Link href="/projects/new" className="text-emerald-400 hover:text-emerald-300">Add a project</Link></>}
            </p>
          )}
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
