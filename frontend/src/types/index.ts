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

export interface IncidentDetail extends Incident {
  events: IncidentEvent[];
  allowed_transitions: IncidentStatus[];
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
