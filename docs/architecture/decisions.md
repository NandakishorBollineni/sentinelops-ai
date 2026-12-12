# Decision records

Short, dated, and honest about trade-offs. Each one names the alternative that was
rejected, because that is the part that gets forgotten.

## ADR-001 - SQLite is the local fallback, Postgres is the target
**Decision.** Models and migrations are dialect-neutral; `SENTINELOPS_DATABASE_URL` selects
the database. Local development and the test suite run on SQLite.
**Why.** The build environment for this phase had no Postgres server, and a project that
cannot be run by the person reviewing it is not verifiable. SQLite makes `pytest` a single
command with no services.
**Cost.** Row-level locking, `FOR UPDATE`, advisory locks and native JSONB are unavailable
locally, so anything relying on them cannot be tested there. Concurrency-sensitive code
(the per-org incident numbering) is written to be correct under a unique constraint and a
retry rather than a lock, so it behaves the same on both.
**Rejected.** Requiring Docker just to run tests.

## ADR-002 - Tenant isolation at the repository layer, not in each endpoint
**Decision.** A tenant-scoped repository cannot be constructed without an `organization_id`,
and every statement it builds is filtered by it. Routes never write SQL.
**Why.** Isolation bugs come from the one query someone forgot. Concentrating queries in one
class hierarchy turns "did every endpoint remember the filter?" into "is this class
correct?", and a test asserts the constructor refuses to run unscoped.
**Cost.** Less freedom to write ad-hoc queries in a route; a genuinely cross-tenant query
(platform admin console) needs a separate, explicitly unscoped repository.

## ADR-003 - The active organization lives in the JWT
**Decision.** The token carries `org` and `role`; switching organizations mints a new token.
**Why.** A tenant id in a header or query parameter is client-controlled, and every endpoint
would have to validate it. In the token it is signed, and the API still re-checks membership
in the database on every request, so a revoked membership stops working immediately.
**Cost.** A role change needs a token refresh (or the next request's membership check picks
it up - the role is read from the membership row, not from the token, so this is already
handled).

## ADR-004 - The state machine is data
**Decision.** `TRANSITIONS: dict[status, frozenset[status]]` in one module.
**Why.** The API, the tests and (from Phase 4) the agents all read the same table. A test
asserts every state is reachable and that `resolved` is reachable only through verification.
**Cost.** Nothing; a table is easier to change than `if` chains.

## ADR-005 - Sync SQLAlchemy, not async
**Decision.** Synchronous sessions; FastAPI runs them in its threadpool.
**Why.** Phase 2 is CRUD with short transactions; async adds session-per-task hazards for no
measurable gain. The one place async genuinely helps - many concurrent outbound provider
calls inside an investigation - is the agent layer, and that can use its own async client
without rewriting the persistence layer.
**Revisit when.** Provider fan-out or streaming Copilot responses make thread pool
saturation real. The repository interface is the seam.

## ADR-006 - bcrypt for passwords, cost from configuration
**Decision.** `bcrypt` directly, cost 12 in production, 4 in tests.
**Why.** Passlib's bcrypt backend is unmaintained against bcrypt 4.x and emits warnings;
calling the library directly is ten lines and has no supply-chain surprise. Passwords longer
than 72 bytes are rejected rather than silently truncated, which is what bcrypt does.
**Cost.** No automatic hash migration helper; `needs_rehash()` exists and is not yet wired
into login.

## ADR-007 - One error envelope, typed domain errors
**Decision.** `AppError` subclasses carry status + code; handlers produce
`{"error": {code, message, details, request_id}}`.
**Why.** A frontend that has to parse three shapes will parse one of them wrong. The
`request_id` in the body is what lets a user quote something actionable in a support ticket.

## ADR-008 - 404 for another tenant's row, never 403
**Decision.** Cross-tenant reads and writes return 404.
**Why.** 403 confirms the id exists in the system, which is an enumeration oracle. The
isolation tests assert 404 explicitly so a future refactor cannot quietly change it.

## ADR-009 - Mock provider is deterministic, not random
**Decision.** Values are a pure function of (seed, resource ref, metric, minute bucket).
**Why.** Investigation quality is only measurable if the same scenario produces the same
evidence. Random mock data makes agent evaluation meaningless.
**Cost.** Mock data looks less "real" in a demo; the trade is reproducibility.

## ADR-010 - Pagination is offset-based and bounded
**Decision.** `page` / `page_size` (max 100) with a `{items, total, page, page_size, pages}`
envelope.
**Why.** Incident lists are newest-first and shallow. Bounded page size stops a client from
asking for a million rows.
**Revisit when.** Incident volume per tenant makes offsets expensive; the envelope is
designed so keyset paging can replace the implementation without changing callers.
