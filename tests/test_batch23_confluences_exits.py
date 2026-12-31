"""Testes unitários do Lote Empírico 23 (confluências causais, time-stop e stop estrutural)."""

from __future__ import annotations

import pytest

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import load_lab_config
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch11_exits import ExitModeSpec
from bitget_lab.research.batch23_confluences_exits import (
    _forbid_http,
    compute_causal_confirm_masks,
    compute_swing5_structural_stop,
    simulate_batch23_portfolio,
)
from bitget_lab.risk import ContractSpec, StopModelConfig


def _flat_contract() -> ContractSpec:
    return ContractSpec(
        symbol="TESTUSDT",
        tick_size=0.01,
        lot_size=0.001,
        min_qty=0.001,
        min_notional_usdt=5.0,
        max_leverage=20.0,
    )


def _bars_seq(closes: list[float], step_ms: int = 4 * 3_600_000) -> list[OHLCVBar]:
    return [
        OHLCVBar(
            timestamp_ms=i * step_ms,
            close_timestamp_ms=(i + 1) * step_ms,
            open=c,
            high=c + 0.5,
            low=c - 0.5,
            close=c,
            volume=100.0 + (50.0 if i == len(closes) - 1 else 0.0),
        )
        for i, c in enumerate(closes)
    ]


def test_batch23_invariants_and_forbid_http() -> None:
    assert LIVE_TRADING_ENABLED is False
    with pytest.raises(RuntimeError, match="OFFLINE_CACHE_ONLY"):
        _forbid_http("https://api.bitget.com/test", {})


def test_causal_confirm_masks_bull_and_volume_expansion() -> None:
    # Tendência de alta forte + expansão de volume na última barra
    up = [100.0 + i * 1.0 for i in range(260)]
    bars = _bars_seq(up)
    masks = compute_causal_confirm_masks(bars)
    assert masks[("NONE", "LONG")][-1] is True
    assert masks[("VOL_SMA20", "LONG")][-1] is True
    assert masks[("S14", "LONG")][-1] is True
    assert masks[("S19", "LONG")][-1] is True
    assert masks[("S25", "LONG")][-1] is True
    assert masks[("S32", "LONG")][-1] is True
    assert masks[("S59", "LONG")][-1] is True
    assert masks[("S19", "SHORT")][-1] is False
    assert masks[("S32", "SHORT")][-1] is False


def test_swing5_structural_stop_caps_at_3atr_and_rejects_gap() -> None:
    # Swing low muito distante (50.0 vs entry 100.0) deve ser limitado a 3 * ATR(2.0) = 6.0 -> 94.0
    st = compute_swing5_structural_stop(
        side="LONG",
        entry_price=100.0,
        swing_level=50.0,
        atr_value=2.0,
        tick_size=0.01,
        atr_cap_mult=3.0,
    )
    assert st == pytest.approx(94.0, abs=0.02)

    # Swing low próximo (97.5) deve ser preservado
    st_tight = compute_swing5_structural_stop(
        side="LONG",
        entry_price=100.0,
        swing_level=97.5,
        atr_value=2.0,
        tick_size=0.01,
        atr_cap_mult=3.0,
    )
    assert st_tight == pytest.approx(97.5, abs=0.02)

    # SHORT: swing high muito distante (150.0) -> limitado a 106.0
    st_s = compute_swing5_structural_stop(
        side="SHORT",
        entry_price=100.0,
        swing_level=150.0,
        atr_value=2.0,
        tick_size=0.01,
        atr_cap_mult=3.0,
    )
    assert st_s == pytest.approx(106.0, abs=0.02)

    # Gap além do swing deve lançar ValueError
    with pytest.raises(ValueError, match="not below entry"):
        compute_swing5_structural_stop(
            side="LONG",
            entry_price=100.0,
            swing_level=101.0,
            atr_value=2.0,
            tick_size=0.01,
        )


def test_time_stop_closes_flat_trade_after_n_bars() -> None:
    bars = _bars_seq([100.0] * 30)
    ct = _flat_contract()
    atr = [2.0] * 30
    qvol = [1_000_000.0 * i for i in range(31)]
    sig = EntrySignal(
        strategy_id="TEST",
        signal_bar_index=1,
        side="LONG",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
    )
    cfg = load_lab_config()
    _, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    exit_2r = ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0)

    res_no_ts = simulate_batch23_portfolio(
        assets_data={"TESTUSDT": (ct, bars)},
        signals_by_sym={"TESTUSDT": [sig]},
        atr_by_sym={"TESTUSDT": atr},
        qvol_by_sym={"TESTUSDT": qvol},
        exit_mode=exit_2r,
        timeframe="4H",
        profile=p50,
        time_stop_bars=None,
    )
    res_ts12 = simulate_batch23_portfolio(
        assets_data={"TESTUSDT": (ct, bars)},
        signals_by_sym={"TESTUSDT": [sig]},
        atr_by_sym={"TESTUSDT": atr},
        qvol_by_sym={"TESTUSDT": qvol},
        exit_mode=exit_2r,
        timeframe="4H",
        profile=p50,
        time_stop_bars=12,
    )
    tot_no_ts = next(r for r in res_no_ts["rows"] if r["side_slice"] == "TOTAL")
    tot_ts12 = next(r for r in res_ts12["rows"] if r["side_slice"] == "TOTAL")
    assert tot_no_ts["trades_closed"] == 0
    assert tot_ts12["trades_closed"] == 1
    assert tot_ts12["time_stops_closed"] == 1
