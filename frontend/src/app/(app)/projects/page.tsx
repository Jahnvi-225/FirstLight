"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FolderPlus, Loader2, Trash2 } from "lucide-react";
import { api, ApiRequestError } from "@/lib/api";
import { setSelectedProjectId } from "@/lib/project";
import type { Project } from "@/lib/types";
import { Card, EmptyState, ErrorState, Loading } from "@/components/ui";

const ENV_LABELS: Record<string, string> = {
  production: "Production", staging: "Staging", development: "Development", other: "Other",
};

const STATUS_STYLES: Record<string, string> = {
  connected: "text-emerald-400",
  not_tested: "text-gray-500",
  not_configured: "text-gray-600",
  connection_failed: "text-red-400",
  auth_failed: "text-amber-400",
  invalid_url: "text-amber-400",
};

export default function ProjectsPage() {
  const router = useRouter();
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const [deleting, setDeleting] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true); setError(null);
    try { setProjects(await api.listProjects()); }
    catch (e) { setError(e); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => { load(); }, [load]);

  async function remove(id: string) {
    if (!confirm("Delete this project and its integrations?")) return;
    setDeleting(id);
    try { await api.deleteProject(id); await load(); }
    catch (e) { setError(e); }
    finally { setDeleting(null); }
  }

  return (
    <div className="space-y-5">
      <header className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold accent-text">Projects</h1>
          <p className="text-sm text-gray-500">Monitoring targets you can investigate</p>
        </div>
        <Link href="/projects/new"
          className="inline-flex items-center gap-2 bg-gradient-to-r from-emerald-500 to-cyan-500 hover:from-emerald-400 hover:to-cyan-400 text-white text-sm font-medium rounded-lg px-4 py-2 shadow-lg shadow-emerald-500/20 transition-all">
          <FolderPlus className="w-4 h-4" /> Add Project
        </Link>
      </header>

      {loading ? <Loading /> : error ? <ErrorState error={error} onRetry={load} /> : (
        !projects?.length ? (
          <Card>
            <EmptyState message="No projects yet — select an existing project or add a new one to connect monitoring integrations." />
            <div className="flex justify-center pb-4">
              <Link href="/projects/new"
                className="inline-flex items-center gap-2 bg-gradient-to-r from-emerald-500 to-cyan-500 hover:from-emerald-400 hover:to-cyan-400 text-white text-sm font-medium rounded-lg px-4 py-2 transition-all">
                <FolderPlus className="w-4 h-4" /> Add your first project
              </Link>
            </div>
          </Card>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
            {projects.map((p) => {
              const tested = p.integrations.filter((i) => i.connection_status === "connected").length;
              return (
                <div key={p.id}
                  onClick={() => { setSelectedProjectId(p.id); router.push("/dashboard"); }}
                  className="cursor-pointer transition-transform hover:-translate-y-0.5">
                <Card title={p.name}>
                  <div className="flex items-center justify-between mb-2">
                    <span className="text-[11px] font-medium text-emerald-300 bg-emerald-500/10 border border-emerald-500/30 rounded px-2 py-0.5">
                      {ENV_LABELS[p.environment] ?? p.environment}
                    </span>
                    <span className="text-xs text-gray-500">
                      {tested}/{p.integrations.length || 4} integrations connected
                    </span>
                  </div>
                  {p.description && <p className="text-xs text-gray-500 mb-3 line-clamp-2">{p.description}</p>}
                  <div className="space-y-1 mb-4">
                    {(["prometheus", "loki", "app_health", "github"] as const).map((t) => {
                      const i = p.integrations.find((x) => x.integration_type === t);
                      return (
                        <div key={t} className="flex justify-between text-xs">
                          <span className="text-gray-500 capitalize">{t.replace("_", " ")}</span>
                          <span className={STATUS_STYLES[i?.connection_status ?? "not_configured"] ?? "text-gray-500"}>
                            {i ? i.connection_status.replace(/_/g, " ") : "not configured"}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                  <div className="flex items-center justify-between text-[11px] text-gray-600">
                    <span>Created {new Date(p.created_at * 1000).toLocaleDateString()}</span>
                    <div className="flex gap-2">
                      <button onClick={() => { setSelectedProjectId(p.id); router.push("/dashboard"); }}
                        className="text-emerald-400 hover:text-emerald-300 font-medium">Open →</button>
                      <button onClick={(e) => { e.stopPropagation(); remove(p.id); }} disabled={deleting === p.id}
                        className="text-gray-500 hover:text-red-400 disabled:opacity-40">
                        {deleting === p.id ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Trash2 className="w-3.5 h-3.5" />}
                      </button>
                    </div>
                  </div>
                </Card>
                </div>
              );
            })}
          </div>
        )
      )}
      {error instanceof ApiRequestError && null}
    </div>
  );
}
