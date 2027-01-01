"""Testes unitários offline do Lote Empírico 25 (blindagem contra liquidação e tie-breakers)."""

from __future__ import annotations

import pytest

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import load_lab_config
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch11_exits import ExitModeSpec
from bitget_lab.research.batch23_confluences_exits import simulate_batch23_portfolio
from bitget_lab.research.batch25_liquidation_shield import (
    BATCH25_CHAMPIONS,
    BATCH25_RULES,
    simulate_batch25_portfolio,
)
from bitget_lab.risk import ContractSpec, StopModelConfig

TWO_HOURS = 2 * 3_600_000
BASE_TS = 1_750_000_000_000


def _contract(sym: str) -> ContractSpec:
    return ContractSpec(
        symbol=sym,
        tick_size=0.01,
        lot_size=0.1,
        min_qty=0.1,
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


def test_batch25_specs_and_safety_lock() -> None:
    assert LIVE_TRADING_ENABLED is False
    assert [c.champion_id for c in BATCH25_CHAMPIONS] == [
        "C43_LS_2R",
        "C05_LONG_HYBRID",
        "C05_LONG_HYBRID_SWING5",
        "S32_LS_HYBRID",
        "S14_LS_2R",
    ]
    assert [r.rule_id for r in BATCH25_RULES] == [
        "NONE",
        "MIN_STOP_1_5PCT",
        "MIN_STOP_2_5PCT",
        "CAP_MARGIN_50PCT",
        "TIE_LOW_ATR_PCT",
    ]


def test_min_stop_floor_rejects_tight_stops_and_matches_batch23_baseline() -> None:
    cfg = load_lab_config()
    _, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    bars = [
        _bar(0, 100.0, 100.5, 99.5, 100.0),
        _bar(1, 100.0, 101.0, 99.8, 100.5),
        _bar(2, 100.5, 105.0, 100.2, 104.0),  # bate TP 2.0R (stop em 98.9 -> ~1.1% dist)
        _bar(3, 104.0, 104.5, 103.5, 104.0),
    ]
    ct = _contract("AAAUSDT")
    sig = EntrySignal(
        strategy_id="C43",
        signal_bar_index=0,
        side="LONG",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="explicit"),
        explicit_stop_price=98.9,  # ~1.13% abaixo de entry com slippage
    )
    kw = {
        "assets_data": {"AAAUSDT": (ct, bars)},
        "signals_by_sym": {"AAAUSDT": [sig]},
        "atr_by_sym": {"AAAUSDT": [1.0, 1.0, 1.0, 1.0]},
        "qvol_by_sym": {"AAAUSDT": [0.0, 1000.0, 2000.0, 3000.0, 4000.0]},
        "exit_mode": ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0),
        "timeframe": "2H",
        "profile": p50,
    }
    b23 = simulate_batch23_portfolio(**kw)["rows"][0]
    b25_none = simulate_batch25_portfolio(**kw)["rows"][0]
    assert b25_none["trades_closed"] == b23["trades_closed"] == 1
    assert b25_none["net_return_usdt"] == pytest.approx(b23["net_return_usdt"])
    assert b25_none["rej_minStop"] == 0

    b25_15 = simulate_batch25_portfolio(**kw, min_stop_pct=0.015)["rows"][0]
    assert b25_15["trades_closed"] == 0
    assert b25_15["rej_minStop"] == 1

    b25_25 = simulate_batch25_portfolio(**kw, min_stop_pct=0.025)["rows"][0]
    assert b25_25["trades_closed"] == 0
    assert b25_25["rej_minStop"] == 1


def test_cap_margin_50pct_scales_qty_without_changing_stop() -> None:
    cfg = load_lab_config()
    _, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    bars = [
        _bar(0, 100.0, 100.2, 99.8, 100.0),
        _bar(1, 100.0, 102.0, 99.9, 101.5),
        _bar(2, 101.5, 102.0, 99.4, 99.5),  # stopa em 99.5
    ]
    ct = _contract("AAAUSDT")
    sig = EntrySignal(
        strategy_id="C43",
        signal_bar_index=0,
        side="LONG",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="explicit"),
        explicit_stop_price=99.75,  # stop bem curto -> sizing padrão usaria ~100% do caixa
    )
    kw = {
        "assets_data": {"AAAUSDT": (ct, bars)},
        "signals_by_sym": {"AAAUSDT": [sig]},
        "atr_by_sym": {"AAAUSDT": [0.5, 0.5, 0.5]},
        "qvol_by_sym": {"AAAUSDT": [0.0, 1000.0, 2000.0, 3000.0]},
        "exit_mode": ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0),
        "timeframe": "2H",
        "profile": p50,
    }
    r_none = simulate_batch25_portfolio(**kw)["rows"][0]
    r_cap = simulate_batch25_portfolio(**kw, max_margin_fraction_of_cash=0.50)["rows"][0]
    assert r_none["trades_closed"] == r_cap["trades_closed"] == 1
    assert r_cap["cap_margin_applied"] == 1
    # Com margem limitada a 50% do caixa livre, o resultado absoluto em USDT cai para ~50%
    assert abs(r_cap["net_return_usdt"]) < abs(r_none["net_return_usdt"]) * 0.60


def test_tie_breaker_low_atr_pct_prefers_lower_volatility_symbol() -> None:
    cfg = load_lab_config()
    _, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    p_one_slot = p50.model_copy(update={"max_simultaneous_positions": 1})

    # HIGHVOL tem maior volume 24h (v=5000) e ganha no volume_24h, mas perde no low_atr_pct
    bars_hv = [
        _bar(0, 100.0, 102.0, 98.0, 100.0, v=5000.0),
        _bar(1, 100.0, 100.5, 95.0, 96.0, v=5000.0),  # stop hit
    ]
    # LOWVOL tem menor volume 24h (v=1000) e menor ATR% -> vence em low_atr_pct e bate TP
    bars_lv = [
        _bar(0, 100.0, 100.5, 99.5, 100.0, v=1000.0),
        _bar(1, 100.0, 108.0, 99.9, 107.0, v=1000.0),  # TP hit
    ]
    sig = EntrySignal(
        strategy_id="C43",
        signal_bar_index=0,
        side="LONG",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="explicit"),
        explicit_stop_price=97.0,
    )
    kw = {
        "assets_data": {
            "HIGHVOLUSDT": (_contract("HIGHVOLUSDT"), bars_hv),
            "LOWVOLUSDT": (_contract("LOWVOLUSDT"), bars_lv),
        },
        "signals_by_sym": {"HIGHVOLUSDT": [sig], "LOWVOLUSDT": [sig]},
        "atr_by_sym": {"HIGHVOLUSDT": [5.0, 5.0], "LOWVOLUSDT": [0.8, 0.8]},
        "qvol_by_sym": {
            "HIGHVOLUSDT": [0.0, 500_000.0, 1_000_000.0],
            "LOWVOLUSDT": [0.0, 100_000.0, 200_000.0],
        },
        "exit_mode": ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0),
        "timeframe": "2H",
        "profile": p_one_slot,
    }
    r_vol = simulate_batch25_portfolio(**kw, tie_breaker="volume_24h")["rows"][0]
    r_atr = simulate_batch25_portfolio(**kw, tie_breaker="low_atr_pct")["rows"][0]
    assert r_vol["rej_maxP"] == 1 and r_vol["net_return_usdt"] < 0.0
    assert r_atr["rej_maxP"] == 1 and r_atr["net_return_usdt"] > 0.0
