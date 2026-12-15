// Shared TypeScript types mirroring backend schemas.

export type IncidentType =
  | "auto" | "api_failure" | "api_5xx" | "latency" | "db_issue"
  | "payment_failure" | "deployment_regression" | "container_failure"
  | "job_failure" | "unknown";

export type Severity = "low" | "medium" | "high" | "critical";

const INCIDENT_TYPE_LABELS: Record<string, string> = {
  auto: "Auto-detect",
  api_5xx: "API 5xx",
  latency: "Latency",
  db_issue: "DB Issue",
  payment_failure: "Payment Failure",
  deployment_regression: "Deployment Regression",
  container_failure: "Container Failure",
  job_failure: "Job Failure",
  unknown: "Unknown",
};

export function incidentTypeLabel(t: string): string {
  return INCIDENT_TYPE_LABELS[t] ?? t.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export interface ProjectIntegration {
  id: number;
  integration_type: string;
  endpoint_url: string;
  auth_type: string;
  connection_status: string;
  last_tested_at: number | null;
  created_at: number;
  updated_at: number;
}

export interface Project {
  id: string;
  name: string;
  environment: string;
  description: string;
  profile: string;
  context?: Record<string, unknown>;
  created_at: number;
  updated_at: number;
  integrations: ProjectIntegration[];
}

export interface ProjectStatus {
  project: { id: string; name: string; environment: string; profile: string };
  integrations: { type: string; status: string; detail?: string; latency_ms?: number }[];
}

export interface InvestigationRequest {
  incident_type: IncidentType;
  incident_description: string;
  severity?: Severity;
  affected_services?: string[];
  investigation_window_minutes?: number;
  project_id?: string | null;
}

export interface InvestigationAccepted {
  investigation_id: string;
  status: string;
  created_at: number | null;
}

export interface InvestigationStatus {
  investigation_id: string;
  status: string;
  created_at: number | null;
  started_at: number | null;
  completed_at: number | null;
  duration_seconds: number | null;
  error: string | null;
}

export interface InvestigationResponse {
  incident_id: string;
  incident_type: string;
  severity: string;
  investigation_status: string;
  affected_services: string[];
  evidence_count: number;
  tool_call_count: number;
  investigation_iterations: number;
  probable_root_cause: string;
  confidence: number;
  supporting_evidence: string[];
  contradictory_evidence: string[];
  recommendations: string[];
  investigation_timeline: TimelinePoint[];
  investigation_errors: string[];
  investigation_summary: string;
  execution_duration_seconds: number;
  persisted: boolean;
}

export interface TimelinePoint {
  timestamp: number;
  source: string;
  description: string;
  evidence_id?: string;
}

export interface InvestigationListItem {
  id: string;
  incident_type: string;
  incident_description: string;
  severity: string;
  status: string;
  mode: string;
  project_id: string | null;
  affected_services: string[];
  created_at: number;
  duration_seconds: number | null;
  confidence: number | null;
  probable_root_cause: string;
}

export interface InvestigationListResponse {
  items: InvestigationListItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface InvestigationEvidenceItem {
  id: string;
  source: string;
  tool: string;
  query: string;
  timestamp: number;
  time_range: [number, number] | null;
  summary: string;
  data: Record<string, unknown>;
  truncated: boolean;
  error: string | null;
  evidence_type?: string;
  capability?: string | null;
  service?: string | null;
  observation?: Record<string, unknown> | null;
  collection_status?: string;
  project_id?: string | null;
}

export interface InvestigationDetail {
  id: string;
  incident_type: string;
  incident_description: string;
  severity: string;
  status: string;
  mode: string;
  project_id: string | null;
  llm_provider: string | null;
  affected_services: string[];
  started_at: number;
  completed_at: number | null;
  duration_seconds: number | null;
  created_at: number;
  tool_call_count: number;
  iterations: number;
  llm_assisted_stages: string[];
  investigation_errors: string[];
  report: {
    probable_root_cause: string;
    confidence: number;
    summary: string;
    supporting_evidence: string[];
    contradictory_evidence: string[];
    recommendations: string[];
    timeline: TimelinePoint[];
    observed_symptoms: string[];
    missing_evidence: string[];
    full_report: Record<string, unknown>;
  } | null;
  evidence: InvestigationEvidenceItem[];
}

export interface ConnectorHealth {
  connector?: string;
  status?: string;
  reachable?: boolean;
  healthy?: boolean;
  latency_ms?: number;
  detail?: string;
  [key: string]: unknown;
}

export interface InvestigationHealth {
  engine: string;
  status: string;
  mcp_reachable: boolean;
  mcp_tools_available: number;
  detail: string | null;
}

export interface ApiError {
  error: { code: string; message: string };
}

export interface PrometheusMatrix {
  status: string;
  data?: {
    resultType: string;
    result: { metric: Record<string, string>; values: [number, string][] }[];
  };
}
