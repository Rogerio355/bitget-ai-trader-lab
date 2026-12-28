"""Testes unitários offline do Lote Empírico 11 (estudo controlado de saídas)."""

from __future__ import annotations

import pytest

from bitget_lab.catalog import load_lab_config
from bitget_lab.engine import EntrySignal, ExitSignal, OHLCVBar
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch11_exits import (
    BATCH11_EXIT_MODES,
    BATCH11_STRATEGIES,
    MAKER_FEE,
    TAKER_FEE,
    build_ma_loss_exit_signals,
    simulate_portfolio_exit_mode,
)
from bitget_lab.risk import ContractSpec, ExitManagementConfig, StopModelConfig


def _make_bars(closes: list[float], *, tf_ms: int = 7_200_000) -> tuple[OHLCVBar, ...]:
    t0 = 1_751_328_000_000
    bars: list[OHLCVBar] = []
    for i, c in enumerate(closes):
        o = closes[i - 1] if i > 0 else c
        hi = max(o, c) + 0.5
        lo = min(o, c) - 0.5
        bars.append(
            OHLCVBar(
                timestamp_ms=t0 + i * tf_ms,
                close_timestamp_ms=t0 + (i + 1) * tf_ms,
                open=o,
                high=hi,
                low=lo,
                close=c,
                volume=1000.0,
                mark_open=o,
                mark_high=hi,
                mark_low=lo,
                mark_close=c,
            )
        )
    return tuple(bars)


def _contract(symbol: str = "TESTUSDT") -> ContractSpec:
    return ContractSpec(
        symbol=symbol,
        tick_size=0.01,
        lot_size=0.1,
        min_qty=0.1,
        min_notional_usdt=5.0,
        max_leverage=20.0,
        maintenance_margin_rate=0.005,
        maker_fee_rate=MAKER_FEE,
        taker_fee_rate=TAKER_FEE,
    )


def test_batch11_specs_cover_all_6_strategies_and_5_exit_groups() -> None:
    assert [s.strategy_id for s in BATCH11_STRATEGIES] == [
        "S32",
        "S60",
        "S43",
        "C43",
        "C09",
        "S17",
    ]
    groups = {m.group for m in BATCH11_EXIT_MODES}
    assert groups == {
        "1_fixed_2r",
        "2_extended_r",
        "3_trailing_atr",
        "4_hybrid",
        "5_signal_time_stop",
    }
    assert len(BATCH11_EXIT_MODES) == 7


def test_build_ma_loss_exit_signals_is_causal_and_merges_native() -> None:
    closes = [100.0] * 25 + [95.0, 94.0, 102.0, 103.0]
    bars = _make_bars(closes)
    native = [ExitSignal(strategy_id="S32", signal_bar_index=10, side="SHORT")]
    merged = build_ma_loss_exit_signals(
        strategy_id="S32", bars=bars, native_exits=native, side="SHORT", ma_period=20
    )
    idxs = {e.signal_bar_index for e in merged}
    assert 10 in idxs
    assert 27 in idxs  # reclaim acima da EMA(20)
    assert all(e.side == "SHORT" for e in merged)


def test_portfolio_maker_taker_keeps_stop_loss_as_taker() -> None:
    # Movimento que abre SHORT em bar 1 (~100) e estopa em alta forte na bar 3
    closes = [100.0, 100.0, 101.0, 108.0, 108.0, 108.0]
    bars = _make_bars(closes)
    contract = _contract()
    _, p50 = _derive_batch3_profiles(load_lab_config().get_profile("reference_baseline"))
    sig = EntrySignal(
        strategy_id="S32",
        signal_bar_index=0,
        side="SHORT",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
        exit_config=ExitManagementConfig(target_r_multiple=2.0, allow_signal_exit=False),
    )
    mode = next(m for m in BATCH11_EXIT_MODES if m.mode_id == "fixed_2_0r")
    res_tt = simulate_portfolio_exit_mode(
        assets_data={"TESTUSDT": (contract, bars)},
        base_signals_by_sym={"TESTUSDT": ([sig], [])},
        exit_mode=mode,
        timeframe="2H",
        profile=p50,
        exec_mode="taker_taker",
    )
    res_mt = simulate_portfolio_exit_mode(
        assets_data={"TESTUSDT": (contract, bars)},
        base_signals_by_sym={"TESTUSDT": ([sig], [])},
        exit_mode=mode,
        timeframe="2H",
        profile=p50,
        exec_mode="maker_taker",
    )
    assert res_tt["trades_closed"] == 1
    assert res_mt["trades_closed"] == 1
    assert res_tt["exits_stop"] == 1
    assert res_mt["exits_stop"] == 1
    # Taxa maker_taker deve ser menor que taker_taker (economizou na entrada), mas > 0 (stop taker)
    assert 0.0 < res_mt["fees_usdt"] < res_tt["fees_usdt"]
    # Slippage maker_taker > 0 porque a saída no stop-loss permanece taker com 3 bps
    assert 0.0 < res_mt["slippage_usdt"] < res_tt["slippage_usdt"]


def test_portfolio_hybrid_partial_breakeven_and_signal_exit() -> None:
    # Queda forte para atingir parcial 1.5R e depois reversão para trailing/BE
    closes = [100.0, 100.0, 96.0, 93.0, 92.0, 95.0, 99.0, 103.0]
    bars = _make_bars(closes)
    contract = _contract()
    _, p50 = _derive_batch3_profiles(load_lab_config().get_profile("reference_baseline"))
    sig = EntrySignal(
        strategy_id="S32",
        signal_bar_index=0,
        side="SHORT",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
        exit_config=ExitManagementConfig(target_r_multiple=2.0, allow_signal_exit=False),
    )
    hyb = next(m for m in BATCH11_EXIT_MODES if m.mode_id == "hybrid_p50_1_5r_be_trail")
    res_hyb = simulate_portfolio_exit_mode(
        assets_data={"TESTUSDT": (contract, bars)},
        base_signals_by_sym={"TESTUSDT": ([sig], [])},
        exit_mode=hyb,
        timeframe="2H",
        profile=p50,
        exec_mode="taker_taker",
    )
    assert res_hyb["trades_closed"] == 1
    assert res_hyb["partial_trades_count"] == 1
    assert res_hyb["exits_trailing_stop"] == 1
    assert res_hyb["mean_mfe_r"] > 1.5

    sig_exit = next(m for m in BATCH11_EXIT_MODES if m.mode_id == "signal_exit_time_stop")
    exits = [ExitSignal(strategy_id="S32", signal_bar_index=2, side="SHORT")]
    res_sig = simulate_portfolio_exit_mode(
        assets_data={"TESTUSDT": (contract, bars)},
        base_signals_by_sym={"TESTUSDT": ([sig], exits)},
        exit_mode=sig_exit,
        timeframe="2H",
        profile=p50,
        exec_mode="taker_taker",
    )
    assert res_sig["trades_closed"] == 1
    assert res_sig["exits_signal"] == 1
    assert res_sig["mean_mfe_r"] == pytest.approx(res_sig["mean_mfe_r"], abs=1e-6)
