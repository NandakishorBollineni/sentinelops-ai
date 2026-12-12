# Incident lifecycle

The lifecycle is the spine of the product: every later phase (agents, approvals,
remediation, verification) is a transition in this graph, and the graph is enforced in
code today.

## 1. States

| State | Meaning |
| --- | --- |
| `detected` | Alert accepted and stored. Nothing has looked at it yet. |
| `triaging` | Severity, urgency and affected resources are being decided. |
| `investigating` | Telemetry collection and evidence gathering in progress. |
| `root_cause_identified` | One hypothesis ranks above the alternatives, with evidence behind it. |
| `remediation_proposed` | A plan exists and has been risk-classified. |
| `awaiting_approval` | Waiting on a human with the right role to approve or reject. |
| `executing` | An approved action is running. |
| `verifying` | Post-action telemetry is being checked before any claim of recovery. |
| `resolved` | Verification passed. |
| `escalated` | Handed to a human out of band (page, war room, vendor). |
| `failed` | Investigation or remediation failed and is not being retried automatically. |
| `reopened` | A resolved or failed incident is live again. |

## 2. Transition graph

```mermaid
stateDiagram-v2
    [*] --> detected
    detected --> triaging
    detected --> escalated
    detected --> failed
    triaging --> investigating
    triaging --> escalated
    triaging --> failed
    investigating --> root_cause_identified
    investigating --> triaging
    investigating --> escalated
    investigating --> failed
    root_cause_identified --> remediation_proposed
    root_cause_identified --> investigating
    root_cause_identified --> escalated
    root_cause_identified --> failed
    remediation_proposed --> awaiting_approval
    remediation_proposed --> escalated
    remediation_proposed --> failed
    awaiting_approval --> executing
    awaiting_approval --> remediation_proposed
    awaiting_approval --> escalated
    awaiting_approval --> failed
    executing --> verifying
    executing --> escalated
    executing --> failed
    verifying --> resolved
    verifying --> investigating
    verifying --> escalated
    verifying --> failed
    resolved --> reopened
    escalated --> triaging
    escalated --> investigating
    escalated --> resolved
    escalated --> failed
    failed --> reopened
    reopened --> triaging
    reopened --> investigating
    reopened --> escalated
    reopened --> failed
    resolved --> [*]
```

The table lives in `backend/app/services/incident_state_machine.py` as data, not as a
chain of `if` statements. The API, the future agents and the tests all read the same
table, so a bug in an agent cannot invent a path from `detected` straight to `resolved`.

## 3. Invariants the code enforces

1. **No skipping verification.** `resolved` is reachable only from `verifying` (or from
   `escalated`, where a human has taken responsibility). This is the product's central
   promise: no incident is closed on hope.
2. **No self-transitions.** `detected -> detected` is a 409, not a silent no-op, because
   a client looping on the same status is a bug worth surfacing.
3. **Verification can fail.** `verifying -> investigating` is allowed; `verifying` cannot
   jump to `resolved` without the check running.
4. **Reopening clears the resolution.** `resolved_at` is set on entering `resolved` and
   nulled on `reopened`, so a reopened incident never carries a stale resolution time.
5. **Acknowledgment is recorded once.** `acknowledged_at` is stamped the first time an
   incident leaves `detected` and is not overwritten later.
6. **Every change is append-only history.** A status change writes an `incident_events`
   row in the same transaction as the update, so an incident can never show a status with
   no history behind it.
7. **Every change is audited.** An `audit_logs` row records actor, action, resource,
   request id and the from/to statuses.

## 4. Enforcement points

| Layer | What it enforces |
| --- | --- |
| `incident_state_machine.assert_transition` | The transition exists and is not a self-transition (409 `invalid_transition`, with the allowed set in `details`) |
| `IncidentService.transition` | Resolved-without-verification guard, timestamps, timeline event, audit row, single commit |
| `IncidentRepository` | Tenant scope on every read and write; per-org sequence numbers |
| API | Role: reads need `viewer`, transitions and notes need `responder` |
| Database | Unique `(organization_id, sequence_number)` and `(organization_id, reference)`; FKs to org, service, user |

## 5. Incident references

Each organization gets its own monotonic numbering: `INC-000001`, `INC-000002`, ...
Two concurrent inserts can compute the same next number; the unique constraint rejects
the loser and the repository retries (up to 3 attempts). That is portable across SQLite
and Postgres without an advisory lock or a separate counter table, and the test suite
asserts numbering restarts per tenant.

## 6. What changes in later phases

- **Phase 3**: transitions become system-driven where they are deterministic. Ingestion
  creates `detected` incidents from webhooks; deduplication and correlation attach
  alerts to an existing incident instead of creating a new one.
- **Phase 4**: the orchestrator drives `triaging -> investigating ->
  root_cause_identified` and records an `agent_executions` row per step.
- **Phase 6**: `remediation_proposed -> awaiting_approval -> executing -> verifying ->
  resolved` is driven by the approval engine and the verification agent. A human still
  approves anything above LOW risk, and the state machine still refuses to resolve
  without verification.
