# Human-in-the-loop approval (Phase 6 design)

Status: **designed, not built.** The risk classes and the record shape are fixed here so
the remediation work in Phase 6 has a contract to implement and the threat model has
something concrete to reason about.

## 1. Risk classes

| Class | Examples | Who can approve | Default |
| --- | --- | --- | --- |
| LOW | read-only inspection, diagnostics, fetching logs, describing resources | nobody needed - auto-approved, still audited | allowed |
| MEDIUM | reversible operations on explicitly registered sandbox resources (restart a test service, scale a test deployment 2 -> 3) | responder | requires approval |
| HIGH | production restarts, scaling, deployments, config changes | admin | requires approval |
| CRITICAL | destructive or irreversible actions, resource deletion, IAM/security policy changes | owner, and only when the organization has explicitly enabled critical actions | blocked by default |

Production write access is **disabled by default** at three levels: the provider returns
`ProviderNotConfiguredError` for writes until configured, the approval engine refuses
HIGH/CRITICAL without an approver role, and the action executor refuses any action whose
approval row is missing, expired, rejected or already used.

## 2. The approval record

```
approval_requests
  id                     uuid
  organization_id        uuid  (FK, not null)
  incident_id            uuid  (FK, not null)
  remediation_action_id  uuid  (FK, not null)
  risk_class             enum(low, medium, high, critical)
  action_summary         text          -- what will happen, in one sentence
  action_payload         jsonb         -- exact parameters that will be executed
  blast_radius           jsonb         -- resources affected, environments touched
  rollback_plan          text          -- required for high and critical
  requested_by_agent     text
  status                 enum(pending, approved, rejected, expired, executed, failed)
  approver_user_id       uuid | null
  decision_reason        text | null
  decided_at             timestamptz | null
  expires_at             timestamptz   -- default 30 min for HIGH, 10 min for CRITICAL
  idempotency_key        text unique   -- one execution per approval, ever
  created_at             timestamptz
```

Invariants:

1. The approver must hold the role the risk class requires, checked at decision time, not
   at request time.
2. An approval expires. An expired approval can never be executed; the action must be
   re-requested, which produces a new row and a new audit entry.
3. The executor takes the **idempotency key** from the approval row, so a retried request
   cannot double-execute. The key is unique in the database.
4. The executor re-reads the approval inside the same transaction that records the
   execution, so a status change racing with execution cannot slip through.
5. Rejection is final for that action; a new plan is a new request.
6. Every request, decision and execution writes an `audit_logs` row with the actor and the
   request id.

## 3. Flow

```mermaid
sequenceDiagram
    participant P as Remediation planner
    participant E as Approval engine
    participant H as Human (responder/admin/owner)
    participant X as Executor
    participant V as Verification

    P->>E: propose(action, payload, risk_class, rollback_plan)
    E->>E: classify (code, not model) + check org policy
    alt risk LOW
        E->>X: execute (audited, no approval needed)
    else risk >= MEDIUM
        E->>H: approval request (summary, blast radius, expiry)
        H->>E: approve or reject (+ reason)
        E->>E: re-check approver role, expiry, idempotency key
        E->>X: execute
    end
    X-->>E: result + execution log
    E->>V: verify against explicit criteria
    V-->>E: recovered / not recovered + evidence
    E->>E: resolve only if verification passed
```

## 4. What the Phase 2 foundation already provides

- `incident_state_machine` has `remediation_proposed -> awaiting_approval -> executing ->
  verifying -> resolved`, so the flow has somewhere to live and cannot be short-circuited.
- The audit table already records actor, action, resource, request id and JSON context.
- Roles are ordered (`viewer < responder < admin < owner`), so "who can approve" is a
  single comparison rather than a new permission system.
- The provider interface separates read methods from the two write methods, so "no write
  without approval" is a structural property of the tool layer rather than a convention.
