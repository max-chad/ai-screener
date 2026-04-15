# PR #3 Pre-Live Threat Model + Release Notes

## Scope
This document is a final pre-live review for PR #3 (`bot/276792-polymarket-inefficiency-expansion`).
Focus: simulation-first rollout hardening, fail-closed safety, drift/calibration stability, and operator visibility.

---

## Threat model (short)

### 1) Data integrity / malformed inputs
Threat:
- Non-finite numeric values (`NaN`, `Inf`) in validation scores, order notional, or drift telemetry.
Impact:
- False promotions, unsafe live order allowance, or disabled drift throttling.
Mitigations in code:
- `src/agents/coordinator.py`: non-finite score sanitization + bounded unit clamp.
- `src/live/safe_adapter.py`: explicit reject reason `order_notional_not_finite`.
- `src/validation/drift_detector.py`: non-finite drift inputs treated as degraded/high-risk signal.
Residual risk:
- Upstream feeds can still emit semantically wrong but finite values.
Next control:
- Add schema/range contracts at ingestion boundary (hard validation + metrics on rejects).

### 2) Partial/unstable component outputs
Threat:
- Validator returns fewer decisions than hypotheses.
Impact:
- Runtime exception or undefined state for unscored hypotheses.
Mitigations in code:
- Coordinator fail-closed mapping: missing entries become `reject` with `validation_missing`.
Residual risk:
- System may reject too much under sustained validator degradation.
Next control:
- Alert when `validation_missing` frequency exceeds threshold.

### 3) Regime/drift underreaction
Threat:
- Drift not recognized in edge cases; confidence not throttled.
Impact:
- Over-allocation during adverse regime.
Mitigations in code:
- Drift score + multiplier integrated into coordinator flow.
- Conservative throttling when drift reasons are present.
Residual risk:
- Thresholds may be too loose/tight for some market families.
Next control:
- Scheduled calibration + weekly threshold review from decision journal.

### 4) Live execution safety
Threat:
- Misconfig or malformed order metadata reaches live adapter.
Impact:
- Potential unsafe order path.
Mitigations in code:
- Default deny (`enabled=false`, `kill_switch=true`).
- Allowlist + max notional + finite notional checks.
Residual risk:
- Config drift (human error) can still weaken protections.
Next control:
- Startup config sanity checks + deployment policy guard.

### 5) Observability / operational blind spots
Threat:
- Operator cannot quickly explain degradation or policy behavior.
Impact:
- Slow incident response.
Mitigations in code:
- Decision traces, journaling, rolling post-mortem comparison.
- Daily report degradation trigger summary.
Residual risk:
- Manual review burden if volume grows.
Next control:
- Automated alert routing from top degradation triggers.

---

## Release notes (for reviewer)

### What changed in final hardening session
1. Fail-closed behavior tightened for non-finite and partial outputs.
2. Coordinator no longer crashes on partial validator responses.
3. Live path explicitly rejects non-finite `order_notional`.
4. Drift logic hardens non-finite/zero-baseline edge cases to avoid silent underreaction.
5. Tests expanded for these edge cases and integrated safety behavior.
6. Runbook updated with final pre-live checklist + hardening test pack.

### Files touched in this wrap-up
- `src/agents/coordinator.py`
- `src/live/safe_adapter.py`
- `src/validation/drift_detector.py`
- `tests/agents/test_coordinator_wave3.py`
- `tests/agents/test_coordinator_safety.py`
- `tests/live/test_safe_adapter.py`
- `tests/validation/test_drift_detector.py`
- `docs/runbooks/mvp-ops.md`

### Validation evidence
- Full suite: `88 passed`.
- Safety/hardening pack: green.
- Runbook smoke command: green.
- Independent reviewer pass after fixes: green.

---

## Go/No-Go checklist (ready-for-small-capital trial)
- [x] Full test suite green.
- [x] Fail-closed invariants for live adapter verified.
- [x] Partial validator output handled deterministically.
- [x] Non-finite score/notional/drift edge cases covered by tests.
- [x] Operator runbook includes final pre-live checks.

Decision recommendation: GO for controlled small-capital trial with strict canary limits and continuous monitoring.
