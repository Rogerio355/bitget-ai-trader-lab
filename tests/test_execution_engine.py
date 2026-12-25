"""Deterministic unit tests for SimulatedExecutionEngine and pending-order state machine."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from bitget_lab.catalog import load_lab_config
from bitget_lab.engine import (
    CONSERVATIVE_MARK_PROXY_NOTE,
    EntrySignal,
    ExecutionConfig,
    ExitSignal,
    FundingEvent,
    OHLCVBar,
    OrderState,
    PositionState,
    SimulatedExecutionEngine,
)
from bitget_lab.risk import (
    ContractSpec,
    CostModelConfig,
    ExitManagementConfig,
    StopModelConfig,
)

HOUR_MS = 3_600_000
BASE_TS = 1_766_620_800_000  # Exact UTC hour boundary


def _bar(
    idx: int,
    o: float,
    h: float,
    lo: float,
    c: float,
    *,
    mark_open: float | None = None,
    mark_high: float | None = None,
    mark_low: float | None = None,
    mark_close: float | None = None,
) -> OHLCVBar:
    ts = BASE_TS + idx * HOUR_MS
    return OHLCVBar(
        timestamp_ms=ts,
        close_timestamp_ms=ts + HOUR_MS,
        open=o,
        high=h,
        low=lo,
        close=c,
        volume=1000.0,
        mark_open=mark_open,
        mark_high=mark_high,
        mark_low=mark_low,
        mark_close=mark_close,
    )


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


def test_live_trading_lockout_is_rigidly_enforced() -> None:
    with pytest.raises(ValidationError, match="permanently disabled"):
        ExecutionConfig(live_trading_enabled=True)


def test_pending_stop_order_lifecycle_no_retroactive_fill_invalidation_and_expiration() -> None:
    cfg = load_lab_config()
    profile = cfg.get_profile("reference_baseline")
    engine = SimulatedExecutionEngine(
        contract=_contract(),
        profile=profile,
        config=ExecutionConfig(cost_model=CostModelConfig(slippage_bps=0.0, spread_bps=0.0)),
    )

    # Signal emitted at close of bar 0 with trigger=102.0, invalidation=95.0, expiry=2.
    # Notice bar 0 ITSELF had high=105.0 (>= 102.0)! Must NEVER fill retroactively on bar 0!
    sig = EntrySignal(
        strategy_id="C24",
        signal_bar_index=0,
        side="LONG",
        order_type="STOP_ENTRY",
        trigger_price=102.0,
        invalidation_price=95.0,
        expiry_bars=2,
        stop_config=StopModelConfig(mode="explicit"),
        explicit_stop_price=98.0,
        exit_config=ExitManagementConfig(target_r_multiple=2.0),
    )

    # Scenario A: Expires after 2 subsequent bars without touching 102.0 or 95.0
    bars_exp = [
        _bar(0, 100.0, 105.0, 96.0, 101.0),  # Signal bar (high=105 ignored for post-close order!)
        _bar(1, 101.0, 101.8, 96.0, 100.5),
        _bar(2, 100.5, 101.9, 96.5, 101.0),  # Bar 2: elapsed=2 == expiry_bars -> EXPIRED
        _bar(3, 101.0, 108.0, 100.0, 107.0),  # Too late
    ]
    res_exp = engine.run(bars_exp, entry_signals=[sig])
    assert res_exp.orders[0].state == OrderState.EXPIRED
    assert len(res_exp.positions) == 0

    # Scenario B: Cancelled when invalidation (95.0) is breached on bar 1 before trigger
    bars_inv = [
        _bar(0, 100.0, 105.0, 96.0, 101.0),
        _bar(1, 99.0, 101.0, 94.8, 96.0),
        _bar(2, 96.0, 106.0, 96.0, 105.0),
    ]
    res_inv = engine.run(bars_inv, entry_signals=[sig])
    assert res_inv.orders[0].state == OrderState.CANCELLED_INVALIDATED
    assert res_inv.orders[0].ambiguous_bar is False
    assert len(res_inv.positions) == 0

    # Scenario C: Ambiguous entry bar (bar 1 touches BOTH invalidation 95.0 AND trigger 102.0)
    bars_amb_entry = [
        _bar(0, 100.0, 101.0, 96.0, 100.0),
        _bar(1, 99.0, 103.0, 94.5, 102.5),
    ]
    res_amb = engine.run(bars_amb_entry, entry_signals=[sig])
    assert res_amb.orders[0].state == OrderState.CANCELLED_INVALIDATED
    assert res_amb.orders[0].ambiguous_bar is True
    assert res_amb.ambiguous_bars_count == 1

    # Scenario D: Valid fill on bar 1 -> hits 2R target (102 + 2*(102-98) = 110) on bar 2
    bars_fill = [
        _bar(0, 100.0, 105.0, 96.0, 101.0),
        _bar(1, 101.0, 103.0, 99.5, 102.5),
        _bar(2, 102.5, 111.0, 102.0, 110.5),
    ]
    res_fill = engine.run(bars_fill, entry_signals=[sig])
    assert res_fill.orders[0].state == OrderState.FILLED
    assert res_fill.orders[0].fill_bar == 1
    assert len(res_fill.positions) == 1
    pos = res_fill.positions[0]
    assert pos.state == PositionState.CLOSED_TARGET
    assert pos.net_pnl_usdt > 0.0
    # Cash conservation check
    assert res_fill.final_realized_cash_usdt - res_fill.initial_capital_usdt == pytest.approx(
        pos.net_pnl_usdt
    )


def test_entry_gap_and_stop_loss_gap_with_adverse_slippage() -> None:
    profile = load_lab_config().get_profile("research_unconstrained")
    costs = CostModelConfig(slippage_bps=5.0, spread_bps=2.0)  # 6 bps adverse friction
    engine = SimulatedExecutionEngine(
        contract=_contract(),
        profile=profile,
        config=ExecutionConfig(cost_model=costs),
    )

    # Armed at bar 0 with trigger=100.0, explicit stop=97.0
    sig = EntrySignal(
        strategy_id="S55",
        signal_bar_index=0,
        side="LONG",
        order_type="STOP_ENTRY",
        trigger_price=100.0,
        stop_config=StopModelConfig(mode="explicit"),
        explicit_stop_price=97.0,
        exit_config=ExitManagementConfig(target_r_multiple=3.0),
    )
    bars = [
        _bar(0, 98.0, 99.5, 97.5, 99.0),
        # Bar 1 GAPS OPEN above 100.0 at 101.0 -> must fill at 101.0 * 1.0006, not 100.0!
        _bar(1, 101.0, 102.0, 100.5, 101.5),
        # Bar 2 GAPS OPEN below stop 97.0 at 95.5 -> must exit at 95.5 * 0.9994, not 97.0!
        _bar(2, 95.5, 96.5, 95.0, 96.0),
    ]
    res = engine.run(bars, entry_signals=[sig])
    order = res.orders[0]
    pos = res.positions[0]

    assert order.filled_via_gap is True
    assert order.raw_fill_price == pytest.approx(101.0)
    assert pos.entry_price == pytest.approx(101.0 * 1.0006)
    assert pos.state == PositionState.CLOSED_STOP
    assert pos.exited_via_gap is True
    assert pos.exit_legs[-1].raw_price == pytest.approx(95.5)
    assert pos.exit_legs[-1].exec_price == pytest.approx(95.5 * 0.9994)
    assert res.final_realized_cash_usdt - res.initial_capital_usdt == pytest.approx(
        pos.net_pnl_usdt
    )


def test_same_bar_stop_and_target_conflict_uses_stop_first_and_flags_ambiguity() -> None:
    profile = load_lab_config().get_profile("reference_baseline")
    engine = SimulatedExecutionEngine(
        contract=_contract(),
        profile=profile,
        config=ExecutionConfig(cost_model=CostModelConfig(slippage_bps=0.0, spread_bps=0.0)),
    )

    sig = EntrySignal(
        strategy_id="S01",
        signal_bar_index=0,
        side="LONG",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="explicit"),
        explicit_stop_price=98.0,
        exit_config=ExitManagementConfig(target_r_multiple=1.5),  # Target = 100 + 3 = 103.0
    )
    bars = [
        _bar(0, 99.0, 100.5, 98.5, 100.0),
        _bar(1, 100.0, 101.0, 99.0, 100.5),  # Enters at 100.0
        _bar(2, 100.5, 104.0, 97.5, 102.0),  # Wide bar hits BOTH stop (98.0) and target (103.0)!
    ]
    res = engine.run(bars, entry_signals=[sig])
    pos = res.positions[0]

    assert pos.state == PositionState.CLOSED_STOP
    assert pos.ambiguous_exit_bar is True
    assert res.ambiguous_bars_count == 1
    assert pos.exit_legs[-1].ambiguous_bar is True
    assert pos.net_pnl_usdt < 0.0


def test_funding_applied_only_at_settlement_timestamps_while_position_is_open() -> None:
    profile = load_lab_config().get_profile("research_unconstrained")
    engine = SimulatedExecutionEngine(
        contract=_contract(),
        profile=profile,
        config=ExecutionConfig(cost_model=CostModelConfig(slippage_bps=0.0, spread_bps=0.0)),
    )

    # LONG opens at bar 1 open (BASE_TS + 1h) and closes via signal exit at bar 3 open (+3h)
    entry_sig = EntrySignal(
        strategy_id="S11",
        signal_bar_index=0,
        side="LONG",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="explicit"),
        explicit_stop_price=95.0,
        exit_config=ExitManagementConfig(target_r_multiple=10.0),
    )
    exit_sig = ExitSignal(strategy_id="S11", signal_bar_index=2, side="LONG")

    bars = [
        _bar(0, 100.0, 101.0, 99.0, 100.0),
        _bar(1, 100.0, 101.0, 99.0, 100.0),  # Open at BASE_TS + 1h
        _bar(2, 100.0, 101.0, 99.0, 100.0),  # Open through BASE_TS + 2h
        _bar(3, 100.0, 101.0, 99.0, 100.0),  # Closed at BASE_TS + 3h open!
    ]
    funding = [
        # Before open -> ignored
        FundingEvent(timestamp_ms=BASE_TS + 0 * HOUR_MS, rate=0.001, mark_price=100.0),
        # While open -> LONG pays
        FundingEvent(timestamp_ms=BASE_TS + 2 * HOUR_MS, rate=0.001, mark_price=100.0),
        # Closed at bar 3 open -> ignored
        FundingEvent(timestamp_ms=BASE_TS + 3 * HOUR_MS, rate=0.001, mark_price=100.0),
    ]

    res_long = engine.run(
        bars,
        entry_signals=[entry_sig],
        exit_signals=[exit_sig],
        funding_events=funding,
    )
    pos_long = res_long.positions[0]
    assert pos_long.state == PositionState.CLOSED_SIGNAL
    assert len(pos_long.funding_payments) == 1
    assert pos_long.funding_payments[0].timestamp_ms == BASE_TS + 2 * HOUR_MS
    assert pos_long.funding_pnl_usdt == pytest.approx(-pos_long.initial_qty * 100.0 * 0.001)

    # Mirror SHORT test: positive funding rate CREDITS the short position!
    short_entry = EntrySignal(
        strategy_id="S11",
        signal_bar_index=0,
        side="SHORT",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="explicit"),
        explicit_stop_price=105.0,
        exit_config=ExitManagementConfig(target_r_multiple=10.0),
    )
    short_exit = ExitSignal(strategy_id="S11", signal_bar_index=2, side="SHORT")
    res_short = engine.run(
        bars, entry_signals=[short_entry], exit_signals=[short_exit], funding_events=funding
    )
    pos_short = res_short.positions[0]
    assert len(pos_short.funding_payments) == 1
    assert pos_short.funding_pnl_usdt == pytest.approx(+pos_short.initial_qty * 100.0 * 0.001)


def test_liquidation_by_mark_price_and_conservative_ohlc_proxy() -> None:
    cfg = load_lab_config()
    baseline = cfg.get_profile("reference_baseline")
    research = cfg.get_profile("research_unconstrained")

    # 1. Mark-price wick triggers isolated liquidation even when last-price low stays above stop!
    engine_strict = SimulatedExecutionEngine(
        contract=_contract(),
        profile=baseline,
        config=ExecutionConfig(cost_model=CostModelConfig(slippage_bps=0.0, spread_bps=0.0)),
    )
    sig_safe_stop = EntrySignal(
        strategy_id="S05",
        signal_bar_index=0,
        side="LONG",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="explicit"),
        explicit_stop_price=97.0,  # Above 10x liquidation (~90.51)
        exit_config=ExitManagementConfig(target_r_multiple=3.0),
    )
    bars_mark_liq = [
        _bar(0, 100.0, 101.0, 99.0, 100.0),
        _bar(1, 100.0, 101.0, 99.5, 100.0),  # Enters at 100.0 (liq ~ 90.51)
        # Last-price low=98.0 (stop 97.0 NOT hit!), but mark_low=89.5 (<= liq 90.51)!
        _bar(
            2,
            99.5,
            100.0,
            98.0,
            99.0,
            mark_open=99.5,
            mark_high=100.0,
            mark_low=89.5,
            mark_close=98.5,
        ),
    ]
    res_mark = engine_strict.run(bars_mark_liq, entry_signals=[sig_safe_stop])
    pos_mark = res_mark.positions[0]
    assert pos_mark.state == PositionState.CLOSED_LIQUIDATION
    assert pos_mark.liquidation_source_used == "mark_price"
    # Isolated liquidation loses only the position's isolated margin, not the whole $20 account!
    assert res_mark.final_realized_cash_usdt > 17.0

    # 2. Conservative OHLC proxy liquidation when mark_price is absent and stop guardrail disabled
    engine_proxy = SimulatedExecutionEngine(
        contract=_contract(),
        profile=research,
        config=ExecutionConfig(
            cost_model=CostModelConfig(slippage_bps=0.0, spread_bps=0.0),
            reject_stop_beyond_liquidation=False,
        ),
    )
    sig_wide_stop = EntrySignal(
        strategy_id="S05",
        signal_bar_index=0,
        side="LONG",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="explicit"),
        explicit_stop_price=85.0,  # Below ~90.51 liquidation
        exit_config=ExitManagementConfig(target_r_multiple=None),
    )
    bars_proxy_liq = [
        _bar(0, 100.0, 101.0, 99.0, 100.0),
        _bar(1, 100.0, 101.0, 99.0, 100.0),
        _bar(2, 99.0, 99.5, 89.0, 90.0),  # No mark_low provided -> uses bar.low proxy
    ]
    res_proxy = engine_proxy.run(bars_proxy_liq, entry_signals=[sig_wide_stop])
    pos_proxy = res_proxy.positions[0]
    assert pos_proxy.state == PositionState.CLOSED_LIQUIDATION
    assert pos_proxy.liquidation_source_used == "conservative_ohlc_proxy"
    assert pos_proxy.liquidation_note == CONSERVATIVE_MARK_PROXY_NOTE


def test_partial_exit_breakeven_trailing_atr_and_time_stop() -> None:
    profile = load_lab_config().get_profile("research_unconstrained")
    engine = SimulatedExecutionEngine(
        contract=_contract(),
        profile=profile,
        config=ExecutionConfig(cost_model=CostModelConfig(slippage_bps=0.0, spread_bps=0.0)),
    )

    # 1. Partial exit at 1R (102.0) moves stop to breakeven (100.0), then remaining closes at BE
    sig_partial = EntrySignal(
        strategy_id="S30",
        signal_bar_index=0,
        side="LONG",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="explicit"),
        explicit_stop_price=98.0,  # 1R = 2.0
        exit_config=ExitManagementConfig(
            target_r_multiple=3.0,          # 106.0
            partial_exit_r_multiple=1.0,    # 102.0
            partial_exit_fraction=0.5,
            move_stop_to_breakeven_on_partial=True,
        ),
    )
    bars_partial = [
        _bar(0, 100.0, 101.0, 99.0, 100.0),
        _bar(1, 100.0, 101.0, 99.5, 100.5),  # Enters at 100.0
        _bar(2, 100.5, 102.5, 100.2, 102.0),  # Hits 1R partial (102.0) -> 50% out, stop -> 100.0
        _bar(3, 101.5, 101.8, 99.5, 99.8),    # Drops to 99.5 -> hits breakeven stop at 100.0!
    ]
    res_part = engine.run(bars_partial, entry_signals=[sig_partial])
    pos_part = res_part.positions[0]
    assert pos_part.partial_executed is True
    assert len(pos_part.exit_legs) == 2
    assert pos_part.exit_legs[0].exec_price == pytest.approx(102.0)
    assert pos_part.exit_legs[1].exec_price == pytest.approx(100.0)
    assert pos_part.state == PositionState.CLOSED_STOP
    assert pos_part.net_pnl_usdt > 0.0

    # 2. Trailing ATR stop activates after advance and closes with CLOSED_TRAILING_STOP
    sig_trail = EntrySignal(
        strategy_id="S59",
        signal_bar_index=0,
        side="LONG",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
        exit_config=ExitManagementConfig(target_r_multiple=None, trailing_atr_multiplier=2.0),
    )
    bars_trail = [
        _bar(0, 100.0, 101.0, 99.0, 100.0),
        _bar(1, 100.0, 104.0, 99.5, 103.5),  # Enters 100; closes 103.5 -> trail stop = 101.5
        _bar(2, 103.5, 104.0, 101.0, 101.2),  # Low=101.0 <= 101.5 -> CLOSED_TRAILING_STOP!
    ]
    res_trail = engine.run(bars_trail, entry_signals=[sig_trail], atr_series=[1.0, 1.0, 1.0])
    pos_trail = res_trail.positions[0]
    assert pos_trail.state == PositionState.CLOSED_TRAILING_STOP
    assert pos_trail.exit_legs[-1].exec_price == pytest.approx(101.5)

    # 3. Time stop closes position after N=2 held bars
    sig_time = EntrySignal(
        strategy_id="S42",
        signal_bar_index=0,
        side="LONG",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="explicit"),
        explicit_stop_price=95.0,
        exit_config=ExitManagementConfig(target_r_multiple=10.0, time_stop_bars=2),
    )
    bars_time = [
        _bar(0, 100.0, 101.0, 99.0, 100.0),
        _bar(1, 100.0, 101.0, 99.5, 100.5),  # Held bar 1
        _bar(2, 100.5, 101.5, 100.0, 101.2),  # Held bar 2 -> closes at 101.2 via time stop!
    ]
    res_time = engine.run(bars_time, entry_signals=[sig_time])
    pos_time = res_time.positions[0]
    assert pos_time.state == PositionState.CLOSED_TIME_STOP
    assert pos_time.exit_bar == 2
    assert pos_time.exit_legs[-1].exec_price == pytest.approx(101.2)
