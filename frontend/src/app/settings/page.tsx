"use client";

import { Card } from "@/components/ui";

export default function SettingsPage() {
  return (
    <div className="space-y-5 max-w-2xl">
      <header>
        <h1 className="text-2xl font-bold accent-text">Settings</h1>
        <p className="text-sm text-gray-500">Local development configuration</p>
      </header>
      <Card title="Backend connection">
        <dl className="space-y-2 text-sm">
          <div className="flex justify-between">
            <dt className="text-gray-500">API base URL</dt>
            <dd className="font-mono text-xs text-gray-300">{process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"}</dd>
          </div>
          <div className="flex justify-between">
            <dt className="text-gray-500">Configured via</dt>
            <dd className="font-mono text-xs text-gray-300">NEXT_PUBLIC_API_URL (.env.local)</dd>
          </div>
          <div className="flex justify-between">
            <dt className="text-gray-500">Auth</dt>
            <dd className="text-xs text-amber-400">none — local dev only, do not expose</dd>
          </div>
        </dl>
      </Card>
      <Card title="Investigation engine">
        <p className="text-sm text-gray-400">
          Deterministic LangGraph engine with optional LLM assistance (Gemini).
          LLM is controlled backend-side via <code className="font-mono text-xs">LLM_ENABLED</code> +{" "}
          <code className="font-mono text-xs">GEMINI_API_KEY</code> — not exposed to this UI.
        </p>
      </Card>
      <Card title="Safety model">
        <ul className="text-sm text-gray-400 space-y-1.5 list-disc pl-4">
          <li>All integrations are read-only — no write/remediation tools exist.</li>
          <li>Evidence is treated as untrusted data; LLM cannot invoke tools.</li>
          <li>Deterministic confidence scoring is authoritative.</li>
          <li>Fault activation/reset lives in Connected App demo API only.</li>
        </ul>
      </Card>
    </div>
  );
}
