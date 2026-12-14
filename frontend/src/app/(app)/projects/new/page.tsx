"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowLeft, ArrowRight, CheckCircle2, Loader2, XCircle } from "lucide-react";
import { api, ApiRequestError } from "@/lib/api";
import { setSelectedProjectId } from "@/lib/project";
import { Card } from "@/components/ui";

type Env = "production" | "staging" | "development" | "other";
type IntegKey = "prometheus" | "loki" | "app_health" | "github";

interface IntegForm {
  url: string;
  token: string;
  status: "idle" | "testing" | "connected" | "connection_failed" | "auth_failed" | "invalid_url" | "not_configured";
  detail?: string;
}

const INTEGRATIONS: { key: IntegKey; label: string; required: boolean; placeholder: string; hint: string }[] = [
  { key: "prometheus", label: "Prometheus URL", required: true, placeholder: "https://prometheus.example.com", hint: "Metrics query API" },
  { key: "loki", label: "Loki URL", required: true, placeholder: "https://loki.example.com", hint: "Log query API" },
  { key: "app_health", label: "Application Health URL", required: false, placeholder: "https://api.example.com/health", hint: "Health/readiness endpoint" },
  { key: "github", label: "GitHub Repository URL", required: false, placeholder: "https://github.com/org/repo", hint: "Commit/deploy context" },
];

const emptyInteg = (): IntegForm => ({ url: "", token: "", status: "idle" });

export default function NewProjectPage() {
  const router = useRouter();
  const [step, setStep] = useState(0);
  const [name, setName] = useState("");
  const [environment, setEnvironment] = useState<Env>("other");
  const [profile, setProfile] = useState<"generic" | "shoppulse">("generic");
  const [description, setDescription] = useState("");
  const [integrations, setIntegrations] = useState<Record<IntegKey, IntegForm>>({
    prometheus: emptyInteg(), loki: emptyInteg(), app_health: emptyInteg(), github: emptyInteg(),
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [projectId, setProjectId] = useState<string | null>(null);

  function setInteg(key: IntegKey, patch: Partial<IntegForm>) {
    setIntegrations((prev) => ({ ...prev, [key]: { ...prev[key], ...patch } }));
  }

  async function testOne(key: IntegKey) {
    const form = integrations[key];
    if (!form.url.trim()) { setInteg(key, { status: "not_configured", detail: "URL is empty" }); return; }
    setInteg(key, { status: "testing" });
    try {
      // Project must exist before integrations can be saved/tested against it.
      let pid = projectId;
      if (!pid) {
        const p = await api.createProject({ name: name.trim(), environment, description, profile });
        pid = p.id;
        setProjectId(pid);
      }
      // Save first so the test hits persisted config semantics, then probe.
      await api.upsertIntegration(pid, key, {
        endpoint_url: form.url.trim(),
        auth_type: form.token ? "bearer" : "none",
        credentials: form.token ? { token: form.token } : null,
      });
      const res = await api.testIntegration(pid, key);
      setInteg(key, { status: res.status as IntegForm["status"], detail: res.detail });
    } catch (err) {
      setInteg(key, { status: "connection_failed", detail: err instanceof ApiRequestError ? err.message : "test failed" });
    }
  }

  async function finish() {
    setSaving(true); setError(null);
    try {
      let pid = projectId;
      if (!pid) {
        const p = await api.createProject({ name: name.trim(), environment, description, profile });
        pid = p.id;
      }
      // Persist any integrations that were filled but not yet saved.
      for (const { key } of INTEGRATIONS) {
        const form = integrations[key];
        if (!form.url.trim()) continue;
        await api.upsertIntegration(pid, key, {
          endpoint_url: form.url.trim(),
          auth_type: form.token ? "bearer" : "none",
          credentials: form.token ? { token: form.token } : null,
        });
        await api.testIntegration(pid, key).catch(() => null);
      }
      setSelectedProjectId(pid);
      router.push("/dashboard");
    } catch (err) {
      setError(err instanceof ApiRequestError ? err.message : "Failed to save project");
      setSaving(false);
    }
  }

  const canNext = step === 0 ? name.trim().length > 0
    : step === 1 ? integrations.prometheus.url.trim().length > 0 && integrations.loki.url.trim().length > 0
    : true;

  return (
    <div className="max-w-2xl mx-auto space-y-5">
      <header className="flex items-center gap-3">
        <button onClick={() => (step === 0 ? router.push("/projects") : setStep(step - 1))}
          className="text-gray-500 hover:text-gray-200"><ArrowLeft className="w-5 h-5" /></button>
        <div>
          <h1 className="text-2xl font-bold accent-text">Add Project</h1>
          <p className="text-sm text-gray-500">Step {step + 1} of 3</p>
        </div>
      </header>

      <div className="flex gap-2">
        {["Project info", "Integrations", "Review"].map((label, i) => (
          <div key={label} className={`flex-1 h-1.5 rounded-full ${i <= step ? "bg-gradient-to-r from-emerald-500 to-cyan-500" : "bg-gray-800"}`} />
        ))}
      </div>

      {step === 0 && (
        <Card title="Basic information">
          <div className="space-y-4">
            <Field label="Project name *">
              <input value={name} onChange={(e) => setName(e.target.value)} required
                placeholder="e.g. ShopPulse Demo"
                className="w-full bg-gray-900 border border-edge rounded-lg px-3 py-2.5 text-sm focus:outline-none focus:border-emerald-500/60" />
            </Field>
            <Field label="Environment">
              <select value={environment} onChange={(e) => setEnvironment(e.target.value as Env)}
                className="w-full bg-gray-900 border border-edge rounded-lg px-3 py-2.5 text-sm">
                <option value="production">Production</option>
                <option value="staging">Staging</option>
                <option value="development">Development</option>
                <option value="other">Other</option>
              </select>
            </Field>
            <Field label="Investigation profile">
              <select value={profile} onChange={(e) => setProfile(e.target.value as "generic" | "shoppulse")}
                className="w-full bg-gray-900 border border-edge rounded-lg px-3 py-2.5 text-sm">
                <option value="generic">Generic — standard metrics/logs/health signals</option>
                <option value="shoppulse">ShopPulse demo — app-specific metric &amp; fault templates</option>
              </select>
            </Field>
            <Field label="Description">
              <textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={3}
                placeholder="What does this project do?"
                className="w-full bg-gray-900 border border-edge rounded-lg px-3 py-2.5 text-sm focus:outline-none focus:border-emerald-500/60" />
            </Field>
          </div>
        </Card>
      )}

      {step === 1 && (
        <Card title="Monitoring integrations">
          <div className="space-y-5">
            {INTEGRATIONS.map((integ) => {
              const form = integrations[integ.key];
              return (
                <div key={integ.key} className="rounded-lg border border-edge p-4 space-y-3">
                  <div className="flex items-center justify-between">
                    <label className="text-sm font-medium text-gray-200">
                      {integ.label} {integ.required && <span className="text-emerald-400">*</span>}
                    </label>
                    <button type="button" onClick={() => testOne(integ.key)} disabled={form.status === "testing"}
                      className="text-xs text-emerald-400 hover:text-emerald-300 disabled:opacity-50 inline-flex items-center gap-1">
                      {form.status === "testing" ? <Loader2 className="w-3 h-3 animate-spin" /> : null}
                      Test Connection
                    </button>
                  </div>
                  <p className="text-[11px] text-gray-600">{integ.hint} · e.g. {integ.placeholder}</p>
                  <input value={form.url} onChange={(e) => setInteg(integ.key, { url: e.target.value, status: "idle" })}
                    placeholder={integ.placeholder}
                    className="w-full bg-gray-900 border border-edge rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-emerald-500/60" />
                  <input type="password" value={form.token} onChange={(e) => setInteg(integ.key, { token: e.target.value })}
                    placeholder="Access token (optional, stored encrypted)"
                    className="w-full bg-gray-900 border border-edge rounded-lg px-3 py-2 text-xs font-mono focus:outline-none focus:border-emerald-500/60" />
                  <StatusLine status={form.status} detail={form.detail} />
                </div>
              );
            })}
          </div>
        </Card>
      )}

      {step === 2 && (
        <Card title="Review & save">
          <dl className="space-y-2 text-sm">
            <Row k="Name" v={name} />
            <Row k="Environment" v={environment} />
            {description && <Row k="Description" v={description} />}
            <div className="pt-2 border-t border-edge/60">
              <p className="text-xs text-gray-500 mb-2">Integrations</p>
              {INTEGRATIONS.filter(({ key }) => integrations[key].url.trim()).map(({ key, label }) => (
                <div key={key} className="flex justify-between text-xs py-1">
                  <span className="text-gray-400">{label}</span>
                  <span className={statusColor(integrations[key].status)}>{integrations[key].status.replace(/_/g, " ") || "saved"}</span>
                </div>
              ))}
            </div>
          </dl>
          {error && <p className="mt-3 text-sm text-red-400">{error}</p>}
        </Card>
      )}

      <div className="flex justify-between">
        <button onClick={() => setStep(Math.max(0, step - 1))} disabled={step === 0}
          className="text-sm text-gray-500 hover:text-gray-200 disabled:opacity-30">Back</button>
        {step < 2 ? (
          <button onClick={() => setStep(step + 1)} disabled={!canNext}
            className="inline-flex items-center gap-2 bg-gradient-to-r from-emerald-500 to-cyan-500 hover:from-emerald-400 hover:to-cyan-400 disabled:opacity-50 text-white text-sm font-medium rounded-lg px-5 py-2.5 transition-all">
            Next <ArrowRight className="w-4 h-4" />
          </button>
        ) : (
          <button onClick={finish} disabled={saving}
            className="inline-flex items-center gap-2 bg-gradient-to-r from-emerald-500 to-cyan-500 hover:from-emerald-400 hover:to-cyan-400 disabled:opacity-50 text-white text-sm font-medium rounded-lg px-5 py-2.5 transition-all">
            {saving && <Loader2 className="w-4 h-4 animate-spin" />}
            {saving ? "Saving…" : "Save project"}
          </button>
        )}
      </div>
    </div>
  );
}

function statusColor(s: IntegForm["status"]) {
  return s === "connected" ? "text-emerald-400" : s === "testing" ? "text-cyan-300" : s === "idle" ? "text-gray-500" : "text-amber-400";
}

function StatusLine({ status, detail }: { status: IntegForm["status"]; detail?: string }) {
  if (status === "idle") return null;
  const map: Record<string, { icon: React.ReactNode; cls: string; label: string }> = {
    testing: { icon: <Loader2 className="w-3.5 h-3.5 animate-spin" />, cls: "text-cyan-300", label: "Testing…" },
    connected: { icon: <CheckCircle2 className="w-3.5 h-3.5" />, cls: "text-emerald-400", label: "Connected" },
    connection_failed: { icon: <XCircle className="w-3.5 h-3.5" />, cls: "text-red-400", label: "Connection failed" },
    auth_failed: { icon: <XCircle className="w-3.5 h-3.5" />, cls: "text-amber-400", label: "Authentication failed" },
    invalid_url: { icon: <XCircle className="w-3.5 h-3.5" />, cls: "text-amber-400", label: "Invalid URL" },
    not_configured: { icon: <XCircle className="w-3.5 h-3.5" />, cls: "text-gray-500", label: "Not configured" },
  };
  const s = map[status] ?? map.not_configured;
  return (
    <p className={`text-xs flex items-center gap-1.5 ${s.cls}`}>
      {s.icon} {s.label}{detail ? ` — ${detail}` : ""}
    </p>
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

function Row({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex justify-between gap-3">
      <dt className="text-xs text-gray-500">{k}</dt>
      <dd className="text-xs text-gray-300 text-right">{v}</dd>
    </div>
  );
}
