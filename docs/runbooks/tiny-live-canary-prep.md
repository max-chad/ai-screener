# Tiny Live-Canary Preparation Runbook

This runbook is for **B2 preparation only**. It creates an operator-review manifest for a possible later tiny canary. It does not authorize live submit.

## Required inputs

- A completed A1-A6 `paper_only_monetization_shortlist_package` from the money-readiness snapshot.
- A completed B1 dry-run readiness package.
- Explicit user approval marker for operator review:
  - `AI_SCREENER_TINY_CANARY_USER_APPROVED=true`

The approval marker is not permission to submit an order. It only allows building the operator-review manifest.

## Build the prep manifest

```bash
AI_SCREENER_TINY_CANARY_USER_APPROVED=true \
python scripts/build_tiny_live_canary_prep.py \
  --money-snapshot /path/to/money-readiness-snapshot.json \
  --b1-readiness /path/to/b1-readiness.json \
  --intended-order-size 1 \
  --pretty
```

The manifest must still report:

- `ready_for_live_submit=false`
- `paper_execution_authorized=false`
- `live_execution_authorized=false`
- `not_for_runtime_policy=true`

## Candidate gates

Exactly one candidate may be selected for operator review. It must have:

- A1-A6 paper-review candidate readiness.
- mean net paper PnL > 0.
- median net paper PnL >= 0.
- lower confidence bound >= 0.
- drawdown proxy <= drawdown cap.
- p10 capacity >= intended order size.
- live-vs-shadow divergence telemetry ready.

## Hard stop conditions

Before any future live package, the operator plan must include stops for:

- unexpected submit count nonzero;
- live-vs-shadow divergence;
- stale quote/book evidence;
- capacity p10 below intended size;
- kill switch or runtime guard trip.

## Rollback / non-goals

B2 does not change runtime env, deploy, credentials, signer, submit, cancel, replace, or bankroll settings. If any blocker appears, preserve the manifest and do not move to live-enabled settings until a separate explicit live-canary package is approved.
