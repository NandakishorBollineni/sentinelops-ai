# Data model

Status: the seven tables below exist and are created by a single Alembic migration
(`backend/migrations/versions/*_phase_2_foundation_schema.py`). The remaining tables from
the product spec are listed in section 4 as planned.

## 1. Entity relationships (implemented)

```mermaid
erDiagram
    organizations ||--o{ organization_members : has
    users ||--o{ organization_members : belongs_to
    organizations ||--o{ services : owns
    organizations ||--o{ incidents : owns
    organizations ||--o{ incident_events : owns
    organizations ||--o{ audit_logs : owns
    services ||--o{ incidents : affected
    incidents ||--o{ incident_events : timeline
    users ||--o{ incidents : created
    users ||--o{ audit_logs : acted
```

## 2. Tables

### organizations
| Column | Type | Notes |
| --- | --- | --- |
| id | uuid | PK |
| name | varchar(200) | |
| slug | varchar(80) | unique, generated from the name, `-2`, `-3` on collision |
| created_at, updated_at | timestamptz | |

### users
| Column | Type | Notes |
| --- | --- | --- |
| id | uuid | PK |
| email | varchar(320) | unique, stored lower-cased |
| full_name | varchar(200) | |
| hashed_password | varchar(255) | bcrypt, cost from settings |
| is_active | boolean | |
| is_platform_admin | boolean | reserved for the operator console |
| last_login_at | timestamptz | |
| created_at, updated_at | timestamptz | |

Users are global; access to data is granted per organization. There is no `organization_id`
on a user, deliberately: one person can belong to several tenants.

### organization_members
| Column | Type | Notes |
| --- | --- | --- |
| id | uuid | PK |
| organization_id | uuid | FK organizations, CASCADE |
| user_id | uuid | FK users, CASCADE |
| role | enum | owner, admin, responder, viewer (stored as varchar + check constraint) |
| created_at, updated_at | timestamptz | |
| | | unique (organization_id, user_id) |

### services
| Column | Type | Notes |
| --- | --- | --- |
| id | uuid | PK |
| organization_id | uuid | FK organizations, CASCADE |
| name | varchar(160) | unique per organization |
| environment | varchar(40) | default `production` |
| owner_team | varchar(160) | nullable |
| tier | enum | critical, high, medium, low |
| health | enum | unknown, healthy, degraded, down |
| provider | varchar(32) | `mock` or `aws` |
| provider_ref | varchar(255) | the id the provider understands (instance id, Lambda name) |
| created_at, updated_at | timestamptz | |

### incidents
| Column | Type | Notes |
| --- | --- | --- |
| id | uuid | PK |
| organization_id | uuid | FK organizations, CASCADE |
| sequence_number | integer | per-organization counter |
| reference | varchar(32) | `INC-000001`, unique per organization |
| title | varchar(300) | |
| description | text | nullable |
| severity | enum | sev1..sev4 |
| status | enum | the twelve lifecycle states |
| source | enum | api, manual, cloudwatch, prometheus, webhook |
| service_id | uuid | FK services, SET NULL |
| detected_at | timestamptz | |
| acknowledged_at | timestamptz | set on first move out of `detected` |
| resolved_at | timestamptz | set on `resolved`, cleared on `reopened` |
| created_by_user_id | uuid | FK users, SET NULL |
| labels | json | bounded key/value metadata |
| created_at, updated_at | timestamptz | |

Indexes: `(organization_id, status, created_at)`, `(organization_id, severity, created_at)`,
`organization_id`, `service_id`. Unique: `(organization_id, reference)`,
`(organization_id, sequence_number)`.

### incident_events
| Column | Type | Notes |
| --- | --- | --- |
| id | uuid | PK |
| organization_id | uuid | FK organizations, CASCADE |
| incident_id | uuid | FK incidents, CASCADE |
| event_type | enum | incident.created, incident.status_changed, incident.severity_changed, incident.note_added, incident.assigned |
| from_status, to_status | enum | nullable |
| actor_type | enum | user, system, agent |
| actor_user_id | uuid | FK users, SET NULL |
| message | text | nullable |
| payload | json | structured detail |
| created_at | timestamptz | |

Append-only. Written in the same transaction as the change it records.

### audit_logs
| Column | Type | Notes |
| --- | --- | --- |
| id | uuid | PK |
| organization_id | uuid | FK organizations, SET NULL - nullable for pre-tenant events |
| actor_user_id | uuid | FK users, SET NULL |
| actor_type | varchar(16) | `user`, `agent`, `system` |
| action | varchar(80) | e.g. `incident.status_changed` |
| resource_type, resource_id | varchar | |
| outcome | varchar(16) | success / failure |
| request_id | varchar(128) | joins the row to the API log line |
| ip_address, user_agent | | from the request |
| context | json | structured detail (from/to status, reference, ...) |
| created_at | timestamptz | |

Append-only by construction: the repository exposes `record`, `page` and `recent`, and no
update or delete. Pre-tenant events (a failed login with an unknown email) are written with
`organization_id = NULL` and are invisible to every tenant's audit view.

## 3. Cross-cutting decisions

- **UUID primary keys** (`sa.Uuid`) rather than integers: safe to expose in URLs, no
  cross-tenant id enumeration, no sequence contention on insert.
- **`UTCDateTime`** (`app/db/types.py`): stores UTC, always returns a timezone-aware
  datetime. SQLite returns naive datetimes otherwise, which a browser then reads as local
  time - a five-hour display error in a product about timestamps. There is a test for it.
- **Enums as VARCHAR + check constraint** (`native_enum=False`): adding a lifecycle state
  is a normal migration instead of a Postgres enum surgery inside a transaction.
- **JSON columns** for `labels`, `payload`, `context`: shapes that differ per event type
  and are never queried by field in this phase. Anything that needs querying gets a column.
- **Tenant isolation** is a column plus a foreign key plus a repository that refuses to run
  unscoped. There is no row-level security in the database yet (see the threat model).

## 4. Planned tables (Phases 3-6)

`projects`, `environments`, `service_dependencies`, `integrations`, `incident_evidence`,
`agent_executions`, `agent_messages`, `root_cause_hypotheses`, `remediation_plans`,
`remediation_actions`, `approval_requests`, `execution_logs`, `runbooks`,
`knowledge_documents`, `document_chunks` (with `embedding vector(1536)` via
`EmbeddingVector`), `notification_events`, plus `conversations` and `copilot_messages` for
the Copilot module.

They are not created now on purpose: an empty table with no writer is not progress, and a
schema invented before the agents exist is a schema that has to be rewritten.
