# Runbook: high CPU on a stateless service

## Symptom
CPU utilisation above 90% for more than five minutes, with p99 latency climbing and
the event loop reporting lag.

## Diagnosis
1. Confirm the CPU rise is not a load test: check request rate against the same window.
2. Check whether a deployment landed in the previous four hours. If one did, compare
   the change summary with the CPU onset.
3. Look for request deadline exceeded errors in the service log.

## Remediation
- Scale the service out by two instances. This is reversible and MEDIUM risk.
- If a deployment correlates with the onset, roll back that deployment first (HIGH risk).
- Do not restart a saturated service before scaling: the restart returns it to the same load.

## Verification
CPU below 70% for five consecutive minutes, p99 below 400ms, error rate below 1%.
