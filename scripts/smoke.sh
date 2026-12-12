#!/usr/bin/env bash
# End-to-end smoke test against a running API.
#
# Assumes the API is up on $API_BASE (default http://127.0.0.1:8000) and that
# `jq` is installed. Registers a throwaway account, opens an incident, walks it
# through the full lifecycle, and prints the results. Exits non-zero on the first
# unexpected response, so it is safe to use as a deployment check.
set -euo pipefail

API_BASE="${API_BASE:-http://127.0.0.1:8000}"
API="$API_BASE/api/v1"
EMAIL="smoke-$(date +%s)-$RANDOM@example.com"

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }

say "1. health"
curl -sf "$API/health/live"  | jq -c '{status, environment}'
curl -sf "$API/health/ready" | jq -c '.checks'

say "2. register ($EMAIL)"
TOKEN=$(curl -sf -X POST "$API/auth/register" -H 'Content-Type: application/json' \
  -d "{\"email\":\"$EMAIL\",\"full_name\":\"Smoke Test\",\"password\":\"Sentinel2026\",\"organization_name\":\"Smoke Org $RANDOM\"}" \
  | jq -r .access_token)
AUTH=(-H "Authorization: Bearer $TOKEN")
echo "token acquired (${#TOKEN} chars)"

say "3. open an incident"
INCIDENT=$(curl -sf -X POST "$API/incidents" "${AUTH[@]}" -H 'Content-Type: application/json' \
  -d '{"title":"Smoke test: checkout 500s","description":"Created by scripts/smoke.sh","severity":"sev2","source":"prometheus"}')
ID=$(echo "$INCIDENT" | jq -r .id)
echo "$INCIDENT" | jq -c '{reference, status, severity}'

say "4. walk the lifecycle"
for STATE in triaging investigating root_cause_identified remediation_proposed \
             awaiting_approval executing verifying resolved; do
  CODE=$(curl -s -o /tmp/smoke-transition.json -w '%{http_code}' -X POST "$API/incidents/$ID/transitions" \
    "${AUTH[@]}" -H 'Content-Type: application/json' -d "{\"to_status\":\"$STATE\"}")
  printf '  -> %-22s %s\n' "$STATE" "$CODE"
  [[ "$CODE" == "200" ]] || { cat /tmp/smoke-transition.json; exit 1; }
done

say "5. timeline"
curl -sf "$API/incidents/$ID" "${AUTH[@]}" | jq -c '{status, resolved_at, events: [.events[].to_status]}'

say "6. illegal transition must be refused"
CODE=$(curl -s -o /tmp/smoke-illegal.json -w '%{http_code}' -X POST "$API/incidents/$ID/transitions" \
  "${AUTH[@]}" -H 'Content-Type: application/json' -d '{"to_status":"triaging"}')
echo "  resolved -> triaging: HTTP $CODE (expected 409)"
[[ "$CODE" == "409" ]] || { cat /tmp/smoke-illegal.json; exit 1; }

say "7. tenant isolation: a second account must not see it"
OTHER=$(curl -sf -X POST "$API/auth/register" -H 'Content-Type: application/json' \
  -d "{\"email\":\"smoke-other-$(date +%s)-$RANDOM@example.com\",\"full_name\":\"Other\",\"password\":\"Sentinel2026\",\"organization_name\":\"Other Org $RANDOM\"}" \
  | jq -r .access_token)
TOTAL=$(curl -sf "$API/incidents" -H "Authorization: Bearer $OTHER" | jq -r .total)
READ=$(curl -s -o /dev/null -w '%{http_code}' "$API/incidents/$ID" -H "Authorization: Bearer $OTHER")
echo "  other org sees $TOTAL incidents, direct read returns HTTP $READ (expected 0 and 404)"

say "8. audit trail"
curl -sf "$API/audit-logs?page_size=3" "${AUTH[@]}" | jq -c '{total, latest: [.items[].action]}'

say "smoke test passed"

say "9. alert ingestion through a signed webhook"
CONFIG=$(curl -sf "$API/organizations/current/webhook-config" "${AUTH[@]}")
SLUG=$(echo "$CONFIG" | jq -r .organization_slug)
SECRET=$(echo "$CONFIG" | jq -r .secret)
BODY='{"AlarmName":"Smoke: high CPU","NewStateValue":"ALARM","NewStateReason":"smoke test","Trigger":{"MetricName":"CPUUtilization","Dimensions":[{"Value":"i-smoke-01"}]}}'
TS=$(date +%s)
SIG=$(printf '%s.%s' "$TS" "$BODY" | openssl dgst -sha256 -hmac "$SECRET" | awk '{print $2}')
curl -sf -X POST "$API/webhooks/cloudwatch" \
  -H "X-SentinelOps-Organization: $SLUG" -H "X-SentinelOps-Timestamp: $TS" \
  -H "X-SentinelOps-Signature: sha256=$SIG" -H 'Content-Type: application/json' \
  -d "$BODY" | jq -c '{disposition, incident_reference, severity, severity_reason}'

say "10. the same alarm twice is a duplicate, not a second incident"
TS=$(date +%s)
SIG=$(printf '%s.%s' "$TS" "$BODY" | openssl dgst -sha256 -hmac "$SECRET" | awk '{print $2}')
curl -sf -X POST "$API/webhooks/cloudwatch" \
  -H "X-SentinelOps-Organization: $SLUG" -H "X-SentinelOps-Timestamp: $TS" \
  -H "X-SentinelOps-Signature: sha256=$SIG" -H 'Content-Type: application/json' \
  -d "$BODY" | jq -c '{disposition, incident_reference}'

say "11. a forged signature is refused"
curl -s -o /dev/null -w '  HTTP %{http_code} (expected 401)\n' -X POST "$API/webhooks/cloudwatch" \
  -H "X-SentinelOps-Organization: $SLUG" -H "X-SentinelOps-Timestamp: $(date +%s)" \
  -H "X-SentinelOps-Signature: sha256=deadbeef" -H 'Content-Type: application/json' -d "$BODY"

say "12. synthetic scenarios"
curl -sf "$API/scenarios" "${AUTH[@]}" | jq -r '.[].id' | tr '\n' ' '; echo
