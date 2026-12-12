# Architecture overview

Status: **Phase 2 of 9**. This document describes the target architecture and marks
exactly which parts exist in code today.

## 1. Shape of the system

```mermaid
flowchart LR
    subgraph clients
        UI["React SPA<br/>login · org select · incidents"]
        ALERT["Alert sources<br/>CloudWatch · Prometheus · curl"]
    end

    subgraph api["FastAPI (backend/app)"]
        MW["RequestContextMiddleware<br/>correlation id + access log"]
        ROUTES["api/v1/routes<br/>thin HTTP layer"]
        DEPS["api/deps.py<br/>auth chain + repositories"]
        SVC["services<br/>units of work"]
        REPO["repositories<br/>all SQL + tenant filter"]
        SM["incident_state_machine"]
    end

    subgraph data
        DB[("PostgreSQL<br/>SQLite locally")]
    end

    subgraph integrations
        FACTORY["provider factory"]
        MOCK["Mock provider<br/>(synthetic)"]
        AWS["AWS provider<br/>(stub, Phase 3)"]
    end

    UI -->|"JWT bearer"| MW --> ROUTES --> DEPS --> SVC --> REPO --> DB
    SVC --> SM
    ALERT --> ROUTES
    SVC -.->|"Phase 4+"| FACTORY --> MOCK
    FACTORY --> AWS
```

Solid arrows are implemented. Dotted arrows are the seams the later phases plug into.

## 2. Layering rules

The backend is layered, and the rules are mechanical rather than stylistic:

1. **Routes** parse input, call one service, and return a schema. No SQL, no business
   rules, no commits.
2. **Services** own a unit of work. They enforce invariants (the state machine, tenant
   membership of referenced rows) and they are the only place that calls `commit()`.
   One request produces one transaction, so an incident row, its timeline event and its
   audit record cannot partially land.
3. **Repositories** own SQL. Every tenant-scoped repository refuses to be constructed
   without an organization id and filters every statement by it. This is the single
   place tenant isolation can break, which is why it is one class hierarchy and not
   sprinkled through endpoints.
4. **Models** are persistence only. No business logic, no HTTP awareness.
5. **Schemas** (Pydantic) are the wire contract, separate from the models so a database
   change never silently changes the API.

## 3. Request path for a tenant request

```mermaid
sequenceDiagram
    participant C as Client
    participant M as Middleware
    participant D as deps.get_principal
    participant S as Service
    participant R as Repository
    participant DB as Database

    C->>M: GET /api/v1/incidents (Bearer ...)
    M->>M: assign/validate X-Request-ID, start timer
    M->>D: forward
    D->>D: decode JWT (signature, exp, typ)
    D->>DB: load user (active?) and membership for token org
    Note over D: missing membership = 403 even if token is valid
    D->>S: Principal(user, org, role)
    S->>R: IncidentRepository(session, org_id)
    R->>DB: SELECT ... WHERE organization_id = :org
    DB-->>R: rows
    R-->>S: rows + total
    S-->>M: response model
    M->>M: log {method, path, status, duration_ms, request_id}
    M-->>C: 200 + X-Request-ID
```

Two independent guarantees on tenancy: the token carries the organization, and the
membership row is re-checked in the database on every request. A revoked membership
stops working immediately rather than when the token expires (test:
`test_removed_membership_stops_working_before_token_expires`).

## 4. Failure handling

One envelope for every error, shaped by `app/core/exceptions.py`:

```json
{"error": {"code": "invalid_transition", "message": "...", "details": {"allowed": ["..."]}, "request_id": "..."}}
```

- Domain errors are typed classes (`NotFoundError`, `ConflictError`, `PermissionDeniedError`,
  `ProviderNotConfiguredError`, ...) with their own status code.
- Request validation errors are reshaped into the same envelope, and never echo the raw
  body back, because the body may contain a password.
- Unhandled exceptions are logged with a traceback and returned as a generic 500 with the
  request id. Nothing internal leaks to the caller.
- A row in another tenant returns **404, not 403**: a 403 would confirm the id exists.

## 5. Observability

- JSON logs, one line per event, with `service`, `environment`, `request_id`, and
  structured `extra` fields.
- Redaction happens in the formatter, not at call sites, so a secret cannot leak by being
  passed somewhere new. Keys (`password`, `token`, `authorization`, `api_key`, ...) are
  replaced, and `key=value` patterns inside message strings are scrubbed too.
- `X-Request-ID` is accepted from an upstream gateway but validated first (8-128 chars of
  `[A-Za-z0-9._:-]`); anything else is replaced. It is echoed on the response and stored
  on every audit row, which is how an API call, its log lines and its audit record are
  tied together.
- Health: `/health/live` touches nothing (a process check), `/health/ready` checks the
  database and reports the provider, returning 503 only when the database is down.

## 6. Infrastructure provider seam

`app/integrations/infrastructure/base.py` defines the contract:
`describe_service`, `query_metrics`, `query_logs`, `list_deployments`, plus two write
operations (`restart_service`, `scale_service`) that only the approval engine may call.

- `MockInfrastructureProvider` is deterministic: every value is a pure function of
  (seed, resource ref, metric, minute bucket), so the same scenario produces the same
  numbers on every run. That is what makes investigation testable. Every read carries
  `DataProvenance(synthetic=True)`.
- `AwsInfrastructureProvider` raises `ProviderNotConfiguredError` (HTTP 503) from every
  method and documents the IAM permission each will need. It fails loudly instead of
  returning empty lists that an agent could read as "no problem found".
- Selection is one setting: `SENTINELOPS_INFRASTRUCTURE_PROVIDER=mock|aws`.

## 7. What exists now, precisely

Implemented: everything in sections 2-6 above, plus incident intake, lifecycle,
timeline, audit, pagination, and the three frontend screens.

Not implemented, and not claimed: alert webhook parsers, the LangGraph orchestrator and
its nine agents, RAG, remediation execution, the approval engine, Redis/Celery, Docker
images, CI, and deployment. Those are Phases 3-9 in `roadmap.md`.
