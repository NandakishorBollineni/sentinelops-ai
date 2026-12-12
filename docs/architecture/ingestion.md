# Alert ingestion (Phase 3, built)

How an alert becomes an incident, and why each step is where it is.

## 1. Pipeline

```mermaid
flowchart LR
    SRC["CloudWatch SNS<br/>Prometheus Alertmanager<br/>generic JSON"] --> AUTH["HMAC verify<br/>per-org secret + timestamp"]
    AUTH --> PARSE["parse<br/>normalize to one alert"]
    PARSE -->|"not an alarm state"| REJ["recorded, no incident"]
    PARSE --> IDEM{"same (source, alert id)<br/>already received?"}
    IDEM -->|yes| DUP["duplicate"]
    IDEM -->|no| FINGER{"same fingerprint<br/>open incident within 15 min?"}
    FINGER -->|yes| DEDUP["attach as duplicate<br/>alert_count += 1"]
    FINGER -->|no| CORR{"open incident on<br/>the same service<br/>within 30 min?"}
    CORR -->|yes| CORRELATE["attach as correlated<br/>escalate severity if worse"]
    CORR -->|no| CREATE["open incident<br/>status = detected"]
```

Every branch writes an `alerts` row with its disposition, an `incident_events` row when it
touches an incident, and an audit row. One transaction per request.

## 2. Authentication

Webhooks are machine traffic, so there is no JWT. The request carries:

| Header | Meaning |
| --- | --- |
| `X-SentinelOps-Organization` | the organization slug |
| `X-SentinelOps-Timestamp` | unix seconds, signed |
| `X-SentinelOps-Signature` | `sha256=<hex HMAC>` over `"{timestamp}.{raw body}"` |

The secret is derived, not stored: `HMAC-SHA256(master_secret, "webhook:" + organization_id)`.
A leaked secret therefore exposes one tenant's ingestion endpoint, and rotating the master
secret rotates every organization at once. `GET /organizations/current/webhook-config`
(admin) returns the secret and a working curl example, because a secret nobody can find is a
secret nobody uses.

Rejected with 401: missing headers, a bad signature, a timestamp outside ±300s (replay), or
an unknown organization. "Unknown organization" and "wrong secret" produce the same response
so the endpoint cannot be used to enumerate tenants.

**Not implemented:** CloudWatch's native SNS signature (`SigningCertURL` + certificate
chain validation). Our HMAC is verified instead, which requires the alarm to be routed
through something that can sign. Native SNS verification is Phase 9 hardening.

## 3. Parsers

`app/services/alert_parsers.py` - pure functions, bytes in, one `NormalizedAlert` out.

- **CloudWatch**: accepts a bare alarm payload or an SNS envelope (`{"Message": "<json>"}`).
  Only `NewStateValue == ALARM` opens an incident; `OK` and `INSUFFICIENT_DATA` are recorded
  with disposition `rejected`. Resource is taken from the first alarm dimension.
- **Prometheus Alertmanager v4**: takes the first `firing` alert in the group; severity and
  service come from labels (`severity`, `service|job|instance`).
- **Generic**: the REST shape. `title` and `severity` are required - there is no provider
  metadata to infer from, and guessing a severity for a real incident is worse than a 422.

The **fingerprint** is `sha256(source | service_ref | alertname)`. It deliberately excludes
severity and message text: a CPU alarm firing again with a new message is the same problem.

## 4. Deduplication and correlation

| Rule | Window | Effect |
| --- | --- | --- |
| Same `(source, provider_alert_id)` | forever | `duplicate`; nothing changes. Catches SNS retries and Alertmanager repeats. |
| Same fingerprint on an open incident | 15 min | `duplicate`; attaches, `alert_count += 1`, timeline event |
| Different alert, same service, open incident | 30 min | `correlated`; attaches, timeline event, severity escalates if the new alert is worse |

"Open" means the incident is not `resolved` or `failed`. A resolved incident never absorbs a
new alert; the same problem after resolution opens a fresh incident.

Correlation is recorded as correlation, never as causation - the timeline event says so in
as many words, because that distinction is the whole point of the root-cause phase.

Two identical webhooks racing are handled by the unique constraint on
`(organization_id, source, provider_alert_id)`: the loser catches `IntegrityError` and
returns `duplicate` rather than a 500.

## 5. Severity

Deterministic tables in `app/services/severity.py`, and every result carries the rule that
decided it (`severity_reason`) so it shows up in the timeline and the audit trail.

| Source | Rule order |
| --- | --- |
| CloudWatch | explicit `severity` field, then metric rules: `StatusCheckFailed`/`UnhealthyHostCount` -> sev1; `CPUUtilization`/`MemoryUtilization`/`DiskUtilization`/`ErrorRate` -> sev2; `Latency`/`Duration`/`Throttle`/`AgeOfOldestMessage` -> sev3; default sev3 |
| Prometheus | explicit `sevN` label, then label mapping: `critical`/`page` -> sev1, `high`/`warning` -> sev2, `medium` -> sev3, `info`/`low` -> sev4; default sev3 |
| Generic | explicit `severity` (required) |

A correlated alert with a higher severity raises the incident's severity and writes an
`incident.severity_escalated` event.

## 6. Synthetic scenarios

`data/synthetic_incidents/*.json` holds the ten scenarios from the spec:

`high_cpu`, `memory_exhaustion`, `database_connection_failures`, `application_500_errors`,
`deployment_regression`, `disk_exhaustion`, `network_latency`, `lambda_timeout`,
`dependency_outage`, `cascading_failure`.

Each file declares the service and its provider ref, topology edges, metrics with baseline
and peak, log lines with minute offsets, deployment history, the root cause that is actually
true, the evidence that proves it, a safe remediation and explicit verification criteria.

`app/integrations/infrastructure/scenarios.py` validates every file on load and refuses a
malformed one rather than skipping it, because a silently skipped scenario becomes a
"not reproducible" mystery later. The mock provider serves scenario data for any ref in the
catalogue and falls back to procedural steady-state telemetry for anything else. Switching
scenario is switching which service ref you ask about - no code change, no global flag.

Exposed read-only at `GET /api/v1/scenarios` and `GET /api/v1/scenarios/{id}` so the demo,
the tests and (from Phase 8) the evaluation harness read the same definitions.

## 7. What Phase 3 deliberately does not do

- **AWS reads.** The provider is still the typed stub; `query_metrics` etc. raise 503. Real
  CloudWatch/EC2/Lambda reads are the remaining half of Phase 3 and need an AWS account.
- **Alertmanager batch fan-out.** One request currently yields at most one incident (the
  first firing alert). Batching several alerts per webhook is a small change but it needs
  the deduplication rules to be exercised per alert first.
- **Per-org integration records.** Secrets are derived rather than stored, so there is no
  per-integration enable/disable, no rotation history and no "which integrations are live"
  screen yet.
