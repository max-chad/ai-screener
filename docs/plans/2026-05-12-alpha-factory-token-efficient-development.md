# Alpha Factory Token-Efficient Development Plan

> **Status as of 2026-05-13:** operational/source plan. The active central denominator for future development and `% complete` reports is `docs/plans/2026-05-13-central-alpha-factory-development-plan.md`; this document remains the token-efficiency operating guide.

## Goal

Continue PR #24 as the canonical Alpha Factory / observe-only evidence track while optimizing the development process for lower token spend, fewer redundant agent loops, and better verification density per LLM turn.

## Current context

- Repository: `/opt/repos/ai-screener`
- Branch: `bot/20260509-alpha-factory-data-coverage-foundation`
- PR: https://github.com/max-chad/ai-screener/pull/24
- Canonical central plan: `docs/plans/2026-05-13-central-alpha-factory-development-plan.md`
- Source roadmap: `docs/plans/2026-05-09-profit-alpha-factory-roadmap.md`
- Observe-only collection cron: paused while analysis/code improvements run.
- Current posture: Stage 0 / observe-research only; no live/canary enablement.
- User preference: minimize token spend; use system cron/timers for simple periodic tasks instead of agent cron; consolidate meaningful code changes into PRs.

## Preserved Alpha Factory direction

Development must keep following the evidence-first ladder:

1. **Stage 0 / Observe Research**
   - No live orders.
   - No canary authorization.
   - Missing evidence is a blocker, not zero cost and not `true_no_edge`.

2. **Workstream 1: Data Coverage**
   - Make Hyperliquid/cross-venue/exact-equivalence/EV rows non-zero.
   - If rows are zero, explain why with blocker taxonomy.

3. **Workstream 2: Economics-complete EV**
   - Positive-after-cost evidence requires complete fee, spread/slippage, adverse-selection, capacity, quote-freshness, and probability evidence.

4. **Workstream 3: Opportunity Survival**
   - Track where opportunities die: raw candidate, quote checked, book-walk fill-qualified, markout positive, closeout positive, missing evidence, negative after-cost.

5. **No live/canary in PR #24**
   - Runtime execution policy remains fail-closed.
   - Live/canary requires a later explicit PR and user approval.

## Token economy principles

### 1. Prefer deterministic scripts over LLM reasoning for repeated analysis

Use the LLM to design and review the metric once, then encode it as a script/module/test. After that, run deterministic commands and feed the LLM only compact JSON/markdown summaries.

Pattern:

1. Add/extend a reporting module under `src/reporting/`.
2. Add focused pytest coverage.
3. Run it on the 14GB observe corpus with streaming JSONL.
4. Save compact output to `/tmp` or `data/observe/reports/`.
5. Paste/summarize only top-level counters and anomalies into chat/PR body.

Avoid:

- dumping raw JSONL into context;
- asking the model to inspect huge logs directly;
- repeated exploratory shell loops when a small Python analyzer can aggregate once.

### 2. Use cheap/no-agent automation for recurring collection and watchdogs

For periodic simple tasks:

- Prefer `systemd` timers or system cron when the task is deterministic.
- Prefer Hermes `cronjob(no_agent=true, script=...)` when delivery through Hermes is useful but no reasoning is needed.
- Use LLM-backed cron only when the task genuinely needs interpretation/summarization.

For `ai-screener` observe collection, the ideal recurring mode is script-only:

- wrapper script runs observe-only cycle;
- script emits only a short failure/success summary;
- no LLM run per tick;
- separate offline reporting command generates analysis when requested.

### 3. Keep one long-lived PR, but make slices self-contained

Continue using PR #24 as the cumulative roadmap PR, but each slice should have:

- one narrow objective;
- TDD red test first;
- targeted tests;
- full preflight only after targeted green;
- one commit;
- PR body sync with concise bullet update.

This reduces model time spent rediscovering context and reduces review overhead.

### 4. Use a compact slice contract before coding

Before each code slice, write a 6-line contract in chat or notes:

```text
Slice: <name>
Roadmap workstream: WS<n> / task <x.y>
Files likely touched: ...
RED test: ...
Acceptance: ...
Non-goals/safety: no live/canary/runtime policy change
```

This avoids broad wandering and lets subagents/Codex work with less prompt context.

### 5. Delegate only isolated code work; keep Hermes as verifier

For token-efficient coding:

- Hermes: supervisor, plan keeper, final verifier, PR body sync.
- Codex/subagent: one isolated implementation slice with exact files/tests.
- Avoid asking multiple agents to read the entire repo.
- Give subagents a compact prompt with the slice contract, relevant file paths, and exact test commands.

Good delegation unit:

- “Add blocker enum + rollup counts in `src/reporting/observe_analytics.py`, tests in `tests/reporting/test_observe_analytics.py`, no runtime changes.”

Bad delegation unit:

- “Analyze the whole project and improve profitability.”

### 6. Reduce verification tokens with standard command bundles

Use command bundles and summarize pass/fail, not full logs.

Targeted loop:

```bash
pytest <specific_test_file_or_test_name> -q
```

Full preflight before commit:

```bash
./scripts/lint.sh && ./scripts/test.sh && ./scripts/build.sh && ./scripts/audit_gates.sh
```

When tests fail, capture only:

- failing test names;
- assertion diff;
- traceback top/bottom;
- changed files.

### 7. Persist reusable procedures as scripts/skills, not chat history

If a workflow repeats more than once, convert it into one of:

- repo script, e.g. `scripts/report_observe_analytics.sh`;
- reporting CLI, e.g. `python -m src.reporting.observe_analytics ...`;
- Hermes skill if it is cross-session procedural knowledge.

Do not rely on the model remembering a multi-step shell sequence from chat.

## Proposed next development slice

### Slice: Probability/EV availability diagnostics + blocker rollup

**Roadmap mapping:** Workstream 1 + Workstream 2.

**Why now:** Current observe analytics shows hundreds of thousands of decisions but effectively zero non-zero EV/probability evidence. Without explicit blocker accounting, the system cannot distinguish missing evidence from true no-edge.

**Likely files:**

- `src/reporting/observe_analytics.py`
- `tests/reporting/test_observe_analytics.py`
- optionally `src/reporting/cycle_artifacts.py` if rollup integration is needed
- PR #24 body after commit

**RED test:** synthetic observe/shadow rows where candidates are blocked by:

- missing forecast probability;
- missing fee;
- missing capacity;
- stale quote;
- too-wide spread;
- one-sided book;
- negative after-cost;
- true no-edge.

**Acceptance:** report emits counts by blocker reason and never collapses missing probability/EV evidence into `true_no_edge`.

**Non-goals:** no scanner threshold tuning, no live/canary enablement, no execution policy changes.

## Premortem

**Frame:** 6 months from now, this token-efficient Alpha Factory development process failed.

**Most likely failure:** The process saves tokens by doing too little context gathering, then implements locally plausible metrics that do not align with the roadmap. The result is cheap but wrong: dashboards look cleaner, yet still cannot prove after-cost repeatable edge.

**Most dangerous failure:** Automation accidentally optimizes for producing green tests and PR updates while weakening safety semantics. A report-only field leaks into runtime readiness or a missing-evidence state is interpreted as a pass.

**Hidden assumption:** That token minimization and development quality naturally align. They only align if deterministic scripts/tests carry the detail and the LLM sees compact, lossless summaries.

**Plan changes from premortem:**

- Every slice must cite the roadmap workstream/task before code.
- Every diagnostic field must state whether it is advisory-only or runtime policy.
- Full preflight stays mandatory before commit, even if targeted tests pass.
- Large observe data must be reduced by streaming analyzers before entering model context.
- PR body must record safety posture for every slice.

**Pre-execution checklist:**

- [ ] Confirm branch is PR #24 branch and working tree state is understood.
- [ ] Write a compact slice contract before implementation.
- [ ] Add/adjust RED test before production code.
- [ ] Run targeted tests, then full preflight.
- [ ] Confirm no live/canary/runtime policy changes.
- [ ] Update PR body with concise roadmap alignment and verification.

## Cost-control model stack

A companion plan for using OpenRouter free models as read-only triage/review capacity lives at `docs/plans/2026-05-12-openrouter-free-model-dev-stack.md`.

Default split:

- deterministic scripts first for repeated observe/report work;
- OpenRouter free models only for secret-scrubbed, read-only triage of compact summaries/diffs;
- Hermes/OpenClaw remains the verifier and PR publisher;
- paid Codex models are reserved for hard implementation, high-stakes review, or cases where free-model triage is insufficient.

## Operating mode recommendation

Default mode for the next few sessions:

1. User gives short approval such as “делай следующий слайс”.
2. Hermes creates/updates a compact slice contract.
3. Implementation happens in one focused pass.
4. Hermes verifies with targeted tests and full preflight.
5. Commit + push + PR body sync.
6. Final Telegram response includes only:
   - PR URL;
   - commit SHA;
   - tests run;
   - safety posture;
   - next blocker.

This is the best token/correctness tradeoff for this repo right now.
