"""Deterministic mocked unit tests for read-only paper trading, snapshots, and reconciliation."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from pydantic import ValidationError

from bitget_lab.catalog import load_lab_config
from bitget_lab.data import ONE_HOUR_MS
from bitget_lab.engine import ExecutionConfig, FundingEvent, OHLCVBar
from bitget_lab.paper import (
    ObservedMarketSnapshot,
    PaperTradingConfig,
    PaperTradingSession,
    load_paper_snapshot,
)
from bitget_lab.risk import ContractSpec, CostModelConfig, ExitManagementConfig, StopModelConfig

BASE_UTC_MS = 1_767_225_600_000
REPO_ROOT = Path(__file__).resolve().parents[1]


def _synthetic_1h_bars(n: int = 120) -> list[OHLCVBar]:
    bars: list[OHLCVBar] = []
    px = 100.0
    for i in range(n):
        ts = BASE_UTC_MS + i * ONE_HOUR_MS
        wave = 2.5 * math.sin(i * 0.28) + 1.0 * math.cos(i * 0.12)
        o = px
        c = max(10.0, px + wave)
        h = max(o, c) + 0.9
        lo = max(1.0, min(o, c) - 0.9)
        bars.append(
            OHLCVBar(
                timestamp_ms=ts,
                close_timestamp_ms=ts + ONE_HOUR_MS,
                open=o,
                high=h,
                low=lo,
                close=c,
                volume=1000.0 + 150.0 * (i % 5),
                mark_open=o + 0.02,
                mark_high=h + 0.02,
                mark_low=lo + 0.02,
                mark_close=c + 0.02,
            )
        )
        px = c
    return bars


def _contract() -> ContractSpec:
    return ContractSpec(
        symbol="SOLUSDT",
        tick_size=0.01,
        lot_size=0.01,
        min_qty=0.01,
        min_notional_usdt=5.0,
        max_leverage=20.0,
        maintenance_margin_rate=0.005,
        maker_fee_rate=0.0002,
        taker_fee_rate=0.0006,
    )


def test_paper_trading_blocks_live_execution_rigidly() -> None:
    with pytest.raises(ValidationError, match="permanently disabled"):
        PaperTradingConfig(
            session_id="bad_live",
            strategy_id="S11",
            symbol="SOLUSDT",
            live_trading_enabled=True,
        )


def test_paper_session_discards_forming_candles_until_utc_close() -> None:
    profile = load_lab_config().get_profile("reference_baseline")
    cfg = PaperTradingConfig(
        session_id="forming_guard_test",
        strategy_id="S01",
        side_mode="LONG_AND_SHORT",
        symbol="SOLUSDT",
        timeframe="1H",
        profile_id="reference_baseline",
    )
    session = PaperTradingSession(config=cfg, contract=_contract(), profile=profile)
    bars = _synthetic_1h_bars(5)

    # At now_utc_ms = bar[2].close_timestamp_ms - 1000ms:
    # bars[0] and bars[1] are CLOSED, while bars[2], bars[3], bars[4] are FORMING/FUTURE!
    now_t1 = bars[2].close_timestamp_ms - 1_000
    session.step(bars, now_utc_ms=now_t1)

    assert len(session.closed_bars) == 2
    assert session.forming_bars_discarded_total == 3
    discarded_events = [e for e in session.events if e.event_type == "FORMING_BAR_DISCARDED"]
    assert len(discarded_events) == 3

    # Advance UTC clock past bar[2]'s close -> bar[2] is now ingested, bars[0..1] not duplicated
    now_t2 = bars[2].close_timestamp_ms
    session.step(bars[:3], now_utc_ms=now_t2)
    assert len(session.closed_bars) == 3
    assert session.closed_bars[-1].timestamp_ms == bars[2].timestamp_ms


def test_paper_session_snapshot_persistence_tamper_detection_and_deterministic_resume(
    tmp_path: Path,
) -> None:
    profile = load_lab_config().get_profile("research_unconstrained")
    contract = _contract()
    bars = _synthetic_1h_bars(120)
    funding = [
        FundingEvent(timestamp_ms=bars[40].timestamp_ms, rate=0.0002, mark_price=bars[40].open),
        FundingEvent(timestamp_ms=bars[80].timestamp_ms, rate=-0.0001, mark_price=bars[80].open),
    ]

    cfg = PaperTradingConfig(
        session_id="resume_determinism",
        strategy_id="S11",
        side_mode="LONG_AND_SHORT",
        symbol="SOLUSDT",
        timeframe="1H",
        profile_id="research_unconstrained",
        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
        exit_config=ExitManagementConfig(target_r_multiple=2.0),
        execution_config=ExecutionConfig(
            cost_model=CostModelConfig(slippage_bps=2.0, spread_bps=2.0)
        ),
    )

    # Session A: Uninterrupted incremental run over all 120 closed bars
    session_a = PaperTradingSession(config=cfg, contract=contract, profile=profile)
    res_a = session_a.step(
        bars,
        now_utc_ms=bars[-1].close_timestamp_ms,
        incoming_funding=funding,
    )
    report_a = session_a.build_reconciliation_report()

    # Session B: Run bars 0..69 -> persist snapshot -> reload from disk -> run bars 70..119
    session_b1 = PaperTradingSession(config=cfg, contract=contract, profile=profile)
    session_b1.step(
        bars[:70],
        now_utc_ms=bars[69].close_timestamp_ms,
        incoming_funding=funding,
    )
    snap_path, sha = session_b1.save(tmp_path / "paper_snapshot.json")
    assert snap_path.is_file() and len(sha) == 64

    session_b2 = PaperTradingSession.resume(snap_path, contract=contract, profile=profile)
    res_b = session_b2.step(
        bars[70:],
        now_utc_ms=bars[-1].close_timestamp_ms,
        incoming_funding=funding,
    )
    report_b = session_b2.build_reconciliation_report()

    # Deterministic parity between uninterrupted and resumed sessions
    assert res_a.final_realized_cash_usdt == pytest.approx(res_b.final_realized_cash_usdt)
    assert res_a.final_equity_usdt == pytest.approx(res_b.final_equity_usdt)
    assert len(res_a.orders) == len(res_b.orders)
    assert len(res_a.positions) == len(res_b.positions)
    assert report_a == report_b

    # Tampering with persisted snapshot fails SHA-256 verification
    tampered = snap_path.read_text(encoding="utf-8").replace(
        "resume_determinism", "tampered_session"
    )
    snap_path.write_text(tampered, encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        load_paper_snapshot(snap_path)


def test_reconciliation_report_tracks_last_mark_and_funding_divergences(tmp_path: Path) -> None:
    profile = load_lab_config().get_profile("research_unconstrained")
    contract = _contract()
    bars = _synthetic_1h_bars(90)

    cfg = PaperTradingConfig(
        session_id="recon_test",
        strategy_id="S01",
        side_mode="LONG_AND_SHORT",
        symbol="SOLUSDT",
        timeframe="1H",
        profile_id="research_unconstrained",
        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
        exit_config=ExitManagementConfig(target_r_multiple=2.0),
    )

    # Supply mocked public market observations with slight +0.05 last/mark offset & funding
    observations = [
        ObservedMarketSnapshot(
            timestamp_ms=b.timestamp_ms,
            observed_last_price=b.open + 0.05,
            observed_mark_price=b.open + 0.03,
            observed_funding_rate=0.0001,
        )
        for b in bars
    ]
    funding = [
        FundingEvent(timestamp_ms=b.timestamp_ms, rate=0.0001, mark_price=b.open)
        for b in bars[10::8]
    ]

    session = PaperTradingSession(config=cfg, contract=contract, profile=profile)
    session.step(
        bars,
        now_utc_ms=bars[-1].close_timestamp_ms,
        incoming_funding=funding,
        observations=observations,
    )
    report = session.build_reconciliation_report()

    assert report.live_trading_enabled is False
    assert report.closed_bars_processed == 90
    assert report.positions_total > 0
    assert report.records_count > 0
    assert report.mean_abs_last_diff_bps >= 0.0
    assert report.mean_abs_mark_diff_bps is not None
    assert report.funding_events_reconciled > 0

    exported_path = session.export_reconciliation_report(tmp_path / "reports")
    assert exported_path.is_file()
    parsed = json.loads(exported_path.read_text(encoding="utf-8"))
    assert parsed["session_id"] == "recon_test"
    assert parsed["live_trading_enabled"] is False


def test_manual_research_workflow_is_workflow_dispatch_only() -> None:
    wf_path = REPO_ROOT / ".github" / "workflows" / "research_manual.yml"
    assert wf_path.is_file()
    content = wf_path.read_text(encoding="utf-8")
    assert "workflow_dispatch:" in content
    assert "\n  push:" not in content
    assert "\n  pull_request:" not in content
