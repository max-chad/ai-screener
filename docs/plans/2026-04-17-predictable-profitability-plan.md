# Predictable profitability plan — feedback scoring, directionality, allocator, dynamic allowlist

Goal: move ai-screener from static family priors to a safer runtime that scores opportunities from observed outcomes, infers direction conservatively, sizes exposure by risk-adjusted evidence, and rotates the live allowlist toward markets with better trailing paper outcomes.

Architecture:
- Keep the current scanner -> coordinator -> safe_adapter -> executor flow.
- Add missing metadata at scan/journal time instead of redesigning the whole pipeline.
- Build outcome feedback and allocator decisions in run_cycle first, where storage, scan rows, and execution context already meet.

Constraints:
- No real live submit enablement changes.
- Fail closed on missing direction, missing prices, ambiguous tokens, and insufficient evidence.
- Keep backward compatibility in storage by adding optional journal fields.

---

## Wave 1 — metadata and feedback loop

Files:
- Modify: src/signals/features.py
- Modify: src/signals/hypothesis_engine.py
- Modify: src/signals/scanner.py
- Modify: src/storage.py
- Modify: src/agents/coordinator.py
- Modify: src/run_cycle.py
- Create: src/validation/feedback.py
- Update tests: tests/signals/test_hypothesis_engine.py, tests/signals/test_scanner.py, tests/test_storage_jsonl.py, tests/agents/test_coordinator_safety.py, tests/test_run_cycle.py
- Create tests: tests/validation/test_feedback.py

Objective:
- Emit trade_side, reference_price, liquidity, and market context with every detected hypothesis.
- Persist enough journal metadata to score families/markets from observed paper outcomes.
- Keep live flow fail-closed when direction cannot be inferred.

---

## Wave 2 — allocator and dynamic allowlist in runtime

Files:
- Modify: src/run_cycle.py
- Modify: deploy/scripts/live-canary-preflight.sh
- Modify: docs/runbooks/mvp-ops.md
- Update tests: tests/test_run_cycle.py, tests/sim/test_allocator.py

Objective:
- Build promoted/live-allowed hypothesis metrics from adjusted scores + feedback summaries.
- Use allocator output instead of fixed $2 notional when evidence exists.
- Derive effective allowed_markets from trailing paper outcomes and direction-usable signals.

---

## Wave 3 — richer evidence and verification

Files:
- Modify: src/validation/feedback.py
- Modify: src/run_cycle.py
- Update tests: tests/validation/test_feedback.py, tests/test_run_cycle.py, tests/e2e/test_pipeline_e2e.py

Objective:
- Blend markout and outcome-style evidence conservatively.
- Expose summary telemetry useful for operator reports and future calibration.
- Re-run targeted packs and full suite, then deploy the updated branch into /opt/ai-screener if green.

---

Verification commands:
- .venv/bin/pytest -q tests/signals/test_hypothesis_engine.py tests/signals/test_scanner.py tests/validation/test_feedback.py tests/agents/test_coordinator_safety.py tests/test_storage_jsonl.py tests/test_run_cycle.py
- .venv/bin/pytest -q

Deployment target after verification:
- /opt/ai-screener on the currently deployed draft branch, with systemd timer/service unchanged and code updated from the tested repo branch.
