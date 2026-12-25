"""Deterministic unit tests for contract specs, rounding, stops/targets, and risk sizing."""

from __future__ import annotations

import pytest

from bitget_lab.catalog import load_lab_config
from bitget_lab.risk import (
    ContractSpec,
    CostModelConfig,
    ExitManagementConfig,
    StopModelConfig,
    apply_adverse_execution_price,
    compute_initial_stop_price,
    compute_r_target_price,
    estimate_isolated_liquidation_price,
    floor_qty_to_lot,
    round_price_to_tick,
    size_position,
    update_trailing_stop_price,
)


def _sample_contract(
    *,
    tick_size: float = 0.01,
    lot_size: float = 0.1,
    min_qty: float = 0.1,
    min_notional_usdt: float = 5.0,
    max_leverage: float = 20.0,
) -> ContractSpec:
    return ContractSpec(
        symbol="SOLUSDT",
        tick_size=tick_size,
        lot_size=lot_size,
        min_qty=min_qty,
        min_notional_usdt=min_notional_usdt,
        max_leverage=max_leverage,
        maintenance_margin_rate=0.005,
        maker_fee_rate=0.0002,
        taker_fee_rate=0.0006,
    )


def test_tick_and_lot_size_decimal_precision_rounding() -> None:
    assert round_price_to_tick(10.126, 0.01, mode="nearest") == pytest.approx(10.13)
    assert round_price_to_tick(10.121, 0.01, mode="up") == pytest.approx(10.13)
    assert round_price_to_tick(10.129, 0.01, mode="down") == pytest.approx(10.12)

    # Quantity flooring must never round up beyond allowed risk
    assert floor_qty_to_lot(1.899, 0.1) == pytest.approx(1.8)
    assert floor_qty_to_lot(0.099, 0.1) == pytest.approx(0.0)
    assert floor_qty_to_lot(-5.0, 0.1) == pytest.approx(0.0)


def test_adverse_execution_price_and_isolated_liquidation_math() -> None:
    costs = CostModelConfig(slippage_bps=3.0, spread_bps=2.0)  # 4 bps = 0.0004 one-way
    assert apply_adverse_execution_price(100.0, "BUY", costs) == pytest.approx(100.04)
    assert apply_adverse_execution_price(100.0, "SELL", costs) == pytest.approx(99.96)

    contract = _sample_contract()
    # At 10x leverage, MMR=0.005, taker=0.0006:
    # LONG liq = 100 * (1 - 0.10) / (1 - 0.0056) = 90 / 0.9944
    liq_long = estimate_isolated_liquidation_price("LONG", 100.0, 10.0, contract)
    assert liq_long == pytest.approx(90.0 / 0.9944)
    assert 90.0 < liq_long < 100.0

    # SHORT liq = 100 * (1 + 0.10) / (1 + 0.0056) = 110 / 1.0056
    liq_short = estimate_isolated_liquidation_price("SHORT", 100.0, 10.0, contract)
    assert liq_short == pytest.approx(110.0 / 1.0056)
    assert 100.0 < liq_short < 110.0


def test_initial_stop_r_target_and_monotonic_trailing_atr() -> None:
    atr_stop = compute_initial_stop_price(
        "LONG",
        entry_price=100.0,
        tick_size=0.05,
        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
        atr_value=1.5,
    )
    assert atr_stop == pytest.approx(97.0)

    struct_stop = compute_initial_stop_price(
        "SHORT",
        entry_price=100.0,
        tick_size=0.05,
        stop_config=StopModelConfig(mode="structural", structural_buffer_atr=0.2),
        atr_value=1.0,
        structural_level=103.0,
    )
    assert struct_stop == pytest.approx(103.2)

    target_2r = compute_r_target_price("LONG", 100.0, 97.0, r_multiple=2.0, tick_size=0.05)
    assert target_2r == pytest.approx(106.0)

    # Trailing stop ratchets UP on LONG when price advances, NEVER retreats on pullback
    s1 = update_trailing_stop_price(
        "LONG",
        97.0,
        reference_close=104.0,
        atr_value=1.5,
        trailing_atr_multiplier=2.0,
        tick_size=0.05,
    )
    assert s1 == pytest.approx(101.0)
    s2 = update_trailing_stop_price(
        "LONG",
        s1,
        reference_close=102.0,
        atr_value=1.5,
        trailing_atr_multiplier=2.0,
        tick_size=0.05,
    )
    assert s2 == pytest.approx(101.0)  # Must not drop back to 99.0!

    with pytest.raises(ValueError, match="partial_exit_r_multiple"):
        ExitManagementConfig(target_r_multiple=1.5, partial_exit_r_multiple=2.0)


def test_sizing_across_reference_baseline_and_research_unconstrained_profiles() -> None:
    lab_cfg = load_lab_config()
    baseline = lab_cfg.get_profile("reference_baseline")  # 20 USDT, 2% risk ($0.40), max 2 pos
    research = lab_cfg.get_profile("research_unconstrained")  # 10,000 USDT, 1% risk ($100), max 20

    contract = _sample_contract(tick_size=0.01, lot_size=0.1, min_qty=0.1, min_notional_usdt=5.0)
    costs = CostModelConfig(slippage_bps=2.0, spread_bps=2.0)

    # 1. reference_baseline (~$20): entry=10.0, stop=9.80 (-2%)
    res_base = size_position(
        side="LONG",
        entry_price=10.0,
        stop_price=9.80,
        equity_usdt=baseline.capital_usdt,
        available_margin_usdt=baseline.capital_usdt,
        open_positions_count=0,
        current_open_risk_usdt=0.0,
        profile=baseline,
        contract=contract,
        cost_config=costs,
    )
    assert res_base.approved is True
    assert res_base.allowed_risk_usdt == pytest.approx(0.40)
    assert res_base.estimated_risk_usdt <= res_base.allowed_risk_usdt + 1e-9
    assert res_base.estimated_costs_usdt > 0.0
    # Margin (~$1.80) is NOT confused with monetary stop risk (~$0.39)
    assert res_base.required_margin_usdt > res_base.estimated_risk_usdt
    assert res_base.notional_usdt >= contract.min_notional_usdt

    # 2. Wider stop (-4%: stop=9.60) halves quantity so risk stays <= $0.40 (never fixed $2 margin)
    res_wider = size_position(
        side="LONG",
        entry_price=10.0,
        stop_price=9.60,
        equity_usdt=baseline.capital_usdt,
        available_margin_usdt=baseline.capital_usdt,
        open_positions_count=0,
        current_open_risk_usdt=0.0,
        profile=baseline,
        contract=contract,
        cost_config=costs,
    )
    assert res_wider.approved is True
    assert res_wider.qty < res_base.qty
    assert res_wider.estimated_risk_usdt <= 0.40 + 1e-9

    # 3. research_unconstrained ($10,000, 1% risk = $100) scales cleanly without hardcoding
    res_research = size_position(
        side="LONG",
        entry_price=10.0,
        stop_price=9.80,
        equity_usdt=research.capital_usdt,
        available_margin_usdt=research.capital_usdt,
        open_positions_count=5,  # Allowed in research_unconstrained (max 20), blocked in baseline!
        current_open_risk_usdt=200.0,
        profile=research,
        contract=contract,
        cost_config=costs,
    )
    assert res_research.approved is True
    assert res_research.allowed_risk_usdt == pytest.approx(100.0)
    assert res_research.qty > res_base.qty * 100


def test_sizing_rejections_min_qty_min_notional_max_positions_risk_and_liquidation() -> None:
    lab_cfg = load_lab_config()
    baseline = lab_cfg.get_profile("reference_baseline")

    # Rejects when open_positions_count >= max_simultaneous_positions (2)
    r_max_pos = size_position(
        side="LONG",
        entry_price=10.0,
        stop_price=9.8,
        equity_usdt=20.0,
        available_margin_usdt=16.0,
        open_positions_count=2,
        current_open_risk_usdt=0.2,
        profile=baseline,
        contract=_sample_contract(),
    )
    assert not r_max_pos.approved and r_max_pos.rejection_reason == "MAX_POSITIONS_REACHED"

    # Rejects when aggregate open risk budget (4% of $20 = $0.80) is exhausted
    r_max_risk = size_position(
        side="LONG",
        entry_price=10.0,
        stop_price=9.8,
        equity_usdt=20.0,
        available_margin_usdt=16.0,
        open_positions_count=1,
        current_open_risk_usdt=0.80,
        profile=baseline,
        contract=_sample_contract(),
    )
    assert not r_max_risk.approved and r_max_risk.rejection_reason == "MAX_TOTAL_RISK_REACHED"

    # Rejects BELOW_MIN_QTY on large BTC lot_size with tiny $20 account & wide stop
    btc_contract = ContractSpec(
        symbol="BTCUSDT",
        tick_size=0.1,
        lot_size=0.01,
        min_qty=0.01,  # 0.01 BTC at $90,000 = $900 notional!
        min_notional_usdt=5.0,
    )
    r_min_qty = size_position(
        side="LONG",
        entry_price=90000.0,
        stop_price=88000.0,
        equity_usdt=20.0,
        available_margin_usdt=20.0,
        open_positions_count=0,
        current_open_risk_usdt=0.0,
        profile=baseline,
        contract=btc_contract,
    )
    assert not r_min_qty.approved and r_min_qty.rejection_reason == "BELOW_MIN_QTY"

    # Rejects BELOW_MIN_NOTIONAL when stop is wide so risk-sized notional < $5.0
    r_min_notional = size_position(
        side="LONG",
        entry_price=10.0,
        stop_price=9.15,  # -8.5% stop -> $0.40 risk allows only ~$4.50 notional (< $5.0 min)
        equity_usdt=20.0,
        available_margin_usdt=20.0,
        open_positions_count=0,
        current_open_risk_usdt=0.0,
        profile=baseline,
        contract=_sample_contract(lot_size=0.01, min_qty=0.01, min_notional_usdt=5.0),
    )
    assert not r_min_notional.approved and r_min_notional.rejection_reason == "BELOW_MIN_NOTIONAL"

    # Rejects STOP_BEYOND_LIQUIDATION when stop (-12%) is worse than 10x liquidation (~-9.5%)
    r_liq = size_position(
        side="LONG",
        entry_price=100.0,
        stop_price=88.0,
        equity_usdt=20.0,
        available_margin_usdt=20.0,
        open_positions_count=0,
        current_open_risk_usdt=0.0,
        profile=baseline,
        contract=_sample_contract(),
    )
    assert not r_liq.approved and r_liq.rejection_reason == "STOP_BEYOND_LIQUIDATION"
