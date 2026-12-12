/** Wire types. Mirrors the FastAPI schemas in backend/app/schemas. */

export type IncidentSeverity = "sev1" | "sev2" | "sev3" | "sev4";

export type IncidentStatus =
  | "detected"
  | "triaging"
  | "investigating"
  | "root_cause_identified"
  | "remediation_proposed"
  | "awaiting_approval"
  | "executing"
  | "verifying"
  | "resolved"
  | "escalated"
  | "failed"
  | "reopened";

export type IncidentSource = "api" | "manual" | "cloudwatch" | "prometheus" | "webhook";

export interface Incident {
  id: string;
  reference: string;
  title: string;
  description: string | null;
  severity: IncidentSeverity;
  status: IncidentStatus;
  source: IncidentSource;
  service_id: string | null;
  detected_at: string;
  acknowledged_at: string | null;
  resolved_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface IncidentEvent {
  id: string;
  event_type: string;
  from_status: IncidentStatus | null;
  to_status: IncidentStatus | null;
  actor_type: "user" | "system" | "agent";
  actor_user_id: string | null;
  message: string | null;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface VerificationCriterion {
  criterion: string;
  observed: string;
  passed: boolean;
}

/** What the stored records say about remediation - never a placeholder. */
export interface Verification {
  executed: boolean;
  recovered: boolean;
  action: string | null;
  target: string | null;
  provider: string | null;
  executed_at: string | null;
  verified_at: string | null;
  criteria: VerificationCriterion[];
  note: string;
}

export interface IncidentDetail extends Incident {
  events: IncidentEvent[];
  allowed_transitions: IncidentStatus[];
  verification: Verification | null;
}

export interface PageResponse<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface StatusCounts {
  counts: Record<string, number>;
  total: number;
}

export interface Membership {
  organization_id: string;
  organization_name: string;
  organization_slug: string;
  role: string;
}

export interface UserProfile {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  last_login_at: string | null;
  created_at: string;
}

export interface MeResponse {
  user: UserProfile;
  memberships: Membership[];
  active_organization_id: string | null;
  active_role: string | null;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  organization_id: string | null;
  role: string | null;
}

export interface ApiErrorBody {
  code: string;
  message: string;
  details: Record<string, unknown>;
  request_id: string | null;
}

export interface Approval {
  id: string;
  incident_id: string;
  action: string;
  target: string;
  risk_class: "low" | "medium" | "high" | "critical";
  status: "pending" | "approved" | "rejected" | "expired" | "executed" | "failed";
  rationale: string | null;
  rollback_plan: string | null;
  requested_by: string;
  approver_user_id: string | null;
  decision_reason: string | null;
  decided_at: string | null;
  expires_at: string;
  executed_at: string | null;
  execution_detail: string | null;
  created_at: string;
}

export interface ExecutionResult {
  approval: Approval;
  recovered: boolean;
  criteria: { criterion: string; observed: string; passed: boolean }[];
  provider: string;
}

export interface EvidenceItem {
  id: string;
  kind: "log" | "metric" | "deployment" | "topology" | "historical";
  source: string;
  observed_at: string;
  window: string;
  excerpt: string;
  interpretation: string;
  synthetic: boolean;
}

export interface Hypothesis {
  origin: string;
  statement: string;
  confidence: number;
  supporting_evidence_ids: string[];
  contradicting_evidence_ids: string[];
  missing_evidence: string[];
  scoring_note: string;
}

export interface InvestigationReport {
  incident_id: string;
  service_ref: string | null;
  summary: string;
  confirmed_facts: string[];
  hypotheses: Hypothesis[];
  evidence: EvidenceItem[];
  missing_evidence: string[];
  remediation: {
    steps: { action: string; target: string; risk_class: string; reversible: boolean; rationale: string }[];
    requires_approval: boolean;
    highest_risk: string;
    based_on_evidence_ids: string[];
  } | null;
  verification: { recovered: boolean; criteria: unknown[]; evidence_ids: string[]; note: string } | null;
  steps: { node: string; duration_ms: number; evidence_added: number }[];
  terminal_reason: string | null;
  model_calls: number;
  synthetic_data: boolean;
}
