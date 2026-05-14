# Restricted live credential appendix

**Status: restricted / blocked for default MVP operations.**

This appendix exists to keep credential handling out of the default observe/paper runbook. It is not a live-trading authorization document.

## Preconditions before using this appendix

- Separate runtime/canary safety PR reviewed and merged.
- Explicit human approval for the exact canary/live scope.
- Runtime control plane, recovery ledger, accepted-timeout idempotency, kill switch, allowlist, economics, and CI gates all green.
- `deploy_authorized=false` and `live caps=0` remain the default until the approved PR changes them.

## Credential placeholders

Do not commit real values. Use secret manager / deployment environment only.

- `POLYMARKET_API_KEY=[REDACTED]`
- `POLYMARKET_PRIVATE_KEY=[REDACTED]`
- `POLYMARKET_PASSPHRASE=[REDACTED]`
- `POLYMARKET_L1_PRIVATE_KEY=[REDACTED]` or `POLYMARKET_TRADER_PRIVATE_KEY=[REDACTED]`
- `POLY_ADDRESS=[REDACTED]`
- `POLY_FUNDER_ADDRESS=[REDACTED]`
- `POLYMARKET_SIGNATURE_TYPE=2` only when signer and funder differ; keep `0` for pure EOA.

## Handling rules

- Never paste credentials into PRs, logs, runbooks, issue comments, or chat.
- Run `python scripts/secret_scan.py --generated-output <artifact-or-report-path>` before sharing generated observe bundles.
- If a generated-output scan reports findings, redact the artifact and regenerate it; do not waive the finding.
