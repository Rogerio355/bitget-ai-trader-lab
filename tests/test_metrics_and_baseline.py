"""Deterministic unit tests for net performance metrics, 122-template signals, and batch reports."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import pytest

from bitget_lab.catalog import StrategyRegistry, load_lab_config
from bitget_lab.data import ONE_HOUR_MS, aggregate_1h_to_2h
from bitget_lab.engine import (
    EntrySignal,
    ExecutionConfig,
    FundingEvent,
    OHLCVBar,
    SimulatedExecutionEngine,
)
from bitget_lab.metrics import (
    CSV_COLUMNS,
    BatchExecutionCounts,
    compute_performance_metrics,
    compute_side_breakdown,
)
from bitget_lab.risk import ContractSpec, CostModelConfig, ExitManagementConfig, StopModelConfig
from bitget_lab.strategies import (
    BaselineBatchConfig,
    BaselineBatchRunner,
    generate_strategy_signals,
)

BASE_UTC_MS = 1_767_225_600_000


def _synthetic_1h_bars(n: int = 260) -> list[OHLCVBar]:
    """Generate a deterministic oscillating + trending 1H OHLCV series aligned to UTC."""
    bars: list[OHLCVBar] = []
    px = 100.0
    for i in range(n):
        ts = BASE_UTC_MS + i * ONE_HOUR_MS
        wave = 2.4 * math.sin(i * 0.23) + 1.2 * math.cos(i * 0.09)
        trend = 0.06 if (i // 50) % 2 == 0 else -0.05
        o = px
        c = max(10.0, px + wave + trend)
        h = max(o, c) + 0.8 + 0.4 * abs(math.sin(i * 0.5))
        lo = max(1.0, min(o, c) - 0.8 - 0.4 * abs(math.cos(i * 0.4)))
        vol = 1000.0 + 300.0 * (i % 7) + (2500.0 if i % 17 == 0 else 0.0)
        bars.append(
            OHLCVBar(
                timestamp_ms=ts,
                close_timestamp_ms=ts + ONE_HOUR_MS,
                open=o,
                high=h,
                low=lo,
                close=c,
                volume=vol,
            )
        )
        px = c
    return bars


def _sample_contract() -> ContractSpec:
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


def test_net_metrics_drawdown_duration_sharpe_sortino_and_side_breakdown() -> None:
    profile = load_lab_config().get_profile("research_unconstrained")
    contract = _sample_contract()
    engine = SimulatedExecutionEngine(
        contract=contract,
        profile=profile,
        config=ExecutionConfig(cost_model=CostModelConfig(slippage_bps=2.0, spread_bps=2.0)),
    )

    # 6 deterministic bars:
    # Trade 1 (LONG): enters bar 1 at 100, hits 2R target (104) on bar 2 (WIN)
    # Trade 2 (SHORT): enters bar 4 at 100, hits stop (102) on bar 5 (LOSS)
    def _b(idx: int, o: float, h: float, lo: float, c: float) -> OHLCVBar:
        ts = BASE_UTC_MS + idx * ONE_HOUR_MS
        return OHLCVBar(ts, ts + ONE_HOUR_MS, o, h, lo, c, 100.0)

    bars = [
        _b(0, 99.0, 101.0, 98.0, 100.0),
        _b(1, 100.0, 101.0, 99.0, 100.5),
        _b(2, 100.5, 105.0, 100.0, 104.0),
        _b(3, 104.0, 104.5, 99.5, 100.0),
        _b(4, 100.0, 101.0, 99.0, 100.0),
        _b(5, 100.0, 103.0, 99.5, 102.5),
    ]
    entries = [
        EntrySignal(
            strategy_id="S01",
            signal_bar_index=0,
            side="LONG",
            order_type="MARKET_NEXT_OPEN",
            stop_config=StopModelConfig(mode="explicit"),
            explicit_stop_price=98.0,
            exit_config=ExitManagementConfig(target_r_multiple=2.0),
        ),
        EntrySignal(
            strategy_id="S01",
            signal_bar_index=3,
            side="SHORT",
            order_type="MARKET_NEXT_OPEN",
            stop_config=StopModelConfig(mode="explicit"),
            explicit_stop_price=102.0,
            exit_config=ExitManagementConfig(target_r_multiple=2.0),
        ),
    ]
    funding = [
        FundingEvent(timestamp_ms=BASE_UTC_MS + 2 * ONE_HOUR_MS, rate=0.0005, mark_price=101.0),
    ]

    sim = engine.run(bars, entry_signals=entries, funding_events=funding)
    breakdown = compute_side_breakdown(
        sim, timeframe="1H", bars_count=len(bars), min_trades_threshold=30
    )

    comb = breakdown.combined
    assert comb.trades_total == 2
    assert comb.winning_trades == 1
    assert comb.losing_trades == 1
    assert comb.win_rate_pct == pytest.approx(50.0)
    assert comb.total_fees_usdt > 0.0
    assert comb.total_slippage_spread_usdt > 0.0
    assert comb.total_funding_pnl_usdt < 0.0  # LONG paid funding at bar 2
    # Net return MUST reflect fees and funding (never equal raw gross when costs > 0)
    assert comb.net_return_usdt == pytest.approx(
        comb.gross_return_usdt - comb.total_fees_usdt + comb.total_funding_pnl_usdt
    )
    assert comb.profit_factor is not None and comb.profit_factor > 1.0
    assert comb.max_drawdown_usdt > 0.0
    assert comb.max_drawdown_duration_bars >= 1
    assert comb.sharpe_ratio is not None
    assert comb.sortino_ratio is not None
    assert comb.exposure_pct > 0.0
    assert comb.max_mfe_usdt > 0.0
    assert comb.insufficient_evidence is True  # 2 trades < 30 threshold!

    # Separate LONG and SHORT slices
    assert breakdown.long_only.trades_total == 1
    assert breakdown.long_only.winning_trades == 1
    assert breakdown.long_only.profit_factor_infinite is True
    assert breakdown.short_only.trades_total == 1
    assert breakdown.short_only.losing_trades == 1
    assert breakdown.short_only.net_return_usdt < 0.0

    # When threshold is met (e.g., min_trades_threshold=2), insufficient_evidence becomes False
    m_ok = compute_performance_metrics(
        sim, timeframe="1H", bars_count=len(bars), min_trades_threshold=2
    )
    assert m_ok.insufficient_evidence is False


def test_all_122_templates_generate_causal_signals_without_errors() -> None:
    registry = StrategyRegistry.from_json_file()
    bars_1h = _synthetic_1h_bars(260)
    bars_2h, _ = aggregate_1h_to_2h(bars_1h)

    for template in registry.all_strategies():
        entries, exits = generate_strategy_signals(
            strategy_id=template.id,
            bars=bars_1h,
            side_mode="LONG_AND_SHORT",
            htf_bars=bars_2h if template.is_mtf else None,
        )
        for sig in entries:
            assert 0 <= sig.signal_bar_index < len(bars_1h)
        for ex in exits:
            assert 0 <= ex.signal_bar_index < len(bars_1h)

    # Explicit causality check on representative single-TF, MTF, and C24 strategies
    cutoff = 180
    bars_1h_trunc = bars_1h[:cutoff]
    bars_2h_trunc, _ = aggregate_1h_to_2h(bars_1h_trunc)

    for sid, is_mtf in (("S11", False), ("S55", False), ("S69", True), ("C24", False)):
        full_e, full_x = generate_strategy_signals(
            strategy_id=sid,
            bars=bars_1h,
            side_mode="LONG_AND_SHORT",
            htf_bars=bars_2h if is_mtf else None,
        )
        trunc_e, trunc_x = generate_strategy_signals(
            strategy_id=sid,
            bars=bars_1h_trunc,
            side_mode="LONG_AND_SHORT",
            htf_bars=bars_2h_trunc if is_mtf else None,
        )
        assert [s for s in full_e if s.signal_bar_index < cutoff] == trunc_e
        assert [x for x in full_x if x.signal_bar_index < cutoff] == trunc_x


def test_baseline_batch_runner_accounting_profiles_and_csv_json_export(tmp_path: Path) -> None:
    lab_cfg = load_lab_config()
    baseline_profile = lab_cfg.get_profile("reference_baseline")
    research_profile = lab_cfg.get_profile("research_unconstrained")
    contract = _sample_contract()

    bars_1h = _synthetic_1h_bars(260)
    bars_2h, _ = aggregate_1h_to_2h(bars_1h)

    runner = BaselineBatchRunner()

    # Batch includes:
    # - S11 (both sides -> 3 executed: LONG, SHORT, LONG_AND_SHORT)
    # - C24 (LONG-only -> 1 executed: LONG; 2 discarded: SHORT, LONG_AND_SHORT)
    # - S67 (MTF without htf_bars -> 3 discarded)
    # - S99 (unknown ID -> 3 failed)
    cfg_no_htf = BaselineBatchConfig(
        strategy_ids=("S11", "C24", "S67", "S99"),
        side_modes=("LONG", "SHORT", "LONG_AND_SHORT"),
        timeframe="1H",
        data_source="synthetic_unit_test",
        min_trades_threshold=30,
        run_id="unit_test_run_01",
    )
    report, exported = runner.run_batch(
        config=cfg_no_htf,
        contract=contract,
        profile=baseline_profile,
        bars=bars_1h,
        htf_bars=None,
        output_dir=tmp_path / "reports",
    )

    assert report.counts == BatchExecutionCounts(planned=12, executed=4, failed=3, discarded=5)
    assert report.metadata.profile_id == "reference_baseline"
    assert report.metadata.profile_is_fictitious_sampling is False
    assert report.metadata.live_trading_enabled is False
    assert report.metadata.git_commit_sha != ""
    assert report.metadata.bars_count == 260

    assert exported is not None
    json_path, csv_path = exported
    assert json_path.is_file() and csv_path.is_file()

    # Verify JSON provenance and structure
    parsed_json = json.loads(json_path.read_text(encoding="utf-8"))
    assert parsed_json["metadata"]["run_id"] == "unit_test_run_01"
    assert parsed_json["metadata"]["live_trading_enabled"] is False
    assert parsed_json["counts"]["planned"] == 12
    assert len(parsed_json["rows"]) == 12

    # Verify CSV columns and row count
    with csv_path.open("r", encoding="utf-8", newline="") as fp:
        reader = list(csv.DictReader(fp))
    assert len(reader) == 12
    assert tuple(reader[0].keys()) == CSV_COLUMNS

    # Now run MTF strategy S71 WITH closed 2H HTF bars under research_unconstrained profile
    cfg_mtf = BaselineBatchConfig(
        strategy_ids=("S71",),
        side_modes=("LONG", "SHORT"),
        timeframe="1H",
        htf_timeframe="2H",
        data_source="synthetic_unit_test_mtf",
        run_id="unit_test_mtf_02",
    )
    report_mtf, _ = runner.run_batch(
        config=cfg_mtf,
        contract=contract,
        profile=research_profile,
        bars=bars_1h,
        htf_bars=bars_2h,
    )
    assert report_mtf.counts == BatchExecutionCounts(planned=2, executed=2, failed=0, discarded=0)
    assert report_mtf.metadata.profile_id == "research_unconstrained"
    assert report_mtf.metadata.profile_is_fictitious_sampling is True
    assert report_mtf.metadata.htf_timeframe == "2H"
