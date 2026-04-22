#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

printf '==> lint\n'
./scripts/lint.sh
printf '==> test\n'
./scripts/test.sh
printf '==> build\n'
./scripts/build.sh
