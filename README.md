# SentinelOps AI

Autonomous cloud incident investigation and remediation. When a service breaks, the platform takes the alert, gathers telemetry, ranks root-cause hypotheses with evidence, proposes a remediation plan, waits for a human to approve anything risky, executes the approved action, and only marks the incident resolved after verification passes.

**Live demo:** https://sentinelops-mbnk.onrender.com (free hosting, so the first load after idle can take up to a minute)

The project is at phase 7 of 9: the incident loop closes end to end and the workspace UI reads it. Real AWS reads and writes, the approval-centre page, the Copilot and evaluation come later. Everything claimed below was produced by running the code.

## What is built and working

| Area | State |
| --- | --- |
| FastAPI backend, versioned REST API, OpenAPI docs | Built |
| PostgreSQL-ready models with migrations, SQLite default | Built |
| JWT auth (register, login, org switch), bcrypt hashing | Built |
| Organization tenant isolation at the repository layer | Built, tested |
| Incident intake, lifecycle state machine, append-only timeline | Built, tested |
| Audit trail on every write, request correlation ids, JSON logs | Built |
| Mock infrastructure provider and a typed AWS stub behind one interface | Built |
| React + TypeScript frontend: login, org select, incidents list, incident workspace | Built |
| LangGraph investigation graph, nine typed agents, budgets, deterministic fake model | Built, tested |
| Alert ingestion: CloudWatch, Prometheus and generic webhooks, HMAC auth, dedup, correlation, severity | Built, tested |
| Ten synthetic incident scenarios with expected root cause, evidence and verification criteria | Built, tested |
| Knowledge base: chunking, embeddings, cosine search, citations, untrusted-content tests | Built, tested |
| Approval engine: risk classes, expiry, idempotency, role-gated decisions | Built, tested |
| Sandbox execution through the provider, then verification against criteria | Built, tested against the mock provider |
| Real AWS reads and writes, approval centre, Copilot, evaluation, Docker deploy | Not built yet |

The test suite runs 131 tests across auth, tenancy, lifecycle, ingestion, scenarios, agents, knowledge, approvals, provider and logging.

## How an incident moves

```mermaid
flowchart LR
  A[Alert] --> I[Incident intake and correlation]
  I --> G[Investigation graph]
  G --> H[Hypotheses with evidence]
  H --> P[Remediation plan]
  P --> R{Risk class}
  R -->|Risky| AP[Human approval required]
  R -->|Safe| X[Sandbox execution]
  AP --> X
  X --> V[Verification against criteria]
  V -->|Passes| C[Resolved]
  V -->|Fails| G
```

Nothing is marked resolved until verification passes, and no risky action runs without an approval recorded against it.

## What it does not claim

- No real cloud account is touched in the current phase: the provider is a mock with a typed AWS stub behind the same interface.
- The incidents list is genuinely empty for a new organization, because nothing creates incidents automatically yet.
- The synthetic scenarios are test fixtures with known expected answers, not evidence of real-world detection accuracy.
- No production hardening claims: no load testing, no multi-region, no SLA.

## Screenshot

![The incidents list in the demo organization, with one resolved CloudWatch incident.](docs/incidents.png)

## Source and licence

This repository is the public overview of the project: description, live demo and licence. The source code is private.

All rights reserved. No permission is granted to copy, modify, distribute, sublicense or reuse the project or the material here without prior written permission. See [LICENSE](LICENSE).
