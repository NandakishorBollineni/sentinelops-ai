# SentinelOps AI

Autonomous cloud incident investigation and remediation. When a service breaks, the
platform takes the alert, gathers telemetry, ranks root-cause hypotheses with evidence,
proposes a remediation plan, waits for a human to approve anything risky, executes the
approved action, and only marks the incident resolved after verification passes.

This repository is at **Phase 7 of 9**. The incident loop closes end to end and the workspace UI reads it. It runs today, with real tests, and it does not
pretend to do more than it does.

## What is built and working right now

| Area | State |
| --- | --- |
| Monorepo structure, docs, decision records | Built |
| FastAPI backend, versioned REST API, OpenAPI docs | Built |
| PostgreSQL-ready SQLAlchemy models + Alembic migration | Built, migration applied to SQLite |
| JWT auth (register, login, org switch), bcrypt hashing | Built |
| Organization tenant isolation at the repository layer | Built, tested |
| Incident intake, lifecycle state machine, append-only timeline | Built, tested |
| Audit trail on every write, request correlation ids, JSON logs | Built |
| Health and readiness probes, pagination, error envelope | Built |
| Mock infrastructure provider + typed AWS stub behind one interface | Built |
| React + TypeScript + Vite + Tailwind frontend: login, org select, incidents list | Built |
| LangGraph investigation graph, nine typed agents, budgets, deterministic fake model | Built, tested |
| Pytest suite (auth, tenancy, lifecycle, ingestion, scenarios, agents, knowledge, approvals, provider, logging) | 131 tests passing |
| Alert ingestion: CloudWatch + Prometheus + generic webhooks, HMAC auth, dedup, correlation, severity | Built, tested |
| Ten synthetic incident scenarios with expected root cause, evidence and verification criteria | Built, tested |
| Knowledge base: chunking, embeddings, cosine search, citations, untrusted-content tests | Built, tested |
| Approval engine: risk classes, expiry, idempotency, role-gated decisions | Built, tested |
| Sandbox execution through the provider, then verification against criteria | Built, tested (mock provider) |
| Incident workspace UI: hypotheses with confidence and scoring, evidence, plan, approval, verification, timeline | Built |
| Real AWS reads and writes, approval-centre page, Copilot, evaluation, Docker, deploy | Not built yet (Phases 3b, 8-9) |

The incidents list in the UI is genuinely empty for a new organization. That is correct:
nothing in this phase creates incidents automatically. You open one through the API.

## Repository layout

```
sentinelops-ai/
  backend/
    app/
      api/v1/routes/       HTTP layer: health, auth, organizations, services, incidents, audit
      core/                settings, error hierarchy, pagination, request context
      db/                  engine/session, portable column types (pgvector-ready)
      models/              SQLAlchemy models
      schemas/             Pydantic request/response models
      repositories/        all SQL lives here; tenant scoping is enforced here
      services/            units of work: auth, incident lifecycle
      security/            password hashing, JWT, role checks
      observability/       JSON logging with redaction, request middleware
      integrations/        infrastructure provider interface + mock + AWS stub
    migrations/            Alembic environment and versions
    tests/                 pytest suite
  frontend/
    src/
      components/  hooks/  layouts/  pages/  services/  types/
  docs/
    architecture/          overview, lifecycle, agent graph, approvals, data model, decisions, roadmap
    security/              threat model
    api/                   API guide
  scripts/                 local dev and smoke-test scripts
```

## Run it locally

### Prerequisites
Python 3.11+ (3.12 recommended), Node 20+, and either PostgreSQL 14+ or nothing at all
(SQLite is the default and needs no server).

### Linux / macOS

```bash
cd sentinelops-ai
python3 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt

cd backend
cp ../.env.example .env            # then edit SENTINELOPS_JWT_SECRET
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

In a second terminal:

```bash
cd sentinelops-ai/frontend
npm install
npm run dev                        # http://localhost:5173
```

### Windows PowerShell

```powershell
cd sentinelops-ai
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt

cd backend
Copy-Item ..\.env.example .env
# generate a secret and put it in .env as SENTINELOPS_JWT_SECRET
python -c "import secrets; print(secrets.token_urlsafe(48))"
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

```powershell
cd sentinelops-ai\frontend
npm install
npm run dev
```

If PowerShell refuses to run the activate script:
`Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`.

### Using PostgreSQL instead of SQLite

```bash
pip install "psycopg[binary]"
createdb sentinelops
export SENTINELOPS_DATABASE_URL="postgresql+psycopg://localhost:5432/sentinelops"
alembic upgrade head
```

Nothing else changes: the models are dialect-neutral, and the one Postgres-only feature
(pgvector embeddings) is behind a column type that degrades to TEXT until the extension
is installed in Phase 5.

## Create an account and open an incident

```bash
API=http://127.0.0.1:8000/api/v1

TOKEN=$(curl -s -X POST $API/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email":"you@company.com","full_name":"You","password":"Sentinel2026","organization_name":"Acme SRE"}' \
  | jq -r .access_token)

curl -s -X POST $API/incidents \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"title":"Checkout API returning HTTP 500s","severity":"sev2","source":"prometheus"}' | jq

curl -s -X POST $API/incidents/<id>/transitions \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"to_status":"triaging"}' | jq
```

Then sign in at http://localhost:5173 with that email and password.

`scripts/smoke.sh` does all of the above plus a full lifecycle walk and prints the
result, so you can confirm a fresh checkout works end to end.

## Tests

```bash
cd backend
pytest                 # 131 passed
```

The suite runs against a real SQLite database file (not mocks) with bcrypt at cost 4.
It covers registration and login, token forgery and expiry, role checks, cross-tenant
reads and writes returning 404, the full incident lifecycle including illegal
transitions, pagination, audit records, the provider contract and log redaction.

## Documentation

- `docs/architecture/overview.md` - how the pieces fit, what exists, what is planned
- `docs/architecture/incident-lifecycle.md` - the state machine and why it is shaped that way
- `docs/architecture/ingestion.md` - webhook auth, dedup, correlation, severity, scenarios
- `docs/architecture/knowledge-base.md` - retrieval, citations, untrusted content
- `docs/architecture/approvals-and-verification.md` - risk classes, execution, verification
- `docs/architecture/agent-graph.md` - the nine agents, graph state, routing, and the deployment/root-cause boundary
- `docs/architecture/approval-flow.md` - risk classes and the approval record (Phase 6 design)
- `docs/architecture/data-model.md` - tables that exist now, tables still to come
- `docs/architecture/decisions.md` - the decisions worth arguing about, and the alternatives
- `docs/architecture/roadmap.md` - Phases 3-9 in order, with entry and exit criteria
- `docs/security/threat-model.md` - assets, threats, controls, and known gaps
- `docs/api/README.md` - endpoints, auth flow, error format, pagination

## Status discipline

Every claim in this README was produced by running the code in this repository. Where
something is designed but not implemented it says so. Where a number is reported (test
counts, timings), it came from an actual run. No incident is ever marked resolved without
verification, no telemetry is invented, and the mock provider labels every value it
returns as synthetic.
