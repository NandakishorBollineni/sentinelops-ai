# Runbook: disk pressure on log shipper nodes

## Symptom
Disk utilisation above 90%, ENOSPC in the log, rotation failures.

## Diagnosis
1. Check whether log rotation is succeeding; a rotated file of zero bytes means rotation
   is failing and files are never deleted.
2. Confirm the growth rate against the retention policy.

## Remediation
- Rotate logs manually and delete files older than seven days (MEDIUM risk, not reversible).
- Raise the volume size only after the cleanup, so the growth is measured against a clean baseline.

## Verification
Disk below 70% on every node, no ENOSPC in the last ten minutes.
