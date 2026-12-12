/**
 * Thin typed client over the API.
 *
 * One place decides how the token is attached and how an error envelope becomes
 * a thrown ApiError, so no component has to parse error shapes itself.
 */

import type {
  ApiErrorBody,
  Approval,
  ExecutionResult,
  Incident,
  IncidentDetail,
  MeResponse,
  PageResponse,
  StatusCounts,
  TokenResponse,
} from "../types";

const BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");
const TOKEN_KEY = "sentinelops.access_token";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;
  readonly requestId: string | null;

  constructor(status: number, body: ApiErrorBody) {
    super(body.message);
    this.name = "ApiError";
    this.status = status;
    this.code = body.code;
    this.details = body.details ?? {};
    this.requestId = body.request_id ?? null;
  }
}

export const tokenStore = {
  get(): string | null {
    return window.localStorage.getItem(TOKEN_KEY);
  },
  set(token: string): void {
    window.localStorage.setItem(TOKEN_KEY, token);
  },
  clear(): void {
    window.localStorage.removeItem(TOKEN_KEY);
  },
};

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (init.body) headers.set("Content-Type", "application/json");
  const token = tokenStore.get();
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const response = await fetch(`${BASE_URL}/api/v1${path}`, { ...init, headers });

  if (response.status === 204) return undefined as T;

  const text = await response.text();
  const parsed: unknown = text ? JSON.parse(text) : null;

  if (!response.ok) {
    const body = (parsed as { error?: ApiErrorBody } | null)?.error;
    throw new ApiError(
      response.status,
      body ?? {
        code: "network_error",
        message: `Request failed with status ${response.status}.`,
        details: {},
        request_id: response.headers.get("X-Request-ID"),
      },
    );
  }
  return parsed as T;
}

export interface IncidentQuery {
  page?: number;
  pageSize?: number;
  status?: string;
  severity?: string;
  search?: string;
}

export const api = {
  login(email: string, password: string): Promise<TokenResponse> {
    return request<TokenResponse>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
  },

  me(): Promise<MeResponse> {
    return request<MeResponse>("/auth/me");
  },

  selectOrganization(organizationId: string): Promise<TokenResponse> {
    return request<TokenResponse>("/auth/organization", {
      method: "POST",
      body: JSON.stringify({ organization_id: organizationId }),
    });
  },

  listIncidents(query: IncidentQuery = {}): Promise<PageResponse<Incident>> {
    const params = new URLSearchParams();
    params.set("page", String(query.page ?? 1));
    params.set("page_size", String(query.pageSize ?? 25));
    if (query.status) params.set("status", query.status);
    if (query.severity) params.set("severity", query.severity);
    if (query.search) params.set("search", query.search);
    return request<PageResponse<Incident>>(`/incidents?${params.toString()}`);
  },

  incidentStatusCounts(): Promise<StatusCounts> {
    return request<StatusCounts>("/incidents/stats/status-counts");
  },

  getIncident(id: string): Promise<IncidentDetail> {
    return request<IncidentDetail>(`/incidents/${id}`);
  },

  listApprovals(status?: string): Promise<Approval[]> {
    const query = status ? `?status=${status}` : "";
    return request<Approval[]>(`/approvals${query}`);
  },

  requestApprovals(incidentId: string): Promise<Approval[]> {
    return request<Approval[]>(`/incidents/${incidentId}/approvals`, { method: "POST" });
  },

  approve(approvalId: string, reason?: string): Promise<Approval> {
    return request<Approval>(`/approvals/${approvalId}/approve`, {
      method: "POST",
      body: JSON.stringify({ reason: reason ?? null }),
    });
  },

  reject(approvalId: string, reason?: string): Promise<Approval> {
    return request<Approval>(`/approvals/${approvalId}/reject`, {
      method: "POST",
      body: JSON.stringify({ reason: reason ?? null }),
    });
  },

  execute(approvalId: string): Promise<ExecutionResult> {
    return request<ExecutionResult>(`/approvals/${approvalId}/execute`, { method: "POST" });
  },

  investigate(incidentId: string): Promise<unknown> {
    return request<unknown>(`/incidents/${incidentId}/investigate`, { method: "POST" });
  },
};
