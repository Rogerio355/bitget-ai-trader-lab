"""Testes unitários offline do Lote Empírico 13 (LONG_AND_SHORT multi-regime)."""

from __future__ import annotations

from bitget_lab.catalog import load_lab_config
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch13_bidirectional import (
    BATCH13_ARMS,
    FILTER_MODES,
    apply_local_ema_filter,
    simulate_bidirectional_portfolio,
)
from bitget_lab.risk import ContractSpec, ExitManagementConfig, StopModelConfig


def _bars(closes: list[float], *, t0: int = 1_704_067_200_000) -> tuple[OHLCVBar, ...]:
    tf_ms = 7_200_000
    out: list[OHLCVBar] = []
    for i, c in enumerate(closes):
        o = closes[i - 1] if i > 0 else c
        hi = max(o, c) + 0.5
        lo = min(o, c) - 0.5
        out.append(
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
    return tuple(out)


def _contract() -> ContractSpec:
    return ContractSpec(
        symbol="TESTUSDT",
        tick_size=0.01,
        lot_size=0.1,
        min_qty=0.1,
        min_notional_usdt=5.0,
        max_leverage=20.0,
        maintenance_margin_rate=0.005,
        maker_fee_rate=0.0002,
        taker_fee_rate=0.0006,
    )


def test_batch13_specs_and_filters() -> None:
    assert len(BATCH13_ARMS) == 12
    assert sum(1 for a in BATCH13_ARMS if a.timeframe == "2H") == 8
    assert sum(1 for a in BATCH13_ARMS if a.timeframe == "30m") == 4
    assert FILTER_MODES == ("4H_EMA200_CAUSAL", "LOCAL_EMA100_CAUSAL", "NO_MACRO_FILTER")


def test_local_ema_filter_causal_direction() -> None:
    closes = [100.0] * 110 + [115.0, 85.0]
    bars = _bars(closes)
    sig_l_ok = EntrySignal(
        strategy_id="S32",
        signal_bar_index=110,
        side="LONG",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
        exit_config=ExitManagementConfig(target_r_multiple=2.0),
    )
    sig_s_bad = EntrySignal(
        strategy_id="S32",
        signal_bar_index=110,
        side="SHORT",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
        exit_config=ExitManagementConfig(target_r_multiple=2.0),
    )
    sig_s_ok = EntrySignal(
        strategy_id="S32",
        signal_bar_index=111,
        side="SHORT",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
        exit_config=ExitManagementConfig(target_r_multiple=2.0),
    )
    kept = apply_local_ema_filter([sig_l_ok, sig_s_bad, sig_s_ok], bars, ema_period=100)
    assert [(s.signal_bar_index, s.side) for s in kept] == [(110, "LONG"), (111, "SHORT")]


def test_bidirectional_portfolio_separates_long_short_total() -> None:
    closes = [100.0, 100.0, 106.0, 106.0, 100.0, 100.0, 94.0, 94.0]
    bars = _bars(closes)
    sig_l = EntrySignal(
        strategy_id="C09",
        signal_bar_index=0,
        side="LONG",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
        exit_config=ExitManagementConfig(target_r_multiple=2.0),
    )
    sig_s = EntrySignal(
        strategy_id="C09",
        signal_bar_index=4,
        side="SHORT",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
        exit_config=ExitManagementConfig(target_r_multiple=2.0),
    )
    _, p50 = _derive_batch3_profiles(load_lab_config().get_profile("reference_baseline"))
    res = simulate_bidirectional_portfolio(
        assets_data={"TESTUSDT": (_contract(), bars)},
        signals_by_sym={"TESTUSDT": [sig_l, sig_s]},
        atr_by_sym={"TESTUSDT": [1.0] * len(bars)},
        qvol_by_sym={"TESTUSDT": [100_000.0 * i for i in range(len(bars) + 1)]},
        exit_mode=BATCH13_ARMS[1].exit_mode,
        timeframe="2H",
        profile=p50,
        exec_mode="taker_taker",
    )
    by_slice = {r["side_slice"]: r for r in res["rows"]}
    assert by_slice["TOTAL"]["trades_closed"] == 2
    assert by_slice["LONG"]["trades_closed"] == 1
    assert by_slice["SHORT"]["trades_closed"] == 1
    assert by_slice["LONG"]["insufficient_evidence"] is True
    assert by_slice["SHORT"]["insufficient_evidence"] is True
