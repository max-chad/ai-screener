from __future__ import annotations

import importlib.util
import json
from pathlib import Path


def _load_module():
    script = Path(__file__).resolve().parents[2] / "scripts" / "analyze_money_readiness_snapshot.py"
    spec = importlib.util.spec_from_file_location("analyze_money_readiness_snapshot", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_money_readiness_snapshot_surfaces_fee_provenance_blockers(tmp_path) -> None:
    (tmp_path / "cross-venue-outcome-arbitrage-cycle-1.json").write_text(
        json.dumps(
            {
                "candidate_pair_count": 1,
                "fee_state_counts": {"market_fee": 1},
                "fee_provenance_ready": True,
                "fee_provenance_blocked_count": 0,
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "cross-venue-ev-cycle-1.json").write_text(
        json.dumps(
            {
                "ev_available_count": 0,
                "positive_after_cost_count": 0,
                "fee_state_counts": {"fallback_fee": 2},
                "fee_provenance_blocked_count": 2,
                "requires_fee_provenance": True,
            }
        ),
        encoding="utf-8",
    )

    summary = _load_module().build_summary(tmp_path)

    assert summary["cross_venue_outcome_arbitrage"]["fee_provenance_blocked_count"] == 0
    assert summary["cross_venue_ev"]["fee_provenance_blocked_count"] == 2
    assert summary["cross_venue_ev"]["requires_fee_provenance"] is True
