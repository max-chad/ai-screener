from __future__ import annotations

import json

import pytest

from src.live.heartbeat_watchdog import HeartbeatWatchdog, HeartbeatWatchdogConfig
from src.live.runtime_control_plane import (
    RUNTIME_CONTROL_PLANE_CAPABILITIES,
    RuntimeControlPlane,
    RuntimeOrderIntent,
)


def _intent(
    *,
    market_id: str = "m-safe",
    token_id: str = "tok-1",
    side: str = "buy",
    limit_price: float | None = 0.42,
    client_order_id: str = "cid-1",
    notional: float = 1.0,
) -> RuntimeOrderIntent:
    return RuntimeOrderIntent(
        market_id=market_id,
        token_id=token_id,
        side=side,
        limit_price=limit_price,
        client_order_id=client_order_id,
        notional=notional,
    )


def test_runtime_control_plane_capabilities_are_seeded() -> None:
    assert RUNTIME_CONTROL_PLANE_CAPABILITIES.open_order_dedupe is True
    assert RUNTIME_CONTROL_PLANE_CAPABILITIES.heartbeat_gate is True
    assert RUNTIME_CONTROL_PLANE_CAPABILITIES.cancel_replace_guard is True
    assert RUNTIME_CONTROL_PLANE_CAPABILITIES.cancel_all_guard is True
    assert RUNTIME_CONTROL_PLANE_CAPABILITIES.reconnect_reconciliation_guard is True
    assert RUNTIME_CONTROL_PLANE_CAPABILITIES.active_notional_cap_guard is True


def test_runtime_control_plane_blocks_equivalent_active_order_with_price_tolerance() -> None:
    control_plane = RuntimeControlPlane(limit_price_tolerance=0.001)
    control_plane.record_submitted(
        "ord-1",
        intent=_intent(limit_price=0.4204),
        notional=2.0,
        adapter_kind="target",
        observed_at=100.0,
    )

    decision = control_plane.evaluate_submit(_intent(limit_price=0.4208), now_ts=101.0)

    assert decision.allowed is False
    assert decision.reasons == ("equivalent_open_order_active",)


def test_runtime_control_plane_heartbeat_stale_blocks_submit() -> None:
    watchdog = HeartbeatWatchdog(
        config=HeartbeatWatchdogConfig(
            heartbeat_interval_seconds=5.0,
            heartbeat_ack_timeout_seconds=3.0,
            activity_degraded_after_seconds=2.0,
            activity_stale_after_seconds=10.0,
        )
    )
    watchdog.record_heartbeat_sent(sent_at=100.0, heartbeat_id="hb-1")
    control_plane = RuntimeControlPlane(heartbeat_watchdog=watchdog)

    decision = control_plane.evaluate_submit(_intent(), now_ts=104.5)

    assert decision.allowed is False
    assert decision.reasons == ("runtime_heartbeat_stale",)


def test_runtime_control_plane_readiness_blocks_without_heartbeat_watchdog() -> None:
    control_plane = RuntimeControlPlane()

    assert control_plane.readiness_blockers(now_ts=100.0) == ("runtime_heartbeat_missing",)


def test_runtime_control_plane_readiness_blocks_unknown_or_degraded_heartbeat() -> None:
    watchdog = HeartbeatWatchdog(
        config=HeartbeatWatchdogConfig(
            activity_degraded_after_seconds=2.0,
            activity_stale_after_seconds=10.0,
        )
    )
    control_plane = RuntimeControlPlane(heartbeat_watchdog=watchdog)

    assert control_plane.readiness_blockers(now_ts=100.0) == ("runtime_heartbeat_unknown",)
    watchdog.observe_channel_activity(observed_at=100.0, sequence=1)
    assert control_plane.readiness_blockers(now_ts=103.0) == ("runtime_heartbeat_degraded",)
    assert control_plane.readiness_blockers(now_ts=101.0) == ()


def test_runtime_control_plane_cancel_replace_blocks_until_cancel_terminal() -> None:
    control_plane = RuntimeControlPlane()
    control_plane.record_submitted(
        "ord-replace",
        intent=_intent(limit_price=0.47),
        notional=3.0,
        adapter_kind="target",
        observed_at=10.0,
    )

    control_plane.request_cancel_replace("ord-replace", observed_at=11.0)
    pending = control_plane.evaluate_submit(_intent(limit_price=0.47, client_order_id="cid-replace"), now_ts=12.0)
    control_plane.apply_reconcile("ord-replace", {"status": "canceled"}, observed_at=13.0)
    cleared = control_plane.evaluate_submit(_intent(limit_price=0.47, client_order_id="cid-replace"), now_ts=14.0)

    assert pending.allowed is False
    assert pending.reasons == ("cancel_replace_pending",)
    assert cleared.allowed is True
    assert cleared.reasons == ()


def test_runtime_control_plane_cancel_replace_blocks_changed_price_until_cancel_terminal() -> None:
    control_plane = RuntimeControlPlane()
    control_plane.record_submitted(
        "ord-reprice",
        intent=_intent(limit_price=0.47),
        notional=3.0,
        adapter_kind="target",
        observed_at=10.0,
    )

    control_plane.request_cancel_replace("ord-reprice", observed_at=11.0)
    pending = control_plane.evaluate_submit(_intent(limit_price=0.49, client_order_id="cid-reprice"), now_ts=12.0)
    control_plane.apply_reconcile("ord-reprice", {"status": "canceled"}, observed_at=13.0)
    cleared = control_plane.evaluate_submit(_intent(limit_price=0.49, client_order_id="cid-reprice"), now_ts=14.0)

    assert pending.allowed is False
    assert pending.reasons == ("cancel_replace_pending",)
    assert cleared.allowed is True
    assert cleared.reasons == ()


def test_runtime_control_plane_cancel_all_marks_every_active_order_cancel_requested() -> None:
    control_plane = RuntimeControlPlane()
    control_plane.record_submitted("ord-a", intent=_intent(token_id="tok-a"), notional=1.0, adapter_kind="target")
    control_plane.record_submitted("ord-b", intent=_intent(token_id="tok-b"), notional=1.0, adapter_kind="target")

    marked = control_plane.cancel_all(reason="shutdown", observed_at=50.0)

    assert marked == ("ord-a", "ord-b")
    assert control_plane.order_manager.get("ord-a").cancel_requested is True
    assert control_plane.order_manager.get("ord-b").cancel_requested is True
    assert control_plane.order_state_machine.get("ord-a").cancel_requested is True
    assert control_plane.order_state_machine.get("ord-b").cancel_requested is True


def test_runtime_control_plane_cancel_all_blocks_submits_until_all_orders_terminal() -> None:
    control_plane = RuntimeControlPlane()
    control_plane.record_submitted("ord-a", intent=_intent(token_id="tok-a", limit_price=0.42), notional=1.0, adapter_kind="target")
    control_plane.record_submitted("ord-b", intent=_intent(token_id="tok-b", limit_price=0.44), notional=1.0, adapter_kind="target")

    control_plane.cancel_all(reason="shutdown", observed_at=50.0)
    blocked = control_plane.evaluate_submit(_intent(token_id="tok-a", limit_price=0.49), now_ts=51.0)
    control_plane.apply_reconcile("ord-a", {"status": "canceled"}, observed_at=52.0)
    still_blocked = control_plane.evaluate_submit(_intent(token_id="tok-c", limit_price=0.49), now_ts=53.0)
    control_plane.apply_reconcile("ord-b", {"status": "filled"}, observed_at=54.0)
    cleared = control_plane.evaluate_submit(_intent(token_id="tok-c", limit_price=0.49), now_ts=55.0)

    assert blocked.allowed is False
    assert blocked.reasons == ("cancel_all_pending",)
    assert still_blocked.allowed is False
    assert still_blocked.reasons == ("cancel_all_pending",)
    assert cleared.allowed is True
    assert cleared.reasons == ()


def test_runtime_control_plane_blocks_submit_when_active_notional_caps_would_be_exceeded() -> None:
    control_plane = RuntimeControlPlane(
        max_active_notional=3.0,
        max_active_market_notional=2.5,
    )
    control_plane.record_submitted(
        "ord-a",
        intent=_intent(token_id="tok-a", notional=2.0),
        notional=2.0,
        adapter_kind="target",
    )

    decision = control_plane.evaluate_submit(_intent(token_id="tok-b", limit_price=0.44, notional=1.1))

    assert decision.allowed is False
    assert decision.reasons == (
        "active_notional_cap_exceeded",
        "active_market_notional_cap_exceeded",
    )


def test_runtime_control_plane_active_notional_caps_ignore_terminal_orders() -> None:
    control_plane = RuntimeControlPlane(max_active_notional=3.0, max_active_market_notional=2.5)
    control_plane.record_submitted(
        "ord-a",
        intent=_intent(token_id="tok-a", notional=2.0),
        notional=2.0,
        adapter_kind="target",
    )
    control_plane.apply_reconcile("ord-a", {"status": "filled"}, observed_at=10.0)

    decision = control_plane.evaluate_submit(_intent(token_id="tok-b", limit_price=0.44, notional=2.5))

    assert decision.allowed is True
    assert decision.reasons == ()


def test_runtime_control_plane_reconnect_sync_blocks_and_clears_after_reconcile() -> None:
    control_plane = RuntimeControlPlane()
    control_plane.record_submitted("ord-sync", intent=_intent(), notional=1.0, adapter_kind="target")

    control_plane.mark_reconnect_required()
    blocked = control_plane.evaluate_submit(_intent(token_id="tok-2"), now_ts=20.0)
    control_plane.complete_reconnect_sync({"ord-sync": {"status": "filled"}}, observed_at=21.0)
    cleared = control_plane.evaluate_submit(_intent(token_id="tok-2"), now_ts=22.0)

    assert blocked.allowed is False
    assert blocked.reasons == ("runtime_reconnect_sync_required",)
    assert control_plane.order_manager.get("ord-sync").terminal is True
    assert control_plane.order_state_machine.get("ord-sync").terminal is True
    assert cleared.allowed is True
    assert cleared.reasons == ()


def test_runtime_control_plane_reconnect_sync_stays_blocked_until_all_active_orders_reconciled() -> None:
    control_plane = RuntimeControlPlane()
    control_plane.record_submitted("ord-sync-a", intent=_intent(token_id="tok-a"), notional=1.0, adapter_kind="target")
    control_plane.record_submitted("ord-sync-b", intent=_intent(token_id="tok-b"), notional=1.0, adapter_kind="target")

    control_plane.mark_reconnect_required()
    control_plane.complete_reconnect_sync({"ord-sync-a": {"status": "filled"}}, observed_at=21.0)
    still_blocked = control_plane.evaluate_submit(_intent(token_id="tok-c"), now_ts=22.0)
    control_plane.complete_reconnect_sync({"ord-sync-b": {"status": "canceled"}}, observed_at=23.0)
    cleared = control_plane.evaluate_submit(_intent(token_id="tok-c"), now_ts=24.0)

    assert control_plane.order_manager.get("ord-sync-a").terminal is True
    assert control_plane.order_manager.get("ord-sync-b").terminal is True
    assert still_blocked.allowed is False
    assert still_blocked.reasons == ("runtime_reconnect_sync_required",)
    assert cleared.allowed is True
    assert cleared.reasons == ()


def test_runtime_control_plane_reconnect_sync_clears_after_incremental_open_snapshot() -> None:
    control_plane = RuntimeControlPlane()
    control_plane.record_submitted("ord-sync-open", intent=_intent(token_id="tok-a"), notional=1.0, adapter_kind="target")
    control_plane.record_submitted("ord-sync-done", intent=_intent(token_id="tok-b"), notional=1.0, adapter_kind="target")

    control_plane.mark_reconnect_required()
    control_plane.complete_reconnect_sync({"ord-sync-open": {"status": "open"}}, observed_at=21.0)
    still_blocked = control_plane.evaluate_submit(_intent(token_id="tok-c"), now_ts=22.0)
    control_plane.complete_reconnect_sync({"ord-sync-done": {"status": "filled"}}, observed_at=23.0)
    cleared = control_plane.evaluate_submit(_intent(token_id="tok-c"), now_ts=24.0)

    assert control_plane.order_manager.get("ord-sync-open").terminal is False
    assert control_plane.order_manager.get("ord-sync-done").terminal is True
    assert still_blocked.allowed is False
    assert still_blocked.reasons == ("runtime_reconnect_sync_required",)
    assert cleared.allowed is True
    assert cleared.reasons == ()



def test_runtime_control_plane_required_missing_ledger_blocks_recovery(tmp_path) -> None:
    missing_path = tmp_path / "missing_pre_submit_intents.jsonl"
    control_plane = RuntimeControlPlane()

    summary = control_plane.recover_pre_submit_intents(missing_path, observed_at=123.0, require_existing=True)

    assert summary.blockers == ("pre_submit_intent_recovery_store_missing",)
    assert control_plane.readiness_blockers(now_ts=124.0) == (
        "runtime_heartbeat_missing",
        "pre_submit_intent_recovery_store_missing",
    )

def test_runtime_control_plane_recovers_submitted_intents_from_durable_ledger(tmp_path) -> None:
    intent_path = tmp_path / "pre_submit_intents.jsonl"
    rows = [
        {
            "type": "pre_submit_intent",
            "version": 1,
            "status": "pending",
            "fingerprint": "fp-1",
            "intent": {
                "adapter_kind": "target",
                "client_order_id": "cid-recovered",
                "limit_price": 0.42,
                "market_id": "m-safe",
                "notional": 3.5,
                "side": "buy",
                "size": None,
                "token_id": "tok-1",
            },
        },
        {
            "type": "pre_submit_intent_status",
            "version": 1,
            "client_order_id": "cid-recovered",
            "status": "submitted",
            "order_id": "ord-recovered",
            "terminal": False,
            "status_sequence": 1,
        },
    ]
    intent_path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    control_plane = RuntimeControlPlane()

    summary = control_plane.recover_pre_submit_intents(intent_path, observed_at=123.0)
    decision = control_plane.evaluate_submit(_intent(client_order_id="cid-new", notional=1.0), now_ts=124.0)

    assert summary.recovered_intent_count == 1
    assert summary.recovered_submitted_order_count == 1
    assert summary.pending_unresolved_intent_count == 0
    assert summary.terminal_intent_count == 0
    assert summary.blockers == ("runtime_recovered_intents_require_reconcile",)
    assert control_plane.order_manager.get("ord-recovered") is not None
    assert control_plane.order_state_machine.get("ord-recovered").state == "submitted"
    assert control_plane.readiness_blockers(now_ts=124.0) == (
        "runtime_heartbeat_missing",
        "runtime_recovered_intents_require_reconcile",
    )
    assert decision.allowed is False
    assert decision.reasons == ("equivalent_open_order_active",)


def test_runtime_control_plane_recovery_surfaces_pending_and_malformed_ledger_blockers(tmp_path) -> None:
    intent_path = tmp_path / "pre_submit_intents.jsonl"
    intent_path.write_text(
        json.dumps(
            {
                "type": "pre_submit_intent",
                "version": 1,
                "status": "pending",
                "fingerprint": "fp-pending",
                "intent": {
                    "adapter_kind": "target",
                    "client_order_id": "cid-pending",
                    "limit_price": 0.44,
                    "market_id": "m-safe",
                    "notional": 2.0,
                    "side": "buy",
                    "size": None,
                    "token_id": "tok-pending",
                },
            }
        )
        + "\n"
        + "{not-json\n"
    )
    control_plane = RuntimeControlPlane()

    summary = control_plane.recover_pre_submit_intents(intent_path, observed_at=123.0)

    assert summary.recovered_intent_count == 1
    assert summary.recovered_submitted_order_count == 0
    assert summary.pending_unresolved_intent_count == 1
    assert summary.malformed_row_count == 1
    assert summary.blockers == (
        "pre_submit_intent_recovery_malformed_rows",
        "submit_acceptance_uncertain",
    )
    assert control_plane.readiness_blockers(now_ts=124.0) == (
        "runtime_heartbeat_missing",
        "pre_submit_intent_recovery_malformed_rows",
        "submit_acceptance_uncertain",
    )



def test_runtime_control_plane_recovery_reads_ledger_under_shared_lock(monkeypatch, tmp_path) -> None:
    from contextlib import contextmanager
    import src.live.runtime_control_plane as runtime_control_plane_module

    observed_modes: list[str] = []

    @contextmanager
    def _recording_lock(handle, mode: str):
        observed_modes.append(mode)
        yield

    monkeypatch.setattr(runtime_control_plane_module, "advisory_file_lock", _recording_lock)
    intent_path = tmp_path / "pre_submit_intents.jsonl"
    intent_path.write_text(
        json.dumps(
            {
                "type": "pre_submit_intent",
                "version": 1,
                "status": "pending",
                "fingerprint": "fp-terminal",
                "intent": {
                    "adapter_kind": "target",
                    "client_order_id": "cid-terminal",
                    "limit_price": 0.42,
                    "market_id": "m-safe",
                    "notional": 3.5,
                    "side": "buy",
                    "size": None,
                    "token_id": "tok-1",
                },
            }
        )
        + "\n"
        + json.dumps(
            {
                "type": "pre_submit_intent_status",
                "version": 1,
                "client_order_id": "cid-terminal",
                "status": "filled",
                "order_id": "ord-terminal",
                "terminal": True,
                "status_sequence": 1,
            }
        )
        + "\n"
    )
    control_plane = RuntimeControlPlane()

    summary = control_plane.recover_pre_submit_intents(intent_path, observed_at=123.0)

    assert observed_modes == ["shared"]
    assert summary.terminal_intent_count == 1
    assert summary.blockers == ()

def test_runtime_control_plane_record_and_reconcile_keep_manager_and_state_machine_consistent() -> None:
    control_plane = RuntimeControlPlane()

    control_plane.record_submitted(
        "ord-consistent",
        intent=_intent(side="sell", limit_price=0.61),
        notional=4.0,
        adapter_kind="target",
        observed_at=200.0,
    )
    reconciled = control_plane.apply_reconcile("ord-consistent", {"status": "open"}, observed_at=201.0)

    managed = control_plane.order_manager.get("ord-consistent")
    snapshot = control_plane.order_state_machine.get("ord-consistent")

    assert reconciled.order.order_id == "ord-consistent"
    assert reconciled.state.order_id == "ord-consistent"
    assert managed.lifecycle_state == "open"
    assert snapshot.state == "open"
    assert snapshot.updated_at == pytest.approx(201.0)


def test_runtime_control_plane_recovery_blocks_conflicting_intent_fingerprints(tmp_path) -> None:
    intent_path = tmp_path / "pre_submit_intents.jsonl"
    base_intent = {
        "adapter_kind": "target",
        "client_order_id": "cid-conflict",
        "limit_price": 0.42,
        "market_id": "m-safe",
        "notional": 2.0,
        "side": "buy",
        "size": None,
        "token_id": "tok-1",
    }
    changed_intent = dict(base_intent, limit_price=0.43)
    rows = [
        {"type": "pre_submit_intent", "version": 1, "status": "pending", "fingerprint": "fp-a", "intent": base_intent},
        {"type": "pre_submit_intent", "version": 1, "status": "pending", "fingerprint": "fp-b", "intent": changed_intent},
    ]
    intent_path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    control_plane = RuntimeControlPlane()

    summary = control_plane.recover_pre_submit_intents(intent_path, observed_at=123.0)

    assert "pre_submit_intent_recovery_conflicting_fingerprints" in summary.blockers
    assert "pre_submit_intent_recovery_conflicting_fingerprints" in control_plane.readiness_blockers(now_ts=124.0)


def test_runtime_control_plane_recovery_blocks_ambiguous_status_sequence(tmp_path) -> None:
    intent_path = tmp_path / "pre_submit_intents.jsonl"
    intent = {
        "adapter_kind": "target",
        "client_order_id": "cid-seq",
        "limit_price": 0.42,
        "market_id": "m-safe",
        "notional": 2.0,
        "side": "buy",
        "size": None,
        "token_id": "tok-1",
    }
    rows = [
        {"type": "pre_submit_intent", "version": 1, "status": "pending", "fingerprint": "fp-seq", "intent": intent},
        {"type": "pre_submit_intent_status", "version": 1, "client_order_id": "cid-seq", "status": "submitted", "order_id": "ord-seq", "terminal": False},
        {"type": "pre_submit_intent_status", "version": 1, "client_order_id": "cid-seq", "status": "filled", "order_id": "ord-seq", "terminal": True},
    ]
    intent_path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    control_plane = RuntimeControlPlane()

    summary = control_plane.recover_pre_submit_intents(intent_path, observed_at=123.0)

    assert "pre_submit_intent_recovery_ambiguous_status_sequence" in summary.blockers
    assert summary.recovered_submitted_order_count == 0
    assert "pre_submit_intent_recovery_ambiguous_status_sequence" in control_plane.readiness_blockers(now_ts=124.0)


def test_runtime_control_plane_recovery_uses_monotonic_status_sequence(tmp_path) -> None:
    intent_path = tmp_path / "pre_submit_intents.jsonl"
    intent = {
        "adapter_kind": "target",
        "client_order_id": "cid-sequenced",
        "limit_price": 0.42,
        "market_id": "m-safe",
        "notional": 2.0,
        "side": "buy",
        "size": None,
        "token_id": "tok-1",
    }
    rows = [
        {"type": "pre_submit_intent", "version": 1, "status": "pending", "fingerprint": "fp-sequenced", "intent": intent},
        {"type": "pre_submit_intent_status", "version": 1, "client_order_id": "cid-sequenced", "status": "submitted", "order_id": "ord-sequenced", "terminal": False, "status_sequence": 1},
        {"type": "pre_submit_intent_status", "version": 1, "client_order_id": "cid-sequenced", "status": "filled", "order_id": "ord-sequenced", "terminal": True, "status_sequence": 2},
    ]
    intent_path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    control_plane = RuntimeControlPlane()

    summary = control_plane.recover_pre_submit_intents(intent_path, observed_at=123.0)

    assert "pre_submit_intent_recovery_ambiguous_status_sequence" not in summary.blockers
    assert summary.terminal_intent_count == 1
    assert summary.recovered_submitted_order_count == 0


def test_runtime_control_plane_recovery_blocks_out_of_order_status_sequence(tmp_path) -> None:
    intent_path = tmp_path / "pre_submit_intents.jsonl"
    intent = {
        "adapter_kind": "target",
        "client_order_id": "cid-out-of-order",
        "limit_price": 0.42,
        "market_id": "m-safe",
        "notional": 2.0,
        "side": "buy",
        "size": None,
        "token_id": "tok-1",
    }
    rows = [
        {"type": "pre_submit_intent", "version": 1, "status": "pending", "fingerprint": "fp-out-of-order", "intent": intent},
        {"type": "pre_submit_intent_status", "version": 1, "client_order_id": "cid-out-of-order", "status": "filled", "order_id": "ord-out-of-order", "terminal": True, "status_sequence": 2},
        {"type": "pre_submit_intent_status", "version": 1, "client_order_id": "cid-out-of-order", "status": "submitted", "order_id": "ord-out-of-order", "terminal": False, "status_sequence": 1},
    ]
    intent_path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    control_plane = RuntimeControlPlane()

    summary = control_plane.recover_pre_submit_intents(intent_path, observed_at=123.0)

    assert "pre_submit_intent_recovery_ambiguous_status_sequence" in summary.blockers
    assert summary.recovered_submitted_order_count == 0


def test_runtime_control_plane_recovery_blocks_single_non_initial_status_sequence(tmp_path) -> None:
    intent_path = tmp_path / "pre_submit_intents.jsonl"
    intent = {
        "adapter_kind": "target",
        "client_order_id": "cid-single-bad-seq",
        "limit_price": 0.42,
        "market_id": "m-safe",
        "notional": 2.0,
        "side": "buy",
        "size": None,
        "token_id": "tok-1",
    }
    rows = [
        {"type": "pre_submit_intent", "version": 1, "status": "pending", "fingerprint": "fp-single-bad-seq", "intent": intent},
        {"type": "pre_submit_intent_status", "version": 1, "client_order_id": "cid-single-bad-seq", "status": "filled", "order_id": "ord-single-bad-seq", "terminal": True, "status_sequence": 2},
    ]
    intent_path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    control_plane = RuntimeControlPlane()

    summary = control_plane.recover_pre_submit_intents(intent_path, observed_at=123.0)

    assert "pre_submit_intent_recovery_ambiguous_status_sequence" in summary.blockers
    assert summary.terminal_intent_count == 0
