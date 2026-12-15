"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { getSelectedProjectId, PROJECT_CHANGE_EVENT } from "@/lib/project";
import type { ProjectStatus } from "@/lib/types";
import { Card, EmptyState, Loading, StatusBadge } from "@/components/ui";

export default function SettingsPage() {
  const [projectId, setProjectId] = useState<string | null>(null);
  const [status, setStatus] = useState<ProjectStatus | null>(null);

  useEffect(() => {
    const sync = () => {
      const pid = getSelectedProjectId();
      setProjectId(pid);
      setStatus(null);
      if (pid) api.getProjectStatus(pid).then(setStatus).catch(() => {});
    };
    sync();
    window.addEventListener(PROJECT_CHANGE_EVENT, sync);
    return () => window.removeEventListener(PROJECT_CHANGE_EVENT, sync);
  }, []);

  return (
    <div className="space-y-5 max-w-2xl">
      <header>
        <h1 className="text-2xl font-bold accent-text">Settings</h1>
        <p className="text-sm text-gray-500">Project configuration and platform info</p>
      </header>

      <Card title="Selected project">
        {!projectId ? (
          <>
            <EmptyState message="No project selected — pick a project on the Projects page to see its settings" />
            <p className="text-center -mt-6 pb-4">
              <Link href="/projects" className="text-sm text-emerald-400 hover:text-emerald-300">Go to Projects →</Link>
            </p>
          </>
        ) : !status ? <Loading /> : (
          <div className="space-y-4">
            <dl className="space-y-2 text-sm">
              <div className="flex justify-between">
                <dt className="text-gray-500">Name</dt>
                <dd className="text-gray-200">{status.project.name}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-gray-500">Environment</dt>
                <dd className="text-gray-200">{status.project.environment}</dd>
              </div>
            </dl>
            <div>
              <p className="text-xs text-gray-500 mb-2">Integrations</p>
              <div className="grid grid-cols-2 gap-2">
                {status.integrations.map((i) => (
                  <div key={i.type} className="flex items-center justify-between rounded-lg border border-edge bg-black/[0.04] px-3 py-2">
                    <span className="text-xs text-gray-300 capitalize">{i.type.replace(/_/g, " ")}</span>
                    <StatusBadge status={i.status === "connected" ? "ok" : i.status === "auth_failed" ? "degraded" : "unreachable"} />
                  </div>
                ))}
                {!status.integrations.length && (
                  <p className="text-xs text-gray-500 col-span-2">No integrations configured</p>
                )}
              </div>
            </div>
            <p className="text-xs text-gray-600">
              Integrations are managed on the <Link href="/projects" className="text-emerald-400 hover:text-emerald-300">Projects</Link> page.
            </p>
          </div>
        )}
      </Card>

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
            <dd className="text-xs text-amber-400">JWT bearer — per-user accounts</dd>
          </div>
        </dl>
      </Card>
      <Card title="Safety model">
        <ul className="text-sm text-gray-400 space-y-1.5 list-disc pl-4">
          <li>All integrations are read-only — no write/remediation tools exist.</li>
          <li>Evidence is treated as untrusted data; LLM cannot invoke tools.</li>
          <li>Deterministic confidence scoring is authoritative.</li>
        </ul>
      </Card>
    </div>
  );
}
