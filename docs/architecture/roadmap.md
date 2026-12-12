# Roadmap

Phase 1 and 2 are done. Each later phase lists its exit criteria, so "done" is a
statement about behaviour rather than about files existing.

## Phase 1 - Repository and architecture (done)
Exit criteria met: monorepo structure, architecture docs, decision records, threat model,
roadmap, and an environment inspection (no Postgres server available, so SQLite is the
local default).

## Phase 2 - Foundation (done)
Exit criteria met: FastAPI app with versioned routes; Pydantic schemas; SQLAlchemy models
for organizations, users, memberships, services, incidents, incident_events, audit_logs;
Alembic migration applied, downgraded and re-applied; JWT auth with bcrypt; tenant
isolation enforced in repositories; JSON logging with redaction and correlation ids;
centralized error handling; health and readiness; pagination; mock provider plus typed AWS
stub; React/TS/Vite/Tailwind frontend with login, organization selection and a live
incidents list; 67 passing tests.

## Phase 3a - Alert ingestion (done)
- Webhook receivers for CloudWatch (bare and SNS-wrapped), Prometheus Alertmanager and a
  generic REST shape, with HMAC signatures, timestamp replay protection and payload
  validation.
- Deduplication on `(source, provider_alert_id)` and on fingerprint within a window;
  correlation on service within a window; severity escalation on correlation.
- Deterministic severity tables with the deciding rule recorded per incident.
- Ten synthetic scenarios as validated data, served by the mock provider and exposed at
  `/scenarios`.
- Exit criteria met: a signed CloudWatch alarm creates exactly one incident, a repeated
  delivery is a duplicate, a different alert on the same service correlates and escalates,
  a recovery notification opens nothing, and another organization's secret is rejected.
  100 tests pass.

## Phase 3b - Real AWS reads (next, needs an AWS account)
- CloudWatch metrics and logs, EC2/Lambda describe, read-only IAM role, least privilege.
- Exit criteria: reads return real data in a test account, and the provider refuses loudly
  when credentials or permissions are missing.

## Phase 4 - Agent orchestration (done, with two gaps)
- LangGraph state graph over nine typed nodes, structured evidence with provenance,
  conditional routing, step budget with an early stop, MemorySaver checkpointing, per-step
  timings, model-call counting.
- Model abstraction with a deterministic fake, so nothing needs a paid API.
- The deployment/root-cause boundary is type-enforced (see agent-graph.md section 0).
- Exit criteria met: the graph runs all nine nodes over a scenario, every hypothesis cites
  collected evidence, an investigation with no service reference refuses to produce a root
  cause, and a budget-exhausted run stops and reports instead of guessing. 112 tests pass.
- **Gaps, honestly:** per-step traces are stored in the incident event payload, not yet in
  an `agent_executions` table; node-level retries with backoff and a real LangGraph
  checkpointer (Postgres-backed) land with Phase 6 when execution makes them matter.

## Phase 5 - Investigation intelligence (knowledge base done, RAG wiring pending)
- Log, metric, deployment and dependency analysis producing real evidence.
- RAG over runbooks and past incidents with pgvector, chunking, metadata filters and
  citations; retrieved content is treated as untrusted data.
- Done: documents, chunks, pgvector-ready embeddings, cosine search with citations,
  versioning, kind filters, and the untrusted-content tests. 9 tests.
- Pending: wiring retrieval into the root-cause agent, a reranker, and the relevance
  evaluation.

## Phase 6 - Remediation and approval (done)
- Risk classes with role requirements and per-class expiry, approval records, idempotent
  execution, execution logs, provider execution and verification against criteria.
- Exit criteria met: no action executes without an approved row; an expired or reused
  approval is refused (a real bug here was caught by the test); a failed verification
  returns the incident to investigating instead of resolving it. The full loop runs end to
  end against the mock provider and reaches `resolved` only through `verifying`.
- Pending: real provider writes (needs AWS), notification of pending approvals, and the
  runbook-command executor.

## Phase 7 - Frontend workflows (workspace done)
- Incident workspace (timeline, evidence, hypotheses, plan, approval, execution,
  verification), approval center, audit view, service map, knowledge base.
- Done: incident workspace reading the real API - hypotheses with confidence bars and the
  scoring note, evidence with kind/source/synthetic badges, remediation plan, approval
  panel with approve/reject/execute, verification state, full timeline, incident facts.
  Incidents list links into it.
- Pending: dedicated approval-centre page, audit view, service map, knowledge management.

## Phase 8 - Evaluation
- The ten-scenario benchmark, accuracy/false-claim/grounding/latency/cost metrics, and a
  report generated by the harness.
- Exit criteria: numbers published with the run that produced them, including the bad ones.

## Phase 9 - Production hardening (artefacts written, not yet executed)
- Dockerfiles, Compose (backend, frontend, Postgres, Redis, worker, Prometheus, Grafana),
  CI on GitHub Actions, rate limiting, secrets management, SBOM/dependency scanning,
  deployment and rollback docs, and an AWS reference architecture.
- Done: multi-stage backend Dockerfile (non-root, healthcheck), frontend Dockerfile + nginx
  SPA config with same-origin `/api` proxy, docker-compose with a pgvector Postgres and a
  one-shot migration service, GitHub Actions CI (tests + migrations against Postgres +
  frontend build + image builds), and `docs/deployment/README.md`.
- **Not executed:** no Docker daemon or Postgres server in the build environment, so the
  compose stack and the CI workflow have never run. YAML parses and the production config
  guard is verified (the app refuses to boot with the development secret), but the first
  real `docker compose up` is still a test.
- Exit criteria remain: the stack comes up from a clean checkout, CI is green on Postgres,
  and the smoke test passes against the deployed URL.

## Copilot module
Depends on Phase 4 (agents and tools) and Phase 5 (RAG). It reuses the same orchestrator and
tool registry rather than a parallel chatbot stack, streams responses, and cannot execute
anything that the approval engine has not authorised.
