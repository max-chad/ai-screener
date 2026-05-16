# Tiny Canary Dry-Run Readiness Runbook

This runbook is for **B1 dry-run readiness closure only**. It does not authorize paper or live execution.

## Safety defaults

Keep these defaults while closing B1:

```bash
export AI_SCREENER_EXECUTION_MODE=live_canary
export AI_SCREENER_LIVE_ENABLED=false
export AI_SCREENER_KILL_SWITCH=true
export AI_SCREENER_EXECUTOR_DRY_RUN=true
```

The kill switch stays on and the executor stays dry-run. Do not set `AI_SCREENER_EXECUTOR_DRY_RUN=false` in B1.

## Dry-run readiness command

Run the B1 readiness package:

```bash
AI_SCREENER_EXECUTION_MODE=live_canary \
AI_SCREENER_LIVE_ENABLED=false \
AI_SCREENER_KILL_SWITCH=true \
AI_SCREENER_EXECUTOR_DRY_RUN=true \
python scripts/build_tiny_canary_dryrun_readiness.py --pretty
```

`deploy/scripts/live-canary-smoke.sh` is intentionally not relaxed in B1: its preflight still requires live-canary settings for later canary packages. B1 only proves dry-run readiness closure while live remains disabled and the kill switch remains on.

If a future B2 package needs kill-switch-off / live-enabled canary checks, that must be a separate explicitly approved step.

## Evidence to capture

- readiness JSON from `scripts/build_tiny_canary_dryrun_readiness.py`
- capability probe stage and blockers
- smoke stdout/stderr
- artifact path, if a smoke cycle is run
- verification that `live_submit_attempts_in_cycle == 0` and `executions_submitted == 0`

## Rollback

If any readiness or smoke step fails:

1. Stop the canary attempt and do not retry with live enabled.
2. Restore safe defaults:
   ```bash
   export AI_SCREENER_LIVE_ENABLED=false
   export AI_SCREENER_KILL_SWITCH=true
   export AI_SCREENER_EXECUTOR_DRY_RUN=true
   ```
3. Preserve stdout/stderr and any generated artifact paths.
4. Record the blocker in the PR/comment before changing runtime settings.

## Non-goals

- no credential checks
- no signer/private-key flow activation
- no submit/cancel/replace
- no bankroll sizing
- no live canary order
