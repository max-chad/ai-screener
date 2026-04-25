# Readiness hardening slice plan

> **For Hermes:** continue on `bot/276792-scan-volume-recovery-plan` / `PR #15`. This bounded slice tightens readiness reporting so seeded substrate progress stays visible without allowing `operationally_ready` to flip true before WS market data and the lifecycle state machine exist.

## Goal

Keep the current seeded lifecycle-substrate semantics (`order_manager`, user channel, heartbeat watchdog) while extending the capability probe with two additional repo-evidence markers:
- WS market data presence
- lifecycle state machine presence

`operationally_ready` must remain false until those markers are present in addition to the existing target-ready and seeded-substrate conditions.

## Current repo status after the follow-on slice

Those two markers now exist in the repo as bounded pure-data modules, so the current branch reports `ws_market_data_present=true` and `order_state_machine_present=true`. That still does not make the branch operationally ready because compatibility remains `legacy_only`, the legacy transport is still active, and runtime cancel/replace wiring remains outside this probe-only evidence layer.

## Non-goals

- no runtime websocket wiring
- no execution-path behavior changes
- no adapter default changes
- no network integration
- no new readiness optimism beyond source-file/class evidence

## TDD plan

### RED
Adjust `tests/live/test_polymarket_capability_probe.py` so:
1. the current repo still shows seeded lifecycle progress but now blocks on missing WS market data and missing lifecycle state machine
2. a target-ready seeded fixture without those modules stays non-operational
3. only a target-ready seeded fixture with both markers can report `operationally_ready=true`

### GREEN
Implement the smallest probe/report extension that reads `src/live/ws_market_data.py` and `src/live/order_state_machine.py` conservatively from source evidence and adds explicit blockers.

## Files

- Create: `docs/plans/2026-04-24-readiness-hardening-slice-plan.md`
- Modify: `src/live/polymarket_capability_probe.py`
- Modify: `tests/live/test_polymarket_capability_probe.py`
- Modify: `docs/runbooks/mvp-ops.md`
- Modify: `docs/runbooks/2026-04-28-clob-cutover-checklist.md`
- Modify: relevant Phase A plan docs that describe current readiness blockers

## Validation

Targeted:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH pytest -q tests/live/test_polymarket_capability_probe.py`

Repo policy:
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/lint.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/test.sh`
- `PATH=/opt/repos/ai-screener/.venv/bin:$PATH ./scripts/build.sh`
- `git diff --check`

## Blockers

- if readiness requires runtime assumptions instead of file/class evidence
- if seeded substrate progress becomes hidden behind the new blockers
- if probe-only changes accidentally alter adapter/runtime behavior
