import { getToken } from "./auth";
import type {
  ConnectorHealth,
  InvestigationAccepted,
  InvestigationDetail,
  InvestigationHealth,
  InvestigationListResponse,
  InvestigationRequest,
  InvestigationStatus,
  Project,
  ProjectStatus,
  PrometheusMatrix,
} from "./types";

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export class ApiRequestError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getToken();
  let resp: Response;
  try {
    resp = await fetch(`${BASE}${path}`, {
      ...init,
      headers: {
        "content-type": "application/json",
        ...(token ? { authorization: `Bearer ${token}` } : {}),
        ...(init?.headers ?? {}),
      },
      cache: "no-store",
    });
  } catch {
    throw new ApiRequestError(0, "BACKEND_UNREACHABLE", "FirstLight backend is unreachable");
  }
  if (!resp.ok) {
    let code = `HTTP_${resp.status}`;
    let message = resp.statusText;
    try {
      const body = await resp.json();
      if (body?.error) {
        code = body.error.code ?? code;
        message = body.error.message ?? message;
      }
    } catch { /* non-JSON error body */ }
    throw new ApiRequestError(resp.status, code, message);
  }
  if (resp.status === 204) return undefined as T;
  const text = await resp.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

export const api = {
  health: () => request<{ status: string }>("/health"),

  // auth
  register: (body: { email: string; password: string; confirm_password: string }) =>
    request<{ access_token: string; token_type: string; user: { id: number; email: string; created_at: number; is_admin?: boolean } }>(
      "/api/v1/auth/register", { method: "POST", body: JSON.stringify(body) }),
  login: (body: { email: string; password: string }) =>
    request<{ access_token: string; token_type: string; user: { id: number; email: string; created_at: number; is_admin?: boolean } }>(
      "/api/v1/auth/login", { method: "POST", body: JSON.stringify(body) }),
  me: () => request<{ id: number; email: string; created_at: number }>("/api/v1/auth/me"),

  // projects
  listProjects: () => request<Project[]>("/api/v1/projects"),
  getProject: (id: string) => request<Project>(`/api/v1/projects/${id}`),
  projectMetricsQueryRange: (projectId: string, query: string, start: number, end: number, step = "60s") =>
    request<import("./types").PrometheusMatrix>(
      `/api/v1/projects/${projectId}/metrics/query-range?${new URLSearchParams({ query, start: String(start), end: String(end), step })}`),
  getProjectStatus: (id: string) =>
    request<ProjectStatus>(`/api/v1/projects/${id}/status`),
  createProject: (body: { name: string; environment?: string; description?: string; profile?: string; context?: Record<string, unknown> }) =>
    request<Project>("/api/v1/projects", { method: "POST", body: JSON.stringify(body) }),
  updateProject: (id: string, body: { name?: string; environment?: string; description?: string; profile?: string; context?: Record<string, unknown> }) =>
    request<Project>(`/api/v1/projects/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteProject: (id: string) =>
    request<void>(`/api/v1/projects/${id}`, { method: "DELETE" }),
  upsertIntegration: (projectId: string, type: string, body: {
    endpoint_url: string; auth_type?: string; credentials?: Record<string, unknown> | null;
  }) => request<Project["integrations"][number]>(
    `/api/v1/projects/${projectId}/integrations/${type}`,
    { method: "PUT", body: JSON.stringify(body) }),
  testIntegration: (projectId: string, type: string, body?: {
    endpoint_url?: string; auth_type?: string; credentials?: Record<string, unknown> | null;
  }) => request<{ status: string; detail?: string }>(
    `/api/v1/projects/${projectId}/integrations/${type}/test`,
    { method: "POST", body: JSON.stringify(body ?? {}) }),
  detectMetrics: (projectId: string) => request<{
    detected: string[]; metric_count: number;
    mappings: Record<string, { queries: { name: string; instant: string }[] }>;
    merged: number;
  }>(`/api/v1/projects/${projectId}/detect-metrics`, { method: "POST" }),

  // investigations
  listInvestigations: (params: {
    limit?: number; offset?: number; incident_type?: string;
    status?: string; since?: number; until?: number; project_id?: string | null;
  } = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== "") q.set(k, String(v));
    });
    const qs = q.toString();
    return request<InvestigationListResponse>(
      `/api/v1/investigations${qs ? `?${qs}` : ""}`);
  },
  getInvestigation: (id: string) =>
    request<InvestigationDetail>(`/api/v1/investigations/${id}`),
  createInvestigation: (body: InvestigationRequest) =>
    request<InvestigationAccepted>("/api/v1/investigations", {
      method: "POST", body: JSON.stringify(body),
    }),
  getInvestigationStatus: (id: string) =>
    request<InvestigationStatus>(`/api/v1/investigations/${id}/status`),
  investigationHealth: () =>
    request<InvestigationHealth>("/api/v1/investigations/health"),

  // connectors
  connectorHealth: (name: "prometheus" | "loki" | "shoppulse" | "github") =>
    request<ConnectorHealth>(`/api/v1/connectors/${name}/health`),
  shoppulseHealthDetails: () =>
    request<Record<string, unknown>>("/api/v1/shoppulse/health/details"),
  shoppulseBuild: () =>
    request<Record<string, unknown>>("/api/v1/shoppulse/build"),
  shoppulseFaults: () =>
    request<Record<string, unknown>>("/api/v1/shoppulse/faults"),
  githubCommits: (limit = 5) =>
    request<Record<string, unknown>>(`/api/v1/github/commits?limit=${limit}`),
  githubRepository: () =>
    request<Record<string, unknown>>("/api/v1/github/repository"),
  prometheusQuery: (query: string) =>
    request<Record<string, unknown>>(
      `/api/v1/metrics/query?query=${encodeURIComponent(query)}`),
  prometheusQueryRange: (query: string, start: number, end: number, step: string) =>
    request<PrometheusMatrix>("/api/v1/metrics/query-range", {
      method: "POST",
      body: JSON.stringify({ query, start, end, step }),
    }),
};
