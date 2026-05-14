# OpenRouter Free-Model Development Stack

## Goal

Reduce expensive Codex-model usage during Alpha Factory development while preserving safety, verification quality, and PR discipline.

## Current OpenRouter model snapshot

Checked `https://openrouter.ai/api/v1/models` on 2026-05-12 from this host.

- Total listed models: 367
- Zero-price / `:free` candidates detected: 29
- Relevant free coding/reasoning candidates visible in the live catalog:
  - `openrouter/free` — free router, 200k context
  - `qwen/qwen3-coder:free` — coding-focused, 262k context
  - `openai/gpt-oss-120b:free` — general reasoning, 131k context
  - `openai/gpt-oss-20b:free` — cheaper/faster fallback, 131k context
  - `nousresearch/hermes-3-llama-3.1-405b:free` — broad reasoning, 131k context
  - `meta-llama/llama-3.3-70b-instruct:free` — general fallback, 65k context
  - `google/gemma-4-31b-it:free` / `google/gemma-4-26b-a4b-it:free` — general fallback, 262k context

Treat this list as volatile. Free availability, quotas, provider routing, and privacy terms can change without repo changes.

## Proposed stack

### Tier 0 — deterministic scripts, no model

Use for recurring or bulk work:

- observe collection
- JSONL streaming summaries
- report generation
- artifact health checks
- simple watchdogs

Preferred mechanisms:

- repo Python modules under `src/reporting/`
- shell wrappers under `scripts/` or `deploy/scripts/`
- systemd timer / system cron
- Hermes `cronjob(no_agent=true)` only when Telegram delivery is needed

### Tier 1 — OpenRouter free models for read-only triage

Use OpenRouter free models for:

- summarizing compact deterministic reports
- drafting PR comments from existing evidence
- read-only code review of staged diffs
- generating candidate test cases or checklists
- explaining failure clusters from bounded JSON summaries

Recommended model order:

1. `qwen/qwen3-coder:free` for code review / test ideation.
2. `openai/gpt-oss-120b:free` for reasoning-heavy triage.
3. `openrouter/free` as opportunistic router fallback.
4. `meta-llama/llama-3.3-70b-instruct:free` or `google/gemma-4-31b-it:free` for low-stakes summaries.

Rules:

- No secrets, credentials, private keys, auth headers, or raw trading config.
- No direct write actions from free-model workers.
- Give only compact repo diffs, summaries, and bounded artifacts.
- Always verify findings locally before coding or reporting.

### Tier 2 — Hermes supervisor with OpenRouter cheap profile

For low-risk development support, run a separate Hermes profile configured to OpenRouter rather than changing the main Telegram supervisor model.

Suggested shape:

```bash
hermes profile create ai-screener-cheap-review
# Configure provider/model interactively or with config edit:
hermes --profile ai-screener-cheap-review model
```

Target config concept:

```yaml
model:
  provider: openrouter
  default: qwen/qwen3-coder:free
```

Keep this profile mostly read-only / review-oriented. The main Hermes session remains the authoritative verifier and PR publisher.

### Tier 3 — expensive Codex only for hard implementation/review gates

Use paid Codex models only when one of these is true:

- broad multi-file implementation where local context matters;
- difficult debugging after deterministic failure evidence exists;
- high-stakes safety/review closeout;
- free-model review and local tests disagree;
- final complex architecture decisions.

Default routing:

- ordinary coding: Codex Spark only when free-stack is insufficient;
- complex/high-risk: `gpt-5.5` only after a bounded contract and deterministic evidence.

## Workflow change

1. Build deterministic report first.
2. Ask OpenRouter free worker to classify/triage the compact report, read-only.
3. Hermes chooses one safe code slice.
4. Hermes implements small changes directly or delegates only if needed.
5. Run targeted tests.
6. Run full gates before commit.
7. Push PR and update evidence.

## Premortem

**Frame:** six months from now, this cost-control stack failed.

**Most likely failure:** free models save money but produce noisy or stale review findings; the team spends more human/Hermes time filtering false positives than it saved on tokens.

**Most dangerous failure:** a free-model worker sees sensitive repo/runtime data or suggests a safety-relaxing change that slips into runtime policy because it sounded plausible.

**Hidden assumption:** free tokens are not free if they reduce verification quality or leak context.

**Plan changes from premortem:**

- Free models are read-only advisors, never publishers or deployers.
- All inputs to free models must be compact and secret-scrubbed.
- Deterministic scripts remain the first layer; LLMs classify summaries, not raw corpora.
- Paid Codex is reserved for implementation and high-stakes review, not routine summarization.
- PR evidence must name whether a result came from deterministic checks, free-model review, or paid Codex review.

**Pre-execution checklist:**

- [ ] `OPENROUTER_API_KEY` present only in local env/profile; never committed.
- [ ] Smoke test selected free model on a non-sensitive prompt.
- [ ] Confirm prompts do not contain secrets or raw private config.
- [ ] Run local tests before trusting any free-model finding.
- [ ] Keep main PR publishing under Hermes/OpenClaw, not free-model workers.

## Smoke test template

```bash
python - <<'PY'
import os
import urllib.request
import json

api_key = os.environ['OPENROUTER_API_KEY']
payload = {
    'model': 'qwen/qwen3-coder:free',
    'messages': [
        {'role': 'user', 'content': 'Return JSON: {"ok": true, "use": "read-only code triage"}'}
    ],
}
req = urllib.request.Request(
    'https://openrouter.ai/api/v1/chat/completions',
    data=json.dumps(payload).encode(),
    headers={
        'Authorization': f'Bearer {api_key}',
        'Content-Type': 'application/json',
        'HTTP-Referer': 'https://github.com/max-chad/ai-screener',
        'X-Title': 'ai-screener-cost-control-smoke',
    },
)
print(urllib.request.urlopen(req, timeout=30).read().decode()[:1000])
PY
```

Do not run this from CI unless a dedicated low-privilege OpenRouter key is configured.
