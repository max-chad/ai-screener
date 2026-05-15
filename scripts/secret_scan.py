#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Iterable

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key_pem", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |)?PRIVATE KEY-----")),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{36,}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("openai_api_key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}\b")),
    ("anthropic_api_key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{32,}\b")),
    ("generic_bearer_token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{24,}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
    ("polymarket_hex_private_key", re.compile(r"(?i)\bPOLYMARKET_(?:L1_|TRADER_)?PRIVATE_KEY\s*[:=]\s*['\"]?0x[a-f0-9]{64}\b")),
)
HIGH_ENTROPY_ASSIGNMENT = re.compile(
    r"(?i)\b[A-Za-z0-9_-]*(?:api[_-]?key|secret|password|passphrase|private[_-]?key|bearer)[A-Za-z0-9_-]*\b\s*[:=]\s*['\"]?([A-Za-z0-9_./+=-]{32,})"
)
PLACEHOLDER_VALUES = {
    "example",
    "placeholder",
    "redacted",
    "[redacted]",
    "***",
    "xxx",
    "xxxx",
    "dummy",
    "changeme",
}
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


def _shannon_bits_per_char(value: str) -> float:
    if not value:
        return 0.0
    counts = {ch: value.count(ch) for ch in set(value)}
    from math import log2

    return -sum((count / len(value)) * log2(count / len(value)) for count in counts.values())


def _looks_placeholder(value: str) -> bool:
    lowered = value.strip("'\" ").lower()
    return lowered in PLACEHOLDER_VALUES or "redacted" in lowered or set(lowered) <= {"x", "*", "."}


def _line_for(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _finding(path: Path, line: int, kind: str) -> dict[str, object]:
    return {"path": str(path), "line": line, "kind": kind, "redacted": True}



def _is_polymarket_credential_payload(payload: object) -> bool:
    if not isinstance(payload, dict):
        return False
    keys = {str(key).lower() for key in payload}
    has_api_key = "apikey" in keys or "api_key" in keys
    has_secret_material = bool({"secret", "privatekey", "private_key", "passphrase"} & keys)
    if not (has_api_key and has_secret_material):
        return False
    values = [str(value) for value in payload.values() if isinstance(value, str)]
    return any((len(value) >= 24 and not _looks_placeholder(value)) for value in values)


def _scan_polymarket_credential_json(path: Path, text: str) -> list[dict[str, object]]:
    findings: list[dict[str, object]] = []
    if path.suffix.lower() == ".json":
        try:
            if _is_polymarket_credential_payload(json.loads(text)):
                return [_finding(path, 1, "polymarket_credential_json")]
        except json.JSONDecodeError:
            pass
    if path.suffix.lower() == ".jsonl":
        for line_no, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                payload = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if _is_polymarket_credential_payload(payload):
                findings.append(_finding(path, line_no, "polymarket_credential_json"))
    else:
        for line_no, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if not (stripped.startswith("{") and stripped.endswith("}")):
                continue
            try:
                payload = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if _is_polymarket_credential_payload(payload):
                findings.append(_finding(path, line_no, "polymarket_credential_json"))
    return findings

def _scan_file(path: Path) -> list[dict[str, object]]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    findings: list[dict[str, object]] = []
    for name, pattern in SECRET_PATTERNS:
        for match in pattern.finditer(text):
            findings.append(_finding(path, _line_for(text, match.start()), name))
    findings.extend(_scan_polymarket_credential_json(path, text))
    for match in HIGH_ENTROPY_ASSIGNMENT.finditer(text):
        value = match.group(1).strip("'\" ,}")
        if _looks_placeholder(value):
            continue
        if len(value) >= 40 and _shannon_bits_per_char(value) >= 3.5:
            findings.append(_finding(path, _line_for(text, match.start(1)), "high_entropy_secret_assignment"))
    return findings


def _archive_hash(path: Path | None) -> str | None:
    if path is None or not path.exists() or not path.is_file():
        return None
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Conservative secret scan for source and bounded generated artifacts.")
    parser.add_argument("paths", nargs="*", type=Path, default=[Path("src"), Path("tests"), Path("scripts"), Path("docs")])
    parser.add_argument("--max-file-bytes", type=int, default=2_000_000)
    parser.add_argument(
        "--generated-output",
        action="store_true",
        help="Annotate the result as a generated-output/archive pre-share scan.",
    )
    parser.add_argument("--archive-path", type=Path, help="Optional archive path to hash in generated-output reports.")
    parser.add_argument("--deleted-artifact-count", type=int, default=0)
    args = parser.parse_args(argv)

    findings: list[dict[str, object]] = []
    scanned_files: list[Path] = []
    for root in args.paths:
        if not root.exists():
            continue
        if root.is_file():
            scanned_files.append(root)
            findings.extend(_scan_file(root))
            continue
        for path in _iter_files(root, max_bytes=max(1, args.max_file_bytes)):
            scanned_files.append(path)
            findings.extend(_scan_file(path))

    archive_hash = _archive_hash(args.archive_path)
    result: dict[str, object] = {
        "secret_scan_passed": not findings,
        "findings": findings,
        "scan_scope": [str(path) for path in args.paths],
        "scanned_file_count": len(scanned_files),
        "finding_count": len(findings),
        "redaction_status": "finding_values_redacted" if findings else "no_findings",
    }
    if args.generated_output:
        result.update(
            {
                "generated_output_scan": True,
                "archive_path": str(args.archive_path) if args.archive_path else None,
                "archive_sha256": archive_hash,
                "deleted_artifact_count": max(0, args.deleted_artifact_count),
            }
        )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
