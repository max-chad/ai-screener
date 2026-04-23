#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ -x .venv/bin/python ]]; then
  exec .venv/bin/python -m compileall -q src tests
fi

if command -v python3 >/dev/null 2>&1; then
  exec python3 -m compileall -q src tests
fi

exec python -m compileall -q src tests
