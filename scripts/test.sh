#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ -x .venv/bin/pytest ]]; then
  exec .venv/bin/pytest -q
fi

if command -v pytest >/dev/null 2>&1; then
  exec pytest -q
fi

echo "pytest not found. Install dev tools with: python -m pip install -e .[dev]" >&2
exit 127
