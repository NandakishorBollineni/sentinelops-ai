# Postmortem: checkout HTTP 500 spike (2026-11-04)

## What happened
A payment client upgrade changed the response shape. Checkout read a key that no longer
existed and returned 500 for 26% of requests for 41 minutes.

## Root cause
Payment client 4.2 renamed `payment_intent` to `intent`. No contract test covered the field.

## What worked
The deployment was rolled back in four minutes once the correlation between the deploy time
and the error onset was visible.

## Follow-ups
Contract tests against the payment client; deploy annotations on dashboards.
