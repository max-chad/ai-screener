#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ -x .venv/bin/ruff ]]; then
  exec .venv/bin/ruff check .
fi

if command -v ruff >/dev/null 2>&1; then
  exec ruff check .
fi

echo "ruff not found. Install dev tools with: python -m pip install -e .[dev]" >&2
exit 127
