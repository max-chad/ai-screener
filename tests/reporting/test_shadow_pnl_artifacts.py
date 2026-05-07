from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from src.reporting.shadow_pnl_artifacts import build_shadow_pnl_rollup, load_shadow_trade_observations
from src.validation.profitability_scorecards import ProfitabilityScorecardConfig
from src.validation.shadow_pnl import ShadowTradeObservation, shadow_trade_observation_to_dict


def _observation(
    *,
    cycle_id: int,
    candidate_key: str,
    family: str,
    market_id: str,
    status: str = "observed",
    blocked_reasons: tuple[str, ...] = (),
    requested_notional: float = 2.0,
    executable_notional: float = 2.0,
    net_entry_edge_bps: float = 50.0,
    **extra: object,
) -> ShadowTradeObservation:
    data: dict[str, object] = dict(
        cycle_id=cycle_id,
        candidate_key=candidate_key,
        market_id=market_id,
        token_id=f"tok-{market_id}",
        family=family,
        trade_side="buy",
        observation_status=status,
        entry_price=0.5 if status == "observed" else None,
        simulated_fill_price=0.5 if status == "observed" else None,
        requested_notional=requested_notional,
        executable_notional=executable_notional,
        fee_notional=0.0,
        spread_slippage_bps=0.0,
        executable_edge_bps=net_entry_edge_bps,
        net_entry_edge_bps=net_entry_edge_bps,
        blocked_reasons=blocked_reasons,
        entry_ts=1_000.0 + cycle_id,
    )
    data.update(extra)
    return ShadowTradeObservation(**data)  # type: ignore[arg-type]


def _write_shadow_jsonl(path: Path, rows: list[ShadowTradeObservation]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(shadow_trade_observation_to_dict(row), ensure_ascii=False, sort_keys=True) + "\n")


def test_shadow_pnl_rollup_latest_n_family_market_capacity_and_edge_distribution(tmp_path: Path) -> None:
    rows = [
        _observation(cycle_id=1, candidate_key="k-1", family="fam-a", market_id="m-1", net_entry_edge_bps=10.0),
        _observation(cycle_id=2, candidate_key="k-2", family="fam-a", market_id="m-1", net_entry_edge_bps=30.0),
        _observation(
            cycle_id=3,
            candidate_key="k-3",
            family="fam-b",
            market_id="m-2",
            status="blocked",
            blocked_reasons=("missing_token_id",),
            executable_notional=0.0,
            net_entry_edge_bps=0.0,
        ),
        _observation(cycle_id=3, candidate_key="k-4", family="fam-b", market_id="m-3", net_entry_edge_bps=50.0),
    ]
    jsonl_path = tmp_path / "shadow_trade_observations.jsonl"
    _write_shadow_jsonl(jsonl_path, rows)

    selected = load_shadow_trade_observations(tmp_path, latest_n=2)
    rollup = build_shadow_pnl_rollup(selected, min_family_observations=2).to_dict()

    assert rollup["selected_cycle_ids"] == [2, 3]
    assert rollup["shadow_observation_count"] == 3
    assert rollup["trade_candidate_count"] == 2
    assert rollup["blocked_count"] == 1
    assert rollup["blocked_reason_counts"] == {"missing_token_id": 1}
    assert rollup["capacity_summary"] == {
        "requested_notional": 6.0,
        "executable_notional": 4.0,
        "executable_notional_share": 0.666667,
    }
    assert rollup["entry_edge_distribution"] == {
        "count": 2,
        "min": 30.0,
        "p25": 30.0,
        "median": 40.0,
        "p75": 50.0,
        "max": 50.0,
        "mean": 40.0,
    }
    assert [row["family"] for row in rollup["family_rollups"]] == ["fam-a", "fam-b"]
    assert rollup["family_rollups"][0] | {
        "family": "fam-a",
        "observation_count": 1,
        "trade_candidate_count": 1,
        "blocked_count": 0,
        "requested_notional": 2.0,
        "executable_notional": 2.0,
        "mean_net_entry_edge_bps": 30.0,
    } == rollup["family_rollups"][0]
    assert rollup["family_rollups"][0]["sample_count"] == 1
    assert rollup["family_rollups"][0]["mean_markout_5m_bps"] == 0.0
    assert rollup["family_rollups"][1]["family"] == "fam-b"
    assert rollup["family_rollups"][1]["observation_count"] == 2
    assert rollup["family_rollups"][1]["blocked_count"] == 1
    assert rollup["family_rollups"][1]["mean_net_entry_edge_bps"] == 50.0
    assert rollup["market_rollups"][0]["market_id"] == "m-1"
    assert rollup["thin_evidence_families"] == ["fam-a"]
    assert rollup["execution_replay_summary"] | {
        "execution_replay_version": 1,
        "execution_replay_advisory_only": True,
        "execution_replay_not_for_runtime_policy": True,
        "execution_replay_total_count": 3,
    } == rollup["execution_replay_summary"]



def test_shadow_pnl_rollup_includes_trusted_market_category_summary() -> None:
    rows = [
        _observation(
            cycle_id=1,
            candidate_key="k-pol-1",
            family="fam-a",
            market_id="m-pol-1",
            market_category="Politics",
            market_category_source="polymarket_tags",
            market_tags="Politics,Elections",
            requested_notional=4.0,
            executable_notional=4.0,
            net_entry_edge_bps=30.0,
            markout_5m_bps=100.0,
            markout_status_by_horizon=(("5m", "observed"),),
            resolution_status="resolved",
            net_resolution_pnl=1.2,
            resolved_win_loss="win",
        ),
        _observation(
            cycle_id=2,
            candidate_key="k-pol-2",
            family="fam-a",
            market_id="m-pol-2",
            market_category="Politics",
            market_category_source="polymarket_tags",
            market_tags="Politics",
            requested_notional=4.0,
            executable_notional=2.0,
            net_entry_edge_bps=10.0,
            status="blocked",
            blocked_reasons=("quote_stale",),
        ),
        _observation(
            cycle_id=3,
            candidate_key="k-missing",
            family="fam-b",
            market_id="m-missing",
            requested_notional=2.0,
            executable_notional=2.0,
            net_entry_edge_bps=5.0,
        ),
    ]

    rollup = build_shadow_pnl_rollup(rows).to_dict()

    assert rollup["category_rollups"] == [
        {
            "market_category": "Politics",
            "market_category_source": "polymarket_tags",
            "observation_count": 2,
            "trade_candidate_count": 1,
            "market_count": 2,
            "replay_row_count": 2,
            "replay_fill_qualified_count": 1,
            "replay_markout_eligible_count": 1,
            "fill_qualified_count": 1,
            "independent_cycle_count": 1,
            "independent_day_count": 1,
            "market_family_count": 1,
            "mean_net_entry_edge_bps": 30.0,
            "mean_net_resolution_pnl": 1.2,
            "lower_confidence_bound_net_pnl": None,
            "blocked_reason_counts": {"quote_stale": 1},
            "advisory_only": True,
            "not_for_runtime_policy": True,
        },
        {
            "market_category": "unknown",
            "market_category_source": "missing",
            "observation_count": 1,
            "trade_candidate_count": 1,
            "market_count": 1,
            "replay_row_count": 1,
            "replay_fill_qualified_count": 1,
            "replay_markout_eligible_count": 0,
            "fill_qualified_count": 1,
            "independent_cycle_count": 1,
            "independent_day_count": 1,
            "market_family_count": 1,
            "mean_net_entry_edge_bps": 5.0,
            "mean_net_resolution_pnl": None,
            "lower_confidence_bound_net_pnl": None,
            "blocked_reason_counts": {},
            "advisory_only": True,
            "not_for_runtime_policy": True,
        },
    ]

def test_shadow_pnl_rollup_labels_sparse_high_conviction_strategy_taxonomy() -> None:
    rows = [
        _observation(
            cycle_id=1,
            candidate_key="whale-politics-1",
            family="politics-whale",
            market_id="election-1",
            market_category="politics",
            market_category_source="polymarket_tags",
            requested_notional=10.0,
            executable_notional=10.0,
            net_entry_edge_bps=250.0,
            resolution_status="resolved",
            net_resolution_pnl=5.0,
            resolved_win_loss="win",
        ),
        _observation(
            cycle_id=2,
            candidate_key="whale-politics-2",
            family="politics-whale",
            market_id="election-1",
            market_category="politics",
            market_category_source="polymarket_tags",
            requested_notional=10.0,
            executable_notional=10.0,
            net_entry_edge_bps=200.0,
            resolution_status="resolved",
            net_resolution_pnl=4.0,
            resolved_win_loss="win",
        ),
    ]

    rollup = build_shadow_pnl_rollup(rows).to_dict()

    assert rollup["strategy_taxonomy_schema_version"] == "strategy_taxonomy_v1"
    assert rollup["strategy_taxonomy_advisory_only"] is True
    assert rollup["strategy_taxonomy_not_for_runtime_policy"] is True
    assert rollup["strategy_taxonomy_rows"] == [
        {
            "family": "politics-whale",
            "strategy_taxonomy_label": "high_conviction_sparse",
            "dominant_category": "politics",
            "dominant_category_share": 1.0,
            "category_count": 1,
            "category_entropy": 0.0,
            "qualified_rows_by_category": {"politics": 2},
            "edge_lcb_by_category": {"politics": 176.0},
            "segment_stability_blockers": [],
            "fill_qualified_count": 2,
            "independent_cycle_count": 2,
            "independent_day_count": 1,
            "market_family_count": 1,
            "mean_net_entry_edge_bps": 225.0,
            "mean_net_resolution_pnl": 4.5,
            "taxonomy_inputs": {
                "high_category_concentration": True,
                "low_fill_qualified_count": True,
                "high_per_observation_edge_or_pnl": True,
                "high_volume_repeatability": False,
                "broad_cross_category": False,
                "anti_middle_unstable": False,
            },
            "advisory_only": True,
            "not_for_runtime_policy": True,
        }
    ]


def test_shadow_pnl_rollup_labels_systematic_and_cross_category_strategy_taxonomy() -> None:
    systematic_rows = [
        _observation(
            cycle_id=i,
            candidate_key=f"sports-system-{i}",
            family="sports-system",
            market_id=f"nba-{i % 4}",
            market_category="sports",
            market_category_source="polymarket_tags",
            net_entry_edge_bps=20.0,
            resolution_status="resolved",
            net_resolution_pnl=0.2,
            resolved_win_loss="win",
            entry_ts=86_400.0 * i,
        )
        for i in range(1, 13)
    ]
    broad_rows = [
        _observation(
            cycle_id=20 + i,
            candidate_key=f"broad-{i}",
            family="broad-scanner",
            market_id=f"broad-{i}",
            market_category=category,
            market_category_source="polymarket_tags",
            net_entry_edge_bps=45.0,
            resolution_status="pending",
            entry_ts=86_400.0 * (20 + i),
        )
        for i, category in enumerate(["sports", "crypto", "politics", "culture", "sports", "crypto"], start=1)
    ]

    rollup = build_shadow_pnl_rollup([*systematic_rows, *broad_rows]).to_dict()
    rows = {row["family"]: row for row in rollup["strategy_taxonomy_rows"]}

    assert rows["sports-system"]["strategy_taxonomy_label"] == "systematic_volume"
    assert rows["sports-system"]["dominant_category"] == "sports"
    assert rows["sports-system"]["dominant_category_share"] == 1.0
    assert rows["sports-system"]["fill_qualified_count"] == 12
    assert rows["sports-system"]["market_family_count"] == 4
    assert rows["sports-system"]["taxonomy_inputs"]["high_volume_repeatability"] is True

    assert rows["broad-scanner"]["strategy_taxonomy_label"] == "cross_category_broad"
    assert rows["broad-scanner"]["dominant_category_share"] == 0.333333
    assert rows["broad-scanner"]["category_count"] == 4
    assert rows["broad-scanner"]["taxonomy_inputs"]["broad_cross_category"] is True


def test_shadow_pnl_rollup_flags_unstable_anti_middle_category_sampling() -> None:
    rows = [
        _observation(
            cycle_id=i,
            candidate_key=f"middle-{i}",
            family="middle-scanner",
            market_id=f"middle-{i}",
            market_category=category,
            market_category_source="polymarket_tags",
            net_entry_edge_bps=edge,
            resolution_status="resolved",
            net_resolution_pnl=0.25,
            resolved_win_loss="win",
            entry_ts=86_400.0 * i,
        )
        for i, (category, edge) in enumerate(
            [
                ("sports", 80.0),
                ("sports", -20.0),
                ("crypto", 70.0),
                ("crypto", -30.0),
                ("politics", 60.0),
                ("culture", 50.0),
            ],
            start=1,
        )
    ]

    rollup = build_shadow_pnl_rollup(rows).to_dict()
    [taxonomy] = rollup["strategy_taxonomy_rows"]

    assert taxonomy["family"] == "middle-scanner"
    assert taxonomy["strategy_taxonomy_label"] == "cross_category_broad"
    assert taxonomy["category_entropy"] == 1.918296
    assert taxonomy["qualified_rows_by_category"] == {
        "crypto": 2,
        "culture": 1,
        "politics": 1,
        "sports": 2,
    }
    assert taxonomy["edge_lcb_by_category"] == {
        "crypto": -78.0,
        "culture": None,
        "politics": None,
        "sports": -68.0,
    }
    assert taxonomy["segment_stability_blockers"] == [
        "global_sample_spread_across_categories",
        "no_category_min_qualified_rows",
        "no_category_positive_edge_lcb",
        "global_mean_exceeds_stable_subsegment_lcb",
    ]
    assert taxonomy["taxonomy_inputs"]["anti_middle_unstable"] is True


def test_shadow_pnl_loader_accepts_minimal_rows_and_direct_jsonl_path(tmp_path: Path) -> None:
    jsonl_path = tmp_path / "shadow_trade_observations.jsonl"
    jsonl_path.write_text(
        json.dumps(
            {
                "cycle_id": 42,
                "candidate_key": "minimal-key",
                "family": "fam-minimal",
                "market_id": "m-minimal",
                "token_id": "tok-minimal",
                "trade_side": "buy",
                "observation_status": "blocked",
                "blocked_reasons": ["missing_reference_price"],
            },
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )

    loaded = load_shadow_trade_observations(jsonl_path)
    rollup = build_shadow_pnl_rollup(loaded).to_dict()

    assert len(loaded) == 1
    assert loaded[0].candidate_key == "minimal-key"
    assert loaded[0].requested_notional == 0.0
    assert rollup["selected_cycle_ids"] == [42]
    assert rollup["blocked_reason_counts"] == {"missing_reference_price": 1}


def test_shadow_pnl_artifact_cli_is_read_only_and_deterministic(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    jsonl_path = tmp_path / "shadow_trade_observations.jsonl"
    _write_shadow_jsonl(
        jsonl_path,
        [
            _observation(cycle_id=10, candidate_key="k-10", family="fam-a", market_id="m-1"),
            _observation(cycle_id=11, candidate_key="k-11", family="fam-a", market_id="m-2", net_entry_edge_bps=60.0),
        ],
    )
    before = jsonl_path.read_text(encoding="utf-8")

    first = subprocess.run(
        [sys.executable, str(repo_root / "src/reporting/shadow_pnl_artifacts.py"), str(tmp_path), "--latest-n", "1"],
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    second = subprocess.run(
        [sys.executable, str(repo_root / "src/reporting/shadow_pnl_artifacts.py"), str(tmp_path), "--latest-n", "1"],
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    assert first.stderr == ""
    assert first.stdout == second.stdout
    assert jsonl_path.read_text(encoding="utf-8") == before
    payload = json.loads(first.stdout)
    assert payload["selected_cycle_ids"] == [11]
    assert payload["shadow_observation_count"] == 1



def test_shadow_pnl_rollup_includes_markout_and_resolution_metrics() -> None:
    rows = [
        _observation(
            cycle_id=1,
            candidate_key="k-win",
            family="fam-alpha",
            market_id="m-alpha",
            net_entry_edge_bps=20.0,
            markout_5m_bps=120.0,
            markout_30m_bps=80.0,
            markout_status_by_horizon=(
                ("5m", "observed"),
                ("30m", "observed"),
                ("2h", "pending"),
                ("24h", "pending"),
            ),
            resolution_status="resolved",
            net_resolution_pnl=1.25,
            resolved_win_loss="win",
        ),
        _observation(
            cycle_id=2,
            candidate_key="k-pending",
            family="fam-alpha",
            market_id="m-alpha",
            net_entry_edge_bps=40.0,
            markout_5m_bps=-20.0,
            markout_status_by_horizon=(
                ("5m", "observed"),
                ("30m", "pending"),
                ("2h", "pending"),
                ("24h", "pending"),
            ),
            resolution_status="pending",
        ),
        _observation(
            cycle_id=3,
            candidate_key="k-blocked",
            family="fam-alpha",
            market_id="m-alpha",
            status="blocked",
            blocked_reasons=("missing_reference_price",),
            executable_notional=0.0,
            net_entry_edge_bps=0.0,
            markout_5m_bps=9999.0,
            markout_status_by_horizon=(("5m", "observed"),),
        ),
    ]

    rollup = build_shadow_pnl_rollup(rows, min_family_observations=1).to_dict()
    family = rollup["family_rollups"][0]
    market = rollup["market_rollups"][0]

    assert family["family"] == "fam-alpha"
    assert family["sample_count"] == 2
    assert family["resolved_count"] == 1
    assert family["pending_count"] == 1
    assert family["mean_entry_edge_bps"] == 30.0
    assert family["mean_markout_5m_bps"] == 50.0
    assert family["markout_5m_observed_count"] == 2
    assert family["mean_markout_30m_bps"] == 80.0
    assert family["markout_30m_observed_count"] == 1
    assert family["mean_markout_2h_bps"] == 0.0
    assert family["markout_2h_observed_count"] == 0
    assert family["mean_net_resolution_pnl"] == 1.25
    assert family["median_net_resolution_pnl"] == 1.25
    assert family["win_rate"] == 1.0
    assert family["max_drawdown_proxy"] == 0.0
    assert market["market_id"] == "m-alpha"
    assert market["resolved_count"] == 1
    assert rollup["outcome_summary"] == {
        "resolved_count": 1,
        "pending_count": 1,
        "win_rate": 1.0,
        "mean_net_resolution_pnl": 1.25,
        "median_net_resolution_pnl": 1.25,
        "max_drawdown_proxy": 0.0,
    }
    assert rollup["markout_summary"]["5m"] == {"observed_count": 2, "mean_bps": 50.0}



def test_shadow_pnl_rollup_dedupes_enriched_append_only_rows_by_candidate_identity(tmp_path: Path) -> None:
    original = _observation(
        cycle_id=88,
        candidate_key="same-key",
        family="fam-dedupe",
        market_id="m-dedupe",
        net_entry_edge_bps=10.0,
    )
    enriched = _observation(
        cycle_id=88,
        candidate_key="same-key",
        family="fam-dedupe",
        market_id="m-dedupe",
        net_entry_edge_bps=10.0,
        markout_5m_bps=55.0,
        markout_status_by_horizon=(("5m", "observed"),),
        resolution_status="resolved",
        net_resolution_pnl=0.75,
        resolved_win_loss="win",
    )
    jsonl_path = tmp_path / "shadow_trade_observations.jsonl"
    _write_shadow_jsonl(jsonl_path, [original, enriched])

    loaded = load_shadow_trade_observations(tmp_path)
    rollup = build_shadow_pnl_rollup([original, enriched]).to_dict()

    assert len(loaded) == 1
    assert loaded[0].markout_5m_bps == 55.0
    assert rollup["shadow_observation_count"] == 1
    assert rollup["trade_candidate_count"] == 1
    assert rollup["capacity_summary"]["requested_notional"] == 2.0
    assert rollup["markout_summary"]["5m"] == {"observed_count": 1, "mean_bps": 55.0}
    assert rollup["outcome_summary"]["resolved_count"] == 1



def test_shadow_pnl_rollup_includes_family_profitability_advisory_fields() -> None:
    rows = [
        *[
            _observation(
                cycle_id=i,
                candidate_key=f"good-{i}",
                family="fam-good",
                market_id="m-good",
                net_entry_edge_bps=40.0,
                markout_5m_bps=80.0,
                markout_status_by_horizon=(("5m", "observed"),),
                resolution_status="resolved",
                net_resolution_pnl=1.0,
                resolved_win_loss="win",
            )
            for i in range(1, 5)
        ],
        *[
            _observation(
                cycle_id=i,
                candidate_key=f"bad-{i}",
                family="fam-bad",
                market_id="m-bad",
                net_entry_edge_bps=-20.0,
                markout_5m_bps=-50.0,
                markout_status_by_horizon=(("5m", "observed"),),
                resolution_status="resolved",
                net_resolution_pnl=-1.0,
                resolved_win_loss="loss",
            )
            for i in range(1, 5)
        ],
        _observation(
            cycle_id=1,
            candidate_key="thin-1",
            family="fam-thin",
            market_id="m-thin",
            net_entry_edge_bps=100.0,
            markout_5m_bps=100.0,
            markout_status_by_horizon=(("5m", "observed"),),
            resolution_status="resolved",
            net_resolution_pnl=2.0,
            resolved_win_loss="win",
        ),
    ]

    rollup = build_shadow_pnl_rollup(
        rows,
        min_family_observations=1,
        profitability_config=ProfitabilityScorecardConfig(
            min_shadow_trade_candidates=4,
            min_resolved_or_markout_samples=4,
            intended_live_order_size=1.0,
            max_drawdown_risk_cap=10.0,
            live_readiness_blockers=(),
        ),
    ).to_dict()

    assert rollup["profitability_scorecard_schema_version"] == "family_profitability_scorecard_v1"
    assert rollup["profitability_advisory_only"] is True
    assert rollup["candidate_live_canary_families"] == ["fam-good"]
    assert rollup["negative_edge_kill_families"] == ["fam-bad"]
    assert rollup["insufficient_evidence_families"] == ["fam-thin"]
    assert [row["family"] for row in rollup["family_profitability_scorecards"]] == ["fam-good", "fam-bad", "fam-thin"]
    assert rollup["family_profitability_scorecards"][0]["recommended_action"] == "advisory_candidate_live_canary_review"
    assert rollup["family_profitability_scorecards"][0]["advisory_only"] is True
    assert rollup["family_profitability_scorecards"][0]["not_for_runtime_policy"] is True
    assert rollup["family_profitability_scorecards"][0]["gate_failures"] == []
    assert rollup["shadow_observation_count"] == 9
    assert rollup["outcome_summary"]["resolved_count"] == 9


def test_shadow_pnl_rollup_defaults_to_readiness_not_evaluated_for_canary_gate() -> None:
    rows = [
        _observation(
            cycle_id=i,
            candidate_key=f"good-{i}",
            family="fam-good",
            market_id="m-good",
            net_entry_edge_bps=40.0,
            markout_5m_bps=80.0,
            markout_status_by_horizon=(("5m", "observed"),),
            resolution_status="resolved",
            net_resolution_pnl=1.0,
            resolved_win_loss="win",
        )
        for i in range(1, 5)
    ]

    rollup = build_shadow_pnl_rollup(
        rows,
        min_family_observations=1,
        profitability_config=ProfitabilityScorecardConfig(
            min_shadow_trade_candidates=4,
            min_resolved_or_markout_samples=4,
            intended_live_order_size=1.0,
            max_drawdown_risk_cap=10.0,
        ),
    ).to_dict()

    assert rollup["candidate_live_canary_families"] == []
    assert rollup["positive_watch_families"] == ["fam-good"]
    assert rollup["family_profitability_scorecards"][0]["profitability_label"] == "positive_watch"
    assert "live_readiness_clear" in rollup["family_profitability_scorecards"][0]["gate_failures"]


def test_shadow_pnl_rollup_includes_window_stability_advisory_fields() -> None:
    rows = [
        _observation(
            cycle_id=cycle_id,
            candidate_key=f"stable-{cycle_id}-{idx}",
            family="fam-stable",
            market_id="m-stable",
            markout_5m_bps=60.0,
            markout_status_by_horizon=(("5m", "observed"),),
            resolution_status="resolved",
            net_resolution_pnl=1.0 + 0.1 * cycle_id,
            resolved_win_loss="win",
        )
        for cycle_id in (1, 2, 3)
        for idx in (1, 2)
    ]

    rollup = build_shadow_pnl_rollup(
        rows,
        min_family_observations=1,
        profitability_config=ProfitabilityScorecardConfig(
            min_shadow_trade_candidates=6,
            min_resolved_or_markout_samples=6,
            intended_live_order_size=1.0,
            max_drawdown_risk_cap=10.0,
            live_readiness_blockers=(),
        ),
        stability_window_cycle_count=1,
        stability_min_windows=3,
        stability_min_resolved_or_markout_samples_per_window=2,
        stability_min_resolved_pnl_samples_per_window=2,
    ).to_dict()

    assert rollup["window_stability_schema_version"] == "family_profitability_window_stability_v1"
    assert rollup["window_stability_advisory_only"] is True
    assert rollup["window_stability_not_for_runtime_policy"] is True
    assert rollup["stable_positive_net_pnl_families"] == ["fam-stable"]
    [stable] = rollup["family_window_stability_scorecards"]
    assert stable["family"] == "fam-stable"
    assert stable["stability_label"] == "stable_positive"
    assert stable["window_count"] == 3
    assert stable["material_window_count"] == 3
    assert stable["advisory_only"] is True
    assert stable["not_for_runtime_policy"] is True
    assert json.loads(json.dumps(rollup, allow_nan=False)) == rollup


def test_shadow_pnl_rollup_includes_forecast_policy_shadow_pnl_counterfactual_fields() -> None:
    rows = [
        _observation(
            cycle_id=1,
            candidate_key="current-win",
            family="fam-good",
            market_id="m-good",
            markout_5m_bps=50.0,
            markout_status_by_horizon=(("5m", "observed"),),
            resolution_status="resolved",
            net_resolution_pnl=2.0,
            resolved_win_loss="win",
        ),
        _observation(
            cycle_id=2,
            candidate_key="hybrid-win",
            family="fam-good",
            market_id="m-good",
            markout_5m_bps=100.0,
            markout_status_by_horizon=(("5m", "observed"),),
            resolution_status="resolved",
            net_resolution_pnl=3.0,
            resolved_win_loss="win",
        ),
        _observation(
            cycle_id=3,
            candidate_key="market-drag",
            family="fam-drag",
            market_id="m-drag",
            markout_5m_bps=-80.0,
            markout_status_by_horizon=(("5m", "observed"),),
            resolution_status="resolved",
            net_resolution_pnl=-2.0,
            resolved_win_loss="loss",
        ),
    ]

    rollup = build_shadow_pnl_rollup(
        rows,
        min_family_observations=1,
        forecast_policy_memberships={
            "current-win": ("current_policy", "no_forecast_gate", "market_prior_only", "hybrid_forecast"),
            "hybrid-win": ("no_forecast_gate", "family_only_forecast_gate", "hybrid_forecast"),
            "market-drag": ("no_forecast_gate", "market_prior_only"),
        },
    ).to_dict()

    assert rollup["forecast_policy_pnl_counterfactual_advisory_only"] is True
    assert rollup["forecast_policy_pnl_counterfactual_not_for_runtime_policy"] is True
    assert rollup["current_policy_shadow_pnl"]["total_net_resolution_pnl"] == 2.0
    assert rollup["no_forecast_gate_shadow_pnl"]["total_net_resolution_pnl"] == 3.0
    assert rollup["family_only_forecast_gate_shadow_pnl"]["total_net_resolution_pnl"] == 3.0
    assert rollup["market_prior_only_shadow_pnl"]["total_net_resolution_pnl"] == 0.0
    assert rollup["hybrid_forecast_shadow_pnl"]["total_net_resolution_pnl"] == 5.0
