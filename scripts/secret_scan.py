#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Iterable

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key_pem", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |)?PRIVATE KEY-----")),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{36,}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("polymarket_hex_private_key", re.compile(r"(?i)\bPOLYMARKET_(?:L1_)?PRIVATE_KEY\s*[:=]\s*['\"]?0x[a-f0-9]{64}\b")),
)
DEFAULT_EXCLUDES = {
    ".git",
    ".venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
}
TEXT_SUFFIXES = {
    ".py",
    ".sh",
    ".bash",
    ".md",
    ".txt",
    ".json",
    ".jsonl",
    ".yml",
    ".yaml",
    ".toml",
    ".ini",
    ".cfg",
}


def _iter_files(root: Path, *, max_bytes: int) -> Iterable[Path]:
    for path in root.rglob("*"):
        if any(part in DEFAULT_EXCLUDES for part in path.parts):
            continue
        if not path.is_file():
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            if path.stat().st_size > max_bytes:
                continue
        except OSError:
            continue
        yield path


def _scan_file(path: Path) -> list[dict[str, object]]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    findings: list[dict[str, object]] = []
    for name, pattern in SECRET_PATTERNS:
        for match in pattern.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            findings.append({"path": str(path), "line": line, "kind": name})
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Conservative secret scan for source and bounded generated artifacts.")
    parser.add_argument("paths", nargs="*", type=Path, default=[Path("src"), Path("tests"), Path("scripts"), Path("docs")])
    parser.add_argument("--max-file-bytes", type=int, default=2_000_000)
    args = parser.parse_args(argv)

    findings: list[dict[str, object]] = []
    for root in args.paths:
        if not root.exists():
            continue
        if root.is_file():
            findings.extend(_scan_file(root))
            continue
        for path in _iter_files(root, max_bytes=max(1, args.max_file_bytes)):
            findings.extend(_scan_file(path))

    if findings:
        print(json.dumps({"secret_scan_passed": False, "findings": findings}, indent=2, sort_keys=True))
        return 1
    print(json.dumps({"secret_scan_passed": True, "findings": []}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
