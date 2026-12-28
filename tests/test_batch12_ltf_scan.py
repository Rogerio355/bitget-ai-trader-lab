"""Testes unitários offline do Lote Empírico 12 (122 templates LTF)."""

from __future__ import annotations

from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.research.batch12_ltf_scan import (
    BATCH12_5M_CONTROL_IDS,
    BATCH12_EXIT_MODES,
    BATCH12_SYMBOLS,
    classify_subregime,
    load_all_batch12_arms,
    run_fast_causal_exit_sim,
)
from bitget_lab.risk import ContractSpec, ExitManagementConfig, StopModelConfig


def _bars(
    closes: list[float], *, tf_ms: int = 1_800_000, t0: int = 1_766_620_800_000
) -> tuple[OHLCVBar, ...]:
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


def test_catalog_arms_and_universe_counts() -> None:
    arms = load_all_batch12_arms()
    assert len(arms) == 244
    assert sum(1 for a in arms if a.side == "LONG") == 122
    assert sum(1 for a in arms if a.side == "SHORT") == 122
    assert len(BATCH12_SYMBOLS) == 20
    assert len(set(BATCH12_SYMBOLS)) == 20
    assert len(BATCH12_5M_CONTROL_IDS) == 12
    assert {a.arm_id for a in arms} >= BATCH12_5M_CONTROL_IDS
    assert [m.mode_id for m in BATCH12_EXIT_MODES] == [
        "fixed_2_0r",
        "fixed_3_5r",
        "hybrid_p50_2_0r_be_trail",
    ]


def test_subregime_classification_and_fast_engine_maker_taker() -> None:
    assert classify_subregime(1_766_620_800_000) == "A"  # 2025-12-25
    assert classify_subregime(1_777_593_600_000) == "B"  # 2026-05-01
    assert classify_subregime(1_788_220_800_000) == "C"  # 2026-09-01

    bars = _bars([100.0, 100.0, 101.0, 108.0, 108.0, 108.0])
    atr14 = [1.0] * len(bars)
    sig = EntrySignal(
        strategy_id="S32",
        signal_bar_index=0,
        side="SHORT",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
        exit_config=ExitManagementConfig(target_r_multiple=2.0, allow_signal_exit=False),
    )
    res = run_fast_causal_exit_sim(
        contract=_contract(),
        bars=bars,
        atr14=atr14,
        entries=[sig],
        exit_mode=BATCH12_EXIT_MODES[0],
        timeframe="30m",
    )
    tt = res["taker_taker"]
    mt = res["maker_taker"]
    assert tt["trades_closed"] == 1
    assert mt["trades_closed"] == 1
    assert tt["exits_stop"] == 1
    # maker_taker economiza apenas na entrada; saída no stop continua taker (< 0 em ambos)
    assert tt["net_sum_usdt"] < mt["net_sum_usdt"] < 0.0
    assert tt["sub_A_trades"] == 1
