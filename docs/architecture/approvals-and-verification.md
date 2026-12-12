# Approval engine, execution and verification (Phase 6, built)

The loop closes here: an investigation produces a plan, a human approves it, the action
runs against the provider, and the incident is resolved **only** if re-queried telemetry
passes the verification criteria.

## 1. Flow

```mermaid
sequenceDiagram
    participant A as Agent (graph)
    participant E as Approval engine
    participant H as Human
    participant P as Provider (mock)
    participant V as Verification

    A->>E: remediation plan on the incident event
    E->>E: risk-classify (code, not model), set expiry, idempotency key
    E->>H: pending approval (action, target, risk, rollback plan, expiry)
    H->>E: approve / reject (role checked against risk class)
    H->>E: execute
    E->>E: re-check status, expiry, one-execution-per-approval
    E->>P: scale_service / restart_service (idempotency key)
    P-->>E: accepted
    E->>V: re-query metrics + logs
    alt criteria pass
        V-->>E: recovered
        E->>E: executing -> verifying -> resolved
    else criteria fail
        V-->>E: not recovered
        E->>E: verifying -> investigating (never resolved)
    end
```

## 2. Risk classes and who may approve

| Risk | Example | Approver | Expiry |
| --- | --- | --- | --- |
| LOW | read-only inspection | none (skipped; nothing to execute) | - |
| MEDIUM | scale a service, restart a sandbox service | responder | 30 min |
| HIGH | roll back a production deployment | admin | 15 min |
| CRITICAL | destructive / irreversible | owner | 10 min |

The mapping lives in `app/services/approval_service.py`, so it applies whichever endpoint is
called. There is no route that executes without consulting it.

## 3. Invariants, each with a test

1. **Nothing executes without approval.** `execute` refuses any status other than
   `approved`.
2. **One approval, one execution.** `idempotency_key` is unique per organization; the
   provider receives it, and a second execute is a 409.
3. **Expiry applies after approval too.** A row approved at 12:00 and executed at 12:31 is
   refused. (This was a real bug found by the test: expiry was only checked while the row
   was still `pending`.)
4. **Rejection ends the attempt.** The incident moves to `failed` and the approval can
   never execute.
5. **Verification decides resolution.** Criteria are computed from re-queried telemetry;
   any failure returns the incident to `investigating`.
6. **Every step is audited.** `approval.requested`, `approval.approved|rejected`,
   `approval.executed`, plus the incident timeline and an `execution_logs` row.

## 4. What the mock provider does, honestly

A mock action has to have an effect or verification could never be exercised. When
`scale_service` succeeds, the mock marks that resource ref as remediated and thereafter
serves the scenario's **baseline** (steady) values instead of the ramp. That is a simulated
recovery, it is labelled synthetic in every response, and `MockInfrastructureProvider`
resets it per process. No real infrastructure is touched, and the verification logic that
reads it is the same code that would read CloudWatch.

## 5. Not built

- No real provider writes: the AWS stub still raises 503, so "production write access" is
  off by construction rather than by configuration.
- Approvals are not delivered anywhere (email/Slack notification of a pending approval is
  Phase 7/9). A human has to look at the queue.
- The executor handles the four actions the mock understands; runbook-command execution is
  not implemented.
