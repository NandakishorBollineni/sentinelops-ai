# Deployment

Target: a public demo URL, zero cost, no AWS account required. The mock infrastructure
provider and the deterministic model are what make that possible.

Status: **executed for real.** The service runs at <https://sentinelops-mbnk.onrender.com>
on Render's free Docker tier with Render's free Postgres, deployed from this repository's
`render.yaml`. The Dockerfile builds clean and all four migrations apply on Postgres. Four
faults that only appear in a container were found this way and are fixed in the code:
CORS origins arriving as a plain host (pydantic-settings JSON-decoded them before the
validator ran), a missing Postgres driver, a scenario catalog resolved from a source-tree
path the image does not have, and a hardcoded port instead of the host's `PORT`.

What is still unexercised: `docker compose up` locally (no daemon here), and the Vercel
frontend route in section 4 - this deployment serves the SPA from the API instead, so there
is one origin and no CORS.

## 1. What gets deployed

| Piece | Host | Free tier notes |
| --- | --- | --- |
| Database | Neon or Supabase (Postgres + pgvector) | 0.5 GB / 500 MB is far more than a demo needs |
| Backend | Render or Fly.io (Docker) | Render free web service sleeps after inactivity; first request is slow |
| Frontend | Vercel (static) | free, custom domain optional |
| Telemetry | the built-in mock provider | no AWS account, no cost |

## 2. Database

1. Create a project on Neon (or Supabase). Copy the connection string; it must look like
   `postgresql://user:password@host/db?sslmode=require`.
2. Enable pgvector: `CREATE EXTENSION IF NOT EXISTS vector;` (Neon: SQL editor. Supabase:
   Database > Extensions).
3. Use the SQLAlchemy form of the URL: `postgresql+psycopg://user:password@host/db?sslmode=require`.
4. Run the migrations once, from a machine with the repo:

```bash
cd backend
pip install "psycopg[binary]"
export SENTINELOPS_DATABASE_URL="postgresql+psycopg://..."
alembic upgrade head
alembic check          # must print "No new upgrade operations detected."
```

This is the step that has never been exercised on Postgres. If anything fails here, it will
be a dialect difference in a migration, and the fix belongs in the migration, not in a
manual `ALTER`.

## 3. Backend

Render: New > Web Service > Docker > this repo, root directory `backend`.

Environment:

```
SENTINELOPS_ENVIRONMENT=production
SENTINELOPS_DATABASE_URL=postgresql+psycopg://...
SENTINELOPS_JWT_SECRET=<openssl rand -hex 32>      # required; the app refuses to boot without it
SENTINELOPS_WEBHOOK_SECRET=<openssl rand -hex 32>
SENTINELOPS_CORS_ORIGINS=https://<your-vercel-app>.vercel.app
SENTINELOPS_INFRASTRUCTURE_PROVIDER=mock
SENTINELOPS_LOG_LEVEL=INFO
```

Health check path: `/api/v1/health/ready`. The Dockerfile also sets a `HEALTHCHECK`, so the
platform restarts a container whose database connection has died.

Do not run `alembic upgrade` in the start command: two replicas racing on migrations is how
a deploy corrupts a schema. Run it once, as step 2 or as a release job. The current
`backend/Dockerfile` does run it in the start command because the free tier is a single
replica; that is the one place this document and the image disagree, deliberately.

## 4. Frontend

Vercel: import the repo, root directory `frontend`, framework Vite, build `npm run build`,
output `dist`.

```
VITE_API_BASE_URL=https://<backend-host>
```

Then set the backend's `SENTINELOPS_CORS_ORIGINS` to the Vercel origin and redeploy the
backend. A CORS mismatch shows up as a preflight failure in the browser console, not as a
500, so check the network tab first.

Alternative: build the frontend Docker image and let nginx proxy `/api` to the backend
(`frontend/nginx.conf`). That gives a single origin and no CORS at all.

## 5. Seed the demo

A visitor should land on a real incident, not an empty list. After the migrations:

```bash
API=https://<backend-host>/api/v1
TOKEN=$(curl -s -X POST $API/auth/register -H 'Content-Type: application/json' \
  -d '{"email":"demo@example.com","full_name":"Demo","password":"<strong-password>","organization_name":"Acme SRE"}' \
  | jq -r .access_token)
SVC=$(curl -s -X POST $API/services -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"checkout-api","provider_ref":"i-checkout-01","tier":"critical"}' | jq -r .id)
curl -s -X POST $API/knowledge/documents -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d "$(jq -Rs '{slug:"high-cpu",title:"Runbook: high CPU",kind:"runbook",content:.}' data/runbooks/high-cpu.md)"
INC=$(curl -s -X POST $API/incidents -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d "{\"title\":\"High CPU checkout-api\",\"severity\":\"sev2\",\"source\":\"cloudwatch\",\"service_id\":\"$SVC\"}" | jq -r .id)
curl -s -X POST $API/incidents/$INC/investigate -H "Authorization: Bearer $TOKEN" > /dev/null
curl -s -X POST $API/incidents/$INC/approvals -H "Authorization: Bearer $TOKEN" > /dev/null
```

That leaves one incident in `awaiting_approval` with hypotheses, evidence and a plan, which
is the most interesting state to walk a visitor through: they can approve and execute it and
watch it reach `resolved` through verification.

## 6. Post-deploy checks

```bash
curl -fsS https://<backend>/api/v1/health/live   | jq -c .
curl -fsS https://<backend>/api/v1/health/ready  | jq -c '.checks'
```

- `database.status` must be `ok` and the dialect `postgresql`.
- Log in through the UI, open the seeded incident, approve, execute, and confirm the status
  reaches `resolved` with verification criteria listed.
- Confirm `X-Request-ID` appears on responses and in the JSON logs.

## 7. Rollback

- Backend: redeploy the previous image tag (Render keeps the last build).
- Database: `alembic downgrade -1` only if the migration is reversible; every migration here
  is written with a real `downgrade()`.
- Frontend: Vercel keeps every deployment; promote the previous one.

## 8. What is still missing before this is production

- Rate limiting and login lockout.
- Postgres row-level security for tenancy (currently repository-enforced only).
- Secrets in a managed secret store rather than host environment variables.
- Backups and a retention policy for audit rows.
- A real checkpointer and a worker for long investigations (currently in-process).
