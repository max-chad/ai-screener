#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PYTHON_BIN="${PYTHON:-python3}"
if [[ -x .venv/bin/python ]]; then
  PYTHON_BIN=".venv/bin/python"
fi

printf '==> git diff --check\n'
git diff --check

printf '==> compileall\n'
"$PYTHON_BIN" -m compileall -q src tests scripts

printf '==> lint\n'
./scripts/lint.sh

printf '==> tests\n'
./scripts/test.sh

printf '==> build\n'
./scripts/build.sh

printf '==> secret scan\n'
"$PYTHON_BIN" scripts/secret_scan.py src tests scripts docs
