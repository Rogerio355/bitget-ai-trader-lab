"""Testes unitários de causalidade estrita (zero look-ahead) para o Lote Empírico 14."""

from __future__ import annotations

import math

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.research.batch11_exits import ExitModeSpec
from bitget_lab.research.batch14_tie_breaker import (
    BATCH14_ARMS,
    TIE_BREAKERS,
    build_causal_tie_breaker_features,
    compute_tie_breaker_score,
    simulate_portfolio_with_tie_breaker,
)
from bitget_lab.risk import ContractSpec, StopModelConfig

_TWO_H_MS = 2 * 3_600_000
_FOUR_H_MS = 4 * 3_600_000
_T0 = 1_704_067_200_000  # 2024-01-01T00:00:00Z


def _make_bars(n: int, step_ms: int, base: float = 100.0, slope: float = 0.25) -> list[OHLCVBar]:
    bars: list[OHLCVBar] = []
    for i in range(n):
        ts = _T0 + i * step_ms
        close = base + slope * i + math.sin(i * 0.37) * 2.5
        open_px = close - math.cos(i * 0.29) * 1.2
        high = max(open_px, close) + 1.1 + (i % 3) * 0.3
        low = min(open_px, close) - 0.9 - (i % 4) * 0.2
        vol = 1000.0 + (i % 7) * 250.0
        bars.append(
            OHLCVBar(
                timestamp_ms=ts,
                close_timestamp_ms=ts + step_ms - 1,
                open=open_px,
                high=high,
                low=low,
                close=close,
                volume=vol,
            )
        )
    return bars


def _mutate_future(bars: list[OHLCVBar], after_close_ts: int, mult: float = 7.5) -> list[OHLCVBar]:
    """Altera violentamente todas as barras cujo fechamento é posterior ao instante causal."""
    out: list[OHLCVBar] = []
    for b in bars:
        if b.close_timestamp_ms > after_close_ts:
            out.append(
                OHLCVBar(
                    timestamp_ms=b.timestamp_ms,
                    close_timestamp_ms=b.close_timestamp_ms,
                    open=b.open * mult,
                    high=b.high * mult * 1.2,
                    low=b.low * mult * 0.8,
                    close=b.close * mult,
                    volume=b.volume * 50.0,
                )
            )
        else:
            out.append(b)
    return out


def test_all_five_tie_breakers_are_strictly_causal_zero_lookahead() -> None:
    """Mutando todas as barras futuras (LTF e 4H ainda aberta), nenhum score pode mudar."""
    assert LIVE_TRADING_ENABLED is False
    assert len(TIE_BREAKERS) == 5

    bars_4h = _make_bars(260, _FOUR_H_MS, base=100.0, slope=0.35)
    # 2H inicia na barra 220 do 4H para que EMA(200) 4H já esteja madura
    ltf_start = _T0 + 220 * _FOUR_H_MS
    bars_2h: list[OHLCVBar] = []
    for i in range(80):
        ts = ltf_start + i * _TWO_H_MS
        close = 175.0 + i * 0.4 + math.sin(i * 0.5) * 2.0
        op = close - 0.8 * math.cos(i * 0.4)
        bars_2h.append(
            OHLCVBar(
                timestamp_ms=ts,
                close_timestamp_ms=ts + _TWO_H_MS - 1,
                open=op,
                high=max(op, close) + 1.2,
                low=min(op, close) - 1.0,
                close=close,
                volume=500.0 + i * 17.0,
            )
        )

    t_idx = 45
    cutoff_close_ts = bars_2h[t_idx].close_timestamp_ms

    mutated_2h = _mutate_future(bars_2h, cutoff_close_ts, mult=9.0)
    mutated_4h = _mutate_future(bars_4h, cutoff_close_ts, mult=0.15)

    feats_orig = build_causal_tie_breaker_features(
        bars=bars_2h, macro_4h=bars_4h, tick_size=0.01, timeframe="2H"
    )
    feats_mut = build_causal_tie_breaker_features(
        bars=mutated_2h, macro_4h=mutated_4h, tick_size=0.01, timeframe="2H"
    )

    for tb in TIE_BREAKERS:
        for side in ("LONG", "SHORT"):
            s_orig = compute_tie_breaker_score(
                mode=tb, features=feats_orig, signal_bar_index=t_idx, side=side
            )
            s_mut = compute_tie_breaker_score(
                mode=tb, features=feats_mut, signal_bar_index=t_idx, side=side
            )
            assert math.isfinite(s_orig), f"{tb}/{side} deve ser finito no índice {t_idx}"
            assert s_orig == s_mut, f"LOOK-AHEAD detectado em {tb}/{side}: {s_orig} != {s_mut}"

    # Verifica simetria de sinal em distance_ema200_4h_desc
    d_long = compute_tie_breaker_score(
        mode="distance_ema200_4h_desc", features=feats_orig, signal_bar_index=t_idx, side="LONG"
    )
    d_short = compute_tie_breaker_score(
        mode="distance_ema200_4h_desc", features=feats_orig, signal_bar_index=t_idx, side="SHORT"
    )
    assert math.isclose(d_long, -d_short, rel_tol=1e-12, abs_tol=1e-12)


def test_signal_body_atr_and_2slot_priority_selection() -> None:
    """Quando 3 sinais disputam 2 slots, o critério deve rejeitar o de menor score."""
    bars_a = _make_bars(40, _TWO_H_MS, base=100.0, slope=0.0)
    # Asset C terá candle de sinal com corpo enorme na barra 20 -> maior signal_body_atr_desc
    bars_c = list(bars_a)
    b20 = bars_c[20]
    bars_c[20] = OHLCVBar(
        timestamp_ms=b20.timestamp_ms,
        close_timestamp_ms=b20.close_timestamp_ms,
        open=b20.close - 8.0,
        high=b20.close + 0.5,
        low=b20.close - 8.2,
        close=b20.close,
        volume=10.0,  # volume minúsculo (perderia em volume_24h)
    )
    # Asset B tem volume gigantesco e corpo minúsculo
    bars_b = [
        OHLCVBar(
            timestamp_ms=b.timestamp_ms,
            close_timestamp_ms=b.close_timestamp_ms,
            open=b.close - 0.01 if i == 20 else b.open,
            high=b.high,
            low=b.low,
            close=b.close,
            volume=50_000.0,
        )
        for i, b in enumerate(bars_a)
    ]
    bars_4h = _make_bars(5, _FOUR_H_MS, base=100.0, slope=0.0)
    ct = ContractSpec(
        symbol="TEST",
        tick_size=0.01,
        lot_size=0.001,
        min_qty=0.001,
        min_notional_usdt=5.0,
        max_leverage=20.0,
        maintenance_margin_rate=0.005,
    )
    sig = EntrySignal(
        strategy_id="TEST",
        signal_bar_index=20,
        side="LONG",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
    )
    assets = {"AAA": (ct, bars_a), "BBB": (ct, bars_b), "CCC": (ct, bars_c)}
    sigs = {"AAA": [sig], "BBB": [sig], "CCC": [sig]}
    feats = {
        s: build_causal_tie_breaker_features(
            bars=b, macro_4h=bars_4h, tick_size=ct.tick_size, timeframe="2H"
        )
        for s, (_, b) in assets.items()
    }
    from bitget_lab.catalog import load_lab_config
    from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles

    _, profile = _derive_batch3_profiles(load_lab_config().get_profile("reference_baseline"))
    exit_2r = ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0)

    res = simulate_portfolio_with_tie_breaker(
        assets_data=assets,
        signals_by_sym=sigs,
        features_by_sym=feats,
        exit_mode=exit_2r,
        timeframe="2H",
        profile=profile,
        exec_mode="taker_taker",
        tie_breaker="signal_body_atr_desc",
    )
    assert res["rej_maxP"] == 1
    assert compute_tie_breaker_score(
        mode="signal_body_atr_desc", features=feats["CCC"], signal_bar_index=20, side="LONG"
    ) > compute_tie_breaker_score(
        mode="signal_body_atr_desc", features=feats["BBB"], signal_bar_index=20, side="LONG"
    )
    assert compute_tie_breaker_score(
        mode="volume_24h", features=feats["BBB"], signal_bar_index=20, side="LONG"
    ) > compute_tie_breaker_score(
        mode="volume_24h", features=feats["CCC"], signal_bar_index=20, side="LONG"
    )


def test_batch14_arms_match_requested_scanners() -> None:
    ids = {a.arm_id for a in BATCH14_ARMS}
    assert ids == {
        "C43_LS_2R",
        "C09_SHORT_2R",
        "S60_SHORT_HYBRID",
        "S60_SHORT_2R",
        "S32_SHORT_2R",
        "C34_LONG_3_5R",
        "C51_SHORT_3_5R",
        "C35_SHORT_HYBRID",
    }
    c35 = next(a for a in BATCH14_ARMS if a.arm_id == "C35_SHORT_HYBRID")
    assert c35.filter_mode == "LOCAL_EMA100_CAUSAL"
    assert c35.exec_modes == ("taker_taker", "maker_taker")
