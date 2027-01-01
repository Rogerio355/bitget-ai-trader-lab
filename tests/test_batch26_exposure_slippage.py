"""Testes unitários offline do Lote Empírico 26 (exposição, alavancagem 3x e slippage)."""

from __future__ import annotations

import pytest

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import load_lab_config
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch11_exits import ExitModeSpec
from bitget_lab.research.batch25_liquidation_shield import simulate_batch25_portfolio
from bitget_lab.research.batch26_exposure_slippage import (
    BATCH26_RULES,
    simulate_batch26_portfolio,
)
from bitget_lab.risk import ContractSpec, StopModelConfig

TWO_HOURS = 2 * 3_600_000
BASE_TS = 1_750_000_000_000


def _contract(sym: str) -> ContractSpec:
    return ContractSpec(
        symbol=sym,
        tick_size=0.01,
        lot_size=0.01,
        min_qty=0.01,
        min_notional_usdt=5.0,
        max_leverage=50.0,
        maker_fee_rate=0.0002,
        taker_fee_rate=0.0006,
    )


def _bar(i: int, o: float, h: float, lo: float, c: float, v: float = 1000.0) -> OHLCVBar:
    ts = BASE_TS + i * TWO_HOURS
    return OHLCVBar(
        timestamp_ms=ts,
        close_timestamp_ms=ts + TWO_HOURS,
        open=o,
        high=h,
        low=lo,
        close=c,
        volume=v,
        mark_open=o,
        mark_high=h,
        mark_low=lo,
        mark_close=c,
    )


def test_batch26_rules_and_safety_lock() -> None:
    assert LIVE_TRADING_ENABLED is False
    assert [r.rule_id for r in BATCH26_RULES] == [
        "CAP_MARGIN_50PCT",
        "CAP_MARGIN_33PCT",
        "CAP_MARGIN_25PCT",
        "MAX_NOTIONAL_1_5X_EQUITY",
        "LEV_3X_ISOLATED",
        "SLIP_2X",
        "SLIP_3X",
    ]


def test_baseline_matches_batch25_cap50_and_stricter_caps_reduce_exposure() -> None:
    cfg = load_lab_config()
    _, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    bars = [
        _bar(0, 100.0, 100.2, 99.8, 100.0),
        _bar(1, 100.0, 102.0, 99.9, 101.5),  # bate TP 2.0R (stop em 99.75)
        _bar(2, 101.5, 102.0, 101.0, 101.5),
    ]
    sig = EntrySignal(
        strategy_id="C43",
        signal_bar_index=0,
        side="LONG",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="explicit"),
        explicit_stop_price=99.75,
    )
    kw = {
        "assets_data": {"AAAUSDT": (_contract("AAAUSDT"), bars)},
        "signals_by_sym": {"AAAUSDT": [sig]},
        "atr_by_sym": {"AAAUSDT": [0.5, 0.5, 0.5]},
        "qvol_by_sym": {"AAAUSDT": [0.0, 1000.0, 2000.0, 3000.0]},
        "exit_mode": ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0),
        "timeframe": "2H",
        "profile": p50,
    }
    b25 = simulate_batch25_portfolio(**kw, max_margin_fraction_of_cash=0.50)["rows"][0]
    b26_50 = simulate_batch26_portfolio(**kw, max_margin_fraction_of_cash=0.50)["rows"][0]
    assert b26_50["net_return_usdt"] == pytest.approx(b25["net_return_usdt"])

    b26_33 = simulate_batch26_portfolio(**kw, max_margin_fraction_of_cash=1.0 / 3.0)["rows"][0]
    b26_25 = simulate_batch26_portfolio(**kw, max_margin_fraction_of_cash=0.25)["rows"][0]
    assert b26_25["net_return_usdt"] < b26_33["net_return_usdt"] < b26_50["net_return_usdt"]
    assert b26_33["cap_scaled_count"] == 1
    assert b26_25["cap_scaled_count"] == 1


def test_notional_cap_1_5x_equity_and_leverage_3x_isolated() -> None:
    cfg = load_lab_config()
    _, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    bars = [
        _bar(0, 100.0, 100.2, 99.8, 100.0),
        _bar(1, 100.0, 103.0, 99.9, 102.0),  # TP 2.0R
        _bar(2, 102.0, 102.5, 101.5, 102.0),
    ]
    sig = EntrySignal(
        strategy_id="C43",
        signal_bar_index=0,
        side="LONG",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="explicit"),
        explicit_stop_price=99.6,
    )
    kw = {
        "assets_data": {"AAAUSDT": (_contract("AAAUSDT"), bars)},
        "signals_by_sym": {"AAAUSDT": [sig]},
        "atr_by_sym": {"AAAUSDT": [0.5, 0.5, 0.5]},
        "qvol_by_sym": {"AAAUSDT": [0.0, 1000.0, 2000.0, 3000.0]},
        "exit_mode": ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0),
        "timeframe": "2H",
        "profile": p50,
    }
    r_base = simulate_batch26_portfolio(**kw)["rows"][0]
    r_not15 = simulate_batch26_portfolio(**kw, max_notional_equity_mult=1.5)["rows"][0]
    r_lev3 = simulate_batch26_portfolio(**kw, leverage_override=3.0)["rows"][0]
    # 1.5x equity = 75 USDT notional (< 125 USDT de 50% * 5x) -> menor exposição e PnL
    assert r_not15["cap_scaled_count"] == 1
    assert r_not15["net_return_usdt"] < r_base["net_return_usdt"]
    # 3x com cap de 50% margem = 75 USDT notional -> reduz alavancagem e PnL vs 5x (125 USDT)
    assert r_lev3["cap_scaled_count"] == 1
    assert r_lev3["net_return_usdt"] < r_base["net_return_usdt"]


def test_exit_slippage_stress_monotonically_reduces_net_return() -> None:
    cfg = load_lab_config()
    _, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    bars = [
        _bar(0, 100.0, 100.5, 99.5, 100.0),
        _bar(1, 100.0, 105.0, 99.8, 104.0),  # bate TP 2.0R
        _bar(2, 104.0, 104.5, 103.5, 104.0),
    ]
    sig = EntrySignal(
        strategy_id="C43",
        signal_bar_index=0,
        side="LONG",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="explicit"),
        explicit_stop_price=98.0,
    )
    kw = {
        "assets_data": {"AAAUSDT": (_contract("AAAUSDT"), bars)},
        "signals_by_sym": {"AAAUSDT": [sig]},
        "atr_by_sym": {"AAAUSDT": [1.0, 1.0, 1.0]},
        "qvol_by_sym": {"AAAUSDT": [0.0, 1000.0, 2000.0, 3000.0]},
        "exit_mode": ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0),
        "timeframe": "2H",
        "profile": p50,
    }
    s1 = simulate_batch26_portfolio(**kw, exit_slip_mult=1.0)["rows"][0]
    s2 = simulate_batch26_portfolio(**kw, exit_slip_mult=2.0)["rows"][0]
    s3 = simulate_batch26_portfolio(**kw, exit_slip_mult=3.0)["rows"][0]
    assert s1["trades_closed"] == s2["trades_closed"] == s3["trades_closed"] == 1
    assert s3["net_return_usdt"] < s2["net_return_usdt"] < s1["net_return_usdt"]
