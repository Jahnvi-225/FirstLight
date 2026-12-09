import type {
  ConnectorHealth,
  InvestigationAccepted,
  InvestigationDetail,
  InvestigationHealth,
  InvestigationListResponse,
  InvestigationRequest,
  InvestigationStatus,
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
  let resp: Response;
  try {
    resp = await fetch(`${BASE}${path}`, {
      ...init,
      headers: { "content-type": "application/json", ...(init?.headers ?? {}) },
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
  return resp.json() as Promise<T>;
}

export const api = {
  health: () => request<{ status: string }>("/health"),

  // investigations
  listInvestigations: (params: {
    limit?: number; offset?: number; incident_type?: string;
    status?: string; since?: number; until?: number;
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
