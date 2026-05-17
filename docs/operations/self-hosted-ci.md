# Self-hosted CI for ai-screener

This repository uses a self-hosted GitHub Actions runner for normal PR validation while GitHub-hosted minutes are constrained.

## Runner

- Runner label: `ai-screener-ci`
- Required labels in workflow: `[self-hosted, Linux, X64, ai-screener-ci]`
- Service user on the current server: `github-runner-ai-screener`
- Runner home: `/var/lib/github-runner-ai-screener/actions-runner`

## Safety contract

The runner must be treated as untrusted code execution for repository branches.

Required constraints:

- do not run the service as `root`;
- do not grant the runner access to live trading credentials, wallet keys, signer state, or `/root/.config/gh`;
- set safe env defaults in the service/workflow:
  - `AI_SCREENER_LIVE_ENABLED=false`
  - `AI_SCREENER_EXECUTOR_DRY_RUN=true`
  - `AI_SCREENER_KILL_SWITCH=true`
- keep proof-chain CI advisory-only; CI must not submit/cancel/replace live orders.

## Validation entry point

Use:

```bash
./scripts/local_ci.sh
```

The script runs `./scripts/audit_gates.sh` and writes a reproducibility manifest under `artifacts/local-ci/` with:

- branch and HEAD SHA;
- Python version;
- command result and audit-gate log path;
- money-readiness snapshot status when `data/observe/artifacts` exists;
- safety counters such as live submit attempts and submitted executions.

`artifacts/local-ci/` is ignored by git. Attach or quote the manifest in PR comments when GitHub-hosted CI is intentionally skipped.

## Hosted Actions conservation

Normal PR and `main` validation runs on the self-hosted runner. The legacy Python matrix is available only through manual `workflow_dispatch` with `full_matrix=true`, and still targets the self-hosted runner.

Use hosted GitHub runners only if a future workflow explicitly changes `runs-on` away from `self-hosted`, and only when the team accepts the minute spend.
