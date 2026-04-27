# Wide-data ingest hardening plan

## Goal

Make observe-only / paper-mode scans tolerate wider Polymarket discovery windows without turning one cycle into an opaque, unbounded REST crawl.

## Current finding

The `20k/200k/20k` observe-only run is not a hard deadlock: the process keeps doing HTTPS I/O against the CLOB API. The bottleneck is the ingest code path: every wide book probe currently calls the full bundle collector, which can issue trades, market-info, book, midpoint, price, and spread requests per market/token before any artifact is emitted.

## Non-goals

- No live-submit behavior changes.
- No promotion-threshold or risk-policy relaxation.
- No deployment/hotpatch in `/opt/ai-screener` from this PR by default.
- No removal of existing full bundle collection for narrow/default scans.

## Slice in PR #18

Keep the existing observe heartbeat work and add a conservative ingest slice:

1. In wide mode only (`discovery_limit` or `book_probe_limit` set), collect book-first / book-only bundles by default instead of full enrichment per probe.
2. Derive `midpoint`, `price`, and `spread` from the top of book when possible so downstream feature parsing still has price/spread signals without extra CLOB endpoints.
3. Add ingest/report telemetry for endpoint call counts and collection mode so cycle artifacts can explain request amplification.
4. Preserve legacy subclass/test behavior and full collection mode for normal narrow scans.

## Validation

- Targeted ingest tests for:
  - normal `collect_market_bundle()` remains full enrichment;
  - wide scans avoid `/trades`, `/markets/{condition}`, `/midpoint`, `/price`, `/spread` and call only `/book` per token;
  - wide scan reports endpoint counts and collection mode.
- Run repo checks: `./scripts/lint.sh`, `./scripts/test.sh`, `./scripts/build.sh`, `git diff --check`.
- Independent pre-commit review before committing.
