# API guide

Base path: `/api/v1`. Interactive docs: `/docs` (OpenAPI JSON at `/openapi.json`), enabled
outside production.

## Authentication

1. `POST /auth/register` creates a user, their first organization, and an `owner`
   membership in one transaction, and returns a token already scoped to that organization.
2. `POST /auth/login` returns a token scoped to the user's first organization (or unscoped
   if they belong to none) plus the token TTL.
3. `POST /auth/organization` exchanges the current token for one scoped to another
   organization the user belongs to. A non-member organization returns 404.
4. `GET /auth/me` returns the profile, all memberships, and the active organization.

Send the token as `Authorization: Bearer <token>`. Tokens are HS256 JWTs with
`sub` (user id), `org`, `role`, `typ`, `iat`, `exp`, `jti`.

```
POST /auth/register
{"email":"you@company.com","full_name":"You","password":"Sentinel2026","organization_name":"Acme SRE"}
-> 201 {"access_token":"...","token_type":"bearer","expires_in":3600,"organization_id":"...","role":"owner"}
```

Password rules: at least 10 characters, mixed case, at least one digit, at most 72 bytes.

## Endpoints

| Method | Path | Role | Purpose |
| --- | --- | --- | --- |
| GET | `/health/live` | none | Liveness; touches no dependency |
| GET | `/health/ready` | none | Readiness; checks database and provider (503 if the database is down) |
| POST | `/auth/register` | none | Create account + organization |
| POST | `/auth/login` | none | Email + password -> token |
| POST | `/auth/organization` | authenticated | Token scoped to another organization |
| GET | `/auth/me` | authenticated | Profile, memberships, active org |
| GET | `/organizations/current` | viewer | The active organization |
| GET | `/organizations/current/members` | admin | Members and roles |
| GET | `/services` | viewer | Paginated services |
| POST | `/services` | admin | Register a service |
| POST | `/incidents` | responder | Open an incident (`detected`) |
| GET | `/incidents` | viewer | Paginated list; filters `status`, `severity`, `service_id`, `search` |
| GET | `/incidents/{id}` | viewer | Detail + timeline + `allowed_transitions` |
| GET | `/incidents/{id}/events` | viewer | Append-only timeline |
| POST | `/incidents/{id}/transitions` | responder | Move to another lifecycle state |
| POST | `/incidents/{id}/notes` | responder | Add a note to the timeline |
| GET | `/incidents/stats/status-counts` | viewer | Counts by status for the active organization |
| GET | `/audit-logs` | admin | Tenant audit trail, optionally filtered by `action` |

Roles are ordered: `viewer < responder < admin < owner`. A route declares the minimum.

## Pagination

Every list endpoint takes `page` (>= 1) and `page_size` (1-100, default 25) and returns:

```json
{"items": [], "total": 0, "page": 1, "page_size": 25, "pages": 0}
```

## Errors

One envelope for everything:

```json
{"error": {"code": "invalid_transition", "message": "Cannot move an incident from resolved to triaging.",
           "details": {"from": "resolved", "to": "triaging", "allowed": ["reopened"]},
           "request_id": "6f1c1b9e..."}}
```

| Status | Code | When |
| --- | --- | --- |
| 400 | `organization_required` | Token has no organization; call `/auth/organization` first |
| 401 | `authentication_error` | Missing, malformed, expired or wrongly signed token |
| 403 | `permission_denied` | Role too low, or membership revoked |
| 404 | `not_found` | Missing - or belonging to another tenant (deliberately indistinguishable) |
| 409 | `conflict` / `invalid_transition` | Duplicate email or service name; illegal lifecycle move |
| 422 | `validation_error` | Payload failed validation; `details.fields` lists the problems |
| 429 | `rate_limited` | Reserved; rate limiting lands in Phase 9 |
| 500 | `internal_error` | Unhandled; the `request_id` identifies the log line with the traceback |
| 502/503 | `provider_error` / `provider_not_configured` | Infrastructure provider failure or the AWS stub |

## Lifecycle

`detected -> triaging -> investigating -> root_cause_identified -> remediation_proposed ->
awaiting_approval -> executing -> verifying -> resolved`, with `escalated`, `failed` and
`reopened` as escape hatches. `GET /incidents/{id}` returns `allowed_transitions` for the
current state, so a client never has to hard-code the graph. See
`docs/architecture/incident-lifecycle.md`.

## Request correlation

Every response carries `X-Request-ID`. A valid inbound `X-Request-ID` is reused; anything
malformed is replaced. The same id appears in the JSON logs and on the audit row for the
request, which is how a support report becomes a log query.

## Not in this phase

Alert webhook ingestion, investigation endpoints, approvals, remediation and the Copilot
conversation endpoints. They arrive with Phases 3-7 and will appear here with their own
contracts rather than as placeholders.
