"""Causal signal generators for all 122 catalog templates (S01–S71 and C01–C51)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any, Literal

from bitget_lab.candles import CANDLE_PATTERN_DETECTORS, CandlePatternConfig, detect_pattern
from bitget_lab.data.aggregation import align_htf_to_ltf
from bitget_lab.engine.types import EntrySignal, ExitSignal, OHLCVBar
from bitget_lab.indicators import (
    adx,
    atr,
    bollinger_bands,
    cci,
    donchian_channel,
    ema,
    hma,
    ichimoku,
    keltner_channel,
    macd,
    mfi,
    obv,
    parabolic_sar,
    roc,
    rolling_vwap,
    rsi,
    sma,
    stoch_rsi,
    stochastic,
    supertrend,
    volume_spike,
    williams_r,
)
from bitget_lab.risk.stops_targets import ExitManagementConfig, StopModelConfig

SideMode = Literal["LONG", "SHORT", "LONG_AND_SHORT"]

_PRICE_MA_SPECS: dict[str, tuple[str, int]] = {
    "S01": ("ema", 7),
    "S02": ("ema", 20),
    "S03": ("ema", 50),
    "S04": ("ema", 100),
    "S05": ("ema", 200),
    "S06": ("sma", 7),
    "S07": ("sma", 20),
    "S08": ("sma", 50),
    "S09": ("sma", 100),
    "S10": ("sma", 200),
}

_MA_CROSS_SPECS: dict[str, tuple[str, int, str, int]] = {
    "S11": ("ema", 7, "ema", 20),
    "S12": ("ema", 7, "ema", 50),
    "S13": ("ema", 7, "ema", 100),
    "S14": ("ema", 7, "ema", 200),
    "S15": ("ema", 20, "ema", 50),
    "S16": ("ema", 20, "ema", 100),
    "S17": ("ema", 20, "ema", 200),
    "S18": ("ema", 50, "ema", 100),
    "S19": ("ema", 50, "ema", 200),
    "S20": ("ema", 100, "ema", 200),
    "S21": ("sma", 7, "sma", 20),
    "S22": ("sma", 20, "sma", 50),
    "S23": ("sma", 20, "sma", 100),
    "S24": ("sma", 20, "sma", 200),
    "S25": ("sma", 50, "sma", 200),
    "S26": ("ema", 20, "sma", 50),
    "S27": ("sma", 20, "ema", 50),
    "S28": ("ema", 50, "sma", 200),
    "S29": ("sma", 50, "ema", 200),
}


def _fin(*vals: float) -> bool:
    return all(math.isfinite(v) for v in vals)


def _cross_up(a: Sequence[float], b: Sequence[float], i: int) -> bool:
    if i < 1 or not _fin(a[i - 1], b[i - 1], a[i], b[i]):
        return False
    return a[i - 1] <= b[i - 1] and a[i] > b[i]


def _cross_down(a: Sequence[float], b: Sequence[float], i: int) -> bool:
    if i < 1 or not _fin(a[i - 1], b[i - 1], a[i], b[i]):
        return False
    return a[i - 1] >= b[i - 1] and a[i] < b[i]


def _cross_level_up(series: Sequence[float], level: float, i: int) -> bool:
    if i < 1 or not _fin(series[i - 1], series[i]):
        return False
    return series[i - 1] <= level and series[i] > level


def _cross_level_down(series: Sequence[float], level: float, i: int) -> bool:
    if i < 1 or not _fin(series[i - 1], series[i]):
        return False
    return series[i - 1] >= level and series[i] < level


def _ma(series: Sequence[float], kind: str, period: int) -> list[float]:
    return ema(series, period) if kind == "ema" else sma(series, period)


def _allow_side(side: Literal["LONG", "SHORT"], mode: SideMode) -> bool:
    return mode == "LONG_AND_SHORT" or mode == side


def _emit_market_signals(
    strategy_id: str,
    n: int,
    long_cond: Sequence[bool],
    short_cond: Sequence[bool],
    side_mode: SideMode,
    stop_config: StopModelConfig,
    exit_config: ExitManagementConfig,
    long_exit_cond: Sequence[bool] | None = None,
    short_exit_cond: Sequence[bool] | None = None,
) -> tuple[list[EntrySignal], list[ExitSignal]]:
    entries: list[EntrySignal] = []
    exits: list[ExitSignal] = []
    l_exit = long_exit_cond if long_exit_cond is not None else short_cond
    s_exit = short_exit_cond if short_exit_cond is not None else long_cond

    for i in range(n):
        if _allow_side("LONG", side_mode):
            if l_exit[i]:
                exits.append(ExitSignal(strategy_id=strategy_id, signal_bar_index=i, side="LONG"))
            if long_cond[i]:
                entries.append(
                    EntrySignal(
                        strategy_id=strategy_id,
                        signal_bar_index=i,
                        side="LONG",
                        order_type="MARKET_NEXT_OPEN",
                        stop_config=stop_config,
                        exit_config=exit_config,
                    )
                )
        if _allow_side("SHORT", side_mode):
            if s_exit[i]:
                exits.append(ExitSignal(strategy_id=strategy_id, signal_bar_index=i, side="SHORT"))
            if short_cond[i]:
                entries.append(
                    EntrySignal(
                        strategy_id=strategy_id,
                        signal_bar_index=i,
                        side="SHORT",
                        order_type="MARKET_NEXT_OPEN",
                        stop_config=stop_config,
                        exit_config=exit_config,
                    )
                )
    return entries, exits


def default_parameters_for_strategy(strategy_id: str) -> dict[str, Any]:
    """Return documented default baseline parameters for a catalog strategy ID."""
    if strategy_id in _PRICE_MA_SPECS:
        kind, period = _PRICE_MA_SPECS[strategy_id]
        return {"ma_type": kind.upper(), "period": period}
    if strategy_id in _MA_CROSS_SPECS:
        fk, fp, sk, sp = _MA_CROSS_SPECS[strategy_id]
        return {"fast_type": fk.upper(), "fast": fp, "slow_type": sk.upper(), "slow": sp}
    if strategy_id in CANDLE_PATTERN_DETECTORS:
        return {"family": "candlestick", "pattern_id": strategy_id, "order_type": "STOP_ENTRY"}
    return {"preset": "catalog_v2_baseline_default"}


def generate_strategy_signals(
    *,
    strategy_id: str,
    bars: Sequence[OHLCVBar],
    side_mode: SideMode = "LONG_AND_SHORT",
    htf_bars: Sequence[OHLCVBar] | None = None,
    stop_config: StopModelConfig | None = None,
    exit_config: ExitManagementConfig | None = None,
    candle_config: CandlePatternConfig | None = None,
) -> tuple[list[EntrySignal], list[ExitSignal]]:
    """Generate strictly causal entry and exit signals for any catalog ID (S01–S71, C01–C51).

    Zero look-ahead: every signal emitted at `signal_bar_index=i` uses only closed
    bars `<= i` (and closed HTF bars with `close_timestamp_ms <= bars[i].close_timestamp_ms`).
    """
    stop_cfg = stop_config or StopModelConfig()
    exit_cfg = exit_config or ExitManagementConfig()
    n = len(bars)
    if n == 0:
        return [], []

    opens = [b.open for b in bars]
    highs = [b.high for b in bars]
    lows = [b.low for b in bars]
    closes = [b.close for b in bars]
    volumes = [b.volume for b in bars]

    # 1. Candlestick / Price Action templates C01–C51 -> pending STOP_ENTRY orders
    if strategy_id in CANDLE_PATTERN_DETECTORS:
        pat_sigs = detect_pattern(strategy_id, opens, highs, lows, closes, candle_config)
        entries: list[EntrySignal] = []
        for ps in pat_sigs:
            if not _allow_side(ps.side, side_mode):
                continue
            entries.append(
                EntrySignal(
                    strategy_id=strategy_id,
                    signal_bar_index=ps.bar_index,
                    side=ps.side,
                    order_type="STOP_ENTRY",
                    trigger_price=ps.trigger_price,
                    invalidation_price=ps.invalidation_price,
                    expiry_bars=ps.expiry_bars,
                    stop_config=StopModelConfig(mode="explicit"),
                    explicit_stop_price=ps.stop_loss_price,
                    exit_config=exit_cfg,
                )
            )
        return entries, []

    # 2. Moving-average single-TF templates S01–S29
    if strategy_id in _PRICE_MA_SPECS:
        kind, period = _PRICE_MA_SPECS[strategy_id]
        line = _ma(closes, kind, period)
        long_c = [_cross_up(closes, line, i) for i in range(n)]
        short_c = [_cross_down(closes, line, i) for i in range(n)]
        return _emit_market_signals(strategy_id, n, long_c, short_c, side_mode, stop_cfg, exit_cfg)

    if strategy_id in _MA_CROSS_SPECS:
        fk, fp, sk, sp = _MA_CROSS_SPECS[strategy_id]
        fast = _ma(closes, fk, fp)
        slow = _ma(closes, sk, sp)
        long_c = [_cross_up(fast, slow, i) for i in range(n)]
        short_c = [_cross_down(fast, slow, i) for i in range(n)]
        return _emit_market_signals(strategy_id, n, long_c, short_c, side_mode, stop_cfg, exit_cfg)

    # 3. Composite MA, Pullbacks, Oscillators, Bands, Trend, Volume (S30–S66)
    if strategy_id in ("S30", "S31", "S32", "S33"):
        return _signals_ma_alignment(strategy_id, closes, side_mode, stop_cfg, exit_cfg)

    if strategy_id in ("S34", "S35", "S36", "S37"):
        return _signals_ma_pullback_slope(
            strategy_id, highs, lows, closes, side_mode, stop_cfg, exit_cfg
        )

    if strategy_id in ("S38", "S39", "S40", "S41"):
        return _signals_macd_family(strategy_id, closes, volumes, side_mode, stop_cfg, exit_cfg)

    if strategy_id in ("S42", "S43", "S44", "S45"):
        return _signals_rsi_family(strategy_id, highs, lows, closes, side_mode, stop_cfg, exit_cfg)

    if strategy_id in ("S46", "S47", "S48", "S49", "S50"):
        return _signals_oscillators(strategy_id, highs, lows, closes, side_mode, stop_cfg, exit_cfg)

    if strategy_id in ("S51", "S52", "S53", "S54", "S55", "S56", "S57"):
        return _signals_bands_volatility(
            strategy_id, highs, lows, closes, volumes, side_mode, stop_cfg, exit_cfg
        )

    if strategy_id in ("S58", "S59", "S60", "S61"):
        return _signals_trend_family(
            strategy_id, highs, lows, closes, side_mode, stop_cfg, exit_cfg
        )

    if strategy_id in ("S62", "S63", "S64", "S65", "S66"):
        return _signals_volume_hma(
            strategy_id, highs, lows, closes, volumes, side_mode, stop_cfg, exit_cfg
        )

    # 4. Multi-timeframe templates S67–S71 (strictly causal HTF alignment)
    if strategy_id in ("S67", "S68", "S69", "S70", "S71"):
        if not htf_bars:
            raise ValueError(f"Strategy {strategy_id} is MTF and requires closed htf_bars.")
        return _signals_mtf_family(strategy_id, bars, htf_bars, side_mode, stop_cfg, exit_cfg)

    raise KeyError(f"Unsupported strategy ID: {strategy_id!r}")


def _signals_ma_alignment(
    sid: str,
    closes: list[float],
    side_mode: SideMode,
    stop_cfg: StopModelConfig,
    exit_cfg: ExitManagementConfig,
) -> tuple[list[EntrySignal], list[ExitSignal]]:
    n = len(closes)
    long_c = [False] * n
    short_c = [False] * n
    if sid == "S30":
        m1, m2, m3 = ema(closes, 7), ema(closes, 20), ema(closes, 200)
    elif sid == "S31":
        m1, m2, m3 = ema(closes, 20), ema(closes, 50), ema(closes, 200)
    elif sid == "S32":
        m1, m2, m3 = sma(closes, 20), sma(closes, 50), sma(closes, 200)
    else:
        e7, e20, e50, e100, e200 = (
            ema(closes, 7),
            ema(closes, 20),
            ema(closes, 50),
            ema(closes, 100),
            ema(closes, 200),
        )
        for i in range(1, n):
            if _fin(e7[i], e20[i], e50[i], e100[i], e200[i], e7[i - 1], e20[i - 1]):
                bull = e7[i] > e20[i] > e50[i] > e100[i] > e200[i] and e7[i] > e7[i - 1]
                prev_bull = e7[i - 1] > e20[i - 1] > e50[i - 1] > e100[i - 1] > e200[i - 1]
                bear = e7[i] < e20[i] < e50[i] < e100[i] < e200[i] and e7[i] < e7[i - 1]
                prev_bear = e7[i - 1] < e20[i - 1] < e50[i - 1] < e100[i - 1] < e200[i - 1]
                long_c[i] = bull and not prev_bull
                short_c[i] = bear and not prev_bear
        return _emit_market_signals(sid, n, long_c, short_c, side_mode, stop_cfg, exit_cfg)

    for i in range(1, n):
        if _fin(m1[i], m2[i], m3[i], m1[i - 1], m2[i - 1], m3[i - 1]):
            bull_now = m1[i] > m2[i] > m3[i] and closes[i] > m1[i]
            bull_prev = m1[i - 1] > m2[i - 1] > m3[i - 1] and closes[i - 1] > m1[i - 1]
            bear_now = m1[i] < m2[i] < m3[i] and closes[i] < m1[i]
            bear_prev = m1[i - 1] < m2[i - 1] < m3[i - 1] and closes[i - 1] < m1[i - 1]
            long_c[i] = bull_now and not bull_prev
            short_c[i] = bear_now and not bear_prev
    return _emit_market_signals(sid, n, long_c, short_c, side_mode, stop_cfg, exit_cfg)


def _signals_ma_pullback_slope(
    sid: str,
    highs: list[float],
    lows: list[float],
    closes: list[float],
    side_mode: SideMode,
    stop_cfg: StopModelConfig,
    exit_cfg: ExitManagementConfig,
) -> tuple[list[EntrySignal], list[ExitSignal]]:
    n = len(closes)
    long_c = [False] * n
    short_c = [False] * n
    if sid in ("S34", "S35"):
        fast = ema(closes, 20) if sid == "S34" else sma(closes, 20)
        slow = ema(closes, 200) if sid == "S34" else sma(closes, 200)
        for i in range(1, n):
            if _fin(fast[i], slow[i], lows[i], highs[i], closes[i]):
                long_c[i] = closes[i] > slow[i] and lows[i] <= fast[i] and closes[i] > fast[i]
                short_c[i] = closes[i] < slow[i] and highs[i] >= fast[i] and closes[i] < fast[i]
    elif sid == "S36":
        e200 = ema(closes, 200)
        r = rsi(closes, 14)
        for i in range(2, n):
            if _fin(e200[i], r[i], r[i - 1], r[i - 2]):
                long_c[i] = closes[i] > e200[i] and r[i - 1] <= 45.0 and r[i] > 50.0
                short_c[i] = closes[i] < e200[i] and r[i - 1] >= 55.0 and r[i] < 50.0
    else:  # S37
        e50 = ema(closes, 50)
        dc = donchian_channel(highs, lows, 20)
        for i in range(5, n):
            if _fin(e50[i], e50[i - 5], dc.upper[i - 1], dc.lower[i - 1]):
                long_c[i] = e50[i] > e50[i - 5] and closes[i] > dc.upper[i - 1]
                short_c[i] = e50[i] < e50[i - 5] and closes[i] < dc.lower[i - 1]
    return _emit_market_signals(sid, n, long_c, short_c, side_mode, stop_cfg, exit_cfg)


def _signals_macd_family(
    sid: str,
    closes: list[float],
    volumes: list[float],
    side_mode: SideMode,
    stop_cfg: StopModelConfig,
    exit_cfg: ExitManagementConfig,
) -> tuple[list[EntrySignal], list[ExitSignal]]:
    n = len(closes)
    m = macd(closes, 12, 26, 9)
    long_c = [False] * n
    short_c = [False] * n
    if sid == "S38":
        long_c = [_cross_up(m.macd, m.signal, i) for i in range(n)]
        short_c = [_cross_down(m.macd, m.signal, i) for i in range(n)]
    elif sid == "S39":
        long_c = [_cross_level_up(m.macd, 0.0, i) for i in range(n)]
        short_c = [_cross_level_down(m.macd, 0.0, i) for i in range(n)]
    elif sid == "S40":
        vma = sma(volumes, 20)
        for i in range(1, n):
            if _fin(m.histogram[i], m.histogram[i - 1], vma[i]):
                vol_ok = volumes[i] >= vma[i]
                long_c[i] = m.histogram[i - 1] <= 0.0 and m.histogram[i] > 0.0 and vol_ok
                short_c[i] = m.histogram[i - 1] >= 0.0 and m.histogram[i] < 0.0 and vol_ok
    else:  # S41
        r = rsi(closes, 14)
        for i in range(1, n):
            if _fin(r[i]):
                long_c[i] = _cross_up(m.macd, m.signal, i) and r[i] > 50.0
                short_c[i] = _cross_down(m.macd, m.signal, i) and r[i] < 50.0
    return _emit_market_signals(sid, n, long_c, short_c, side_mode, stop_cfg, exit_cfg)


def _signals_rsi_family(
    sid: str,
    highs: list[float],
    lows: list[float],
    closes: list[float],
    side_mode: SideMode,
    stop_cfg: StopModelConfig,
    exit_cfg: ExitManagementConfig,
) -> tuple[list[EntrySignal], list[ExitSignal]]:
    n = len(closes)
    r = rsi(closes, 14)
    long_c = [False] * n
    short_c = [False] * n
    if sid == "S42":
        long_c = [_cross_level_up(r, 30.0, i) for i in range(n)]
        short_c = [_cross_level_down(r, 70.0, i) for i in range(n)]
    elif sid == "S43":
        e200 = ema(closes, 200)
        for i in range(1, n):
            if _fin(e200[i], r[i], r[i - 1]):
                long_c[i] = closes[i] > e200[i] and r[i - 1] <= 45.0 and r[i] > 50.0
                short_c[i] = closes[i] < e200[i] and r[i - 1] >= 55.0 and r[i] < 50.0
    elif sid == "S44":
        long_c = [_cross_level_up(r, 50.0, i) for i in range(n)]
        short_c = [_cross_level_down(r, 50.0, i) for i in range(n)]
    else:  # S45: Causal RSI divergence using confirmed 3-bar pivots only
        last_low_px: float | None = None
        last_low_rsi: float | None = None
        last_high_px: float | None = None
        last_high_rsi: float | None = None
        for i in range(6, n):
            p = i - 3
            if _fin(r[p], lows[p], highs[p]):
                if lows[p] == min(lows[p - 3 : p + 4]):
                    if last_low_px is not None and last_low_rsi is not None:
                        if lows[p] < last_low_px and r[p] > last_low_rsi:
                            long_c[i] = True
                    last_low_px = lows[p]
                    last_low_rsi = r[p]
                if highs[p] == max(highs[p - 3 : p + 4]):
                    if last_high_px is not None and last_high_rsi is not None:
                        if highs[p] > last_high_px and r[p] < last_high_rsi:
                            short_c[i] = True
                    last_high_px = highs[p]
                    last_high_rsi = r[p]
    return _emit_market_signals(sid, n, long_c, short_c, side_mode, stop_cfg, exit_cfg)


def _signals_oscillators(
    sid: str,
    highs: list[float],
    lows: list[float],
    closes: list[float],
    side_mode: SideMode,
    stop_cfg: StopModelConfig,
    exit_cfg: ExitManagementConfig,
) -> tuple[list[EntrySignal], list[ExitSignal]]:
    n = len(closes)
    long_c = [False] * n
    short_c = [False] * n
    if sid == "S46":
        st = stochastic(highs, lows, closes, 14, 3, 3)
        for i in range(1, n):
            if _fin(st.k[i], st.d[i]):
                long_c[i] = _cross_up(st.k, st.d, i) and st.k[i] < 20.0
                short_c[i] = _cross_down(st.k, st.d, i) and st.k[i] > 80.0
    elif sid == "S47":
        sr = stoch_rsi(closes, 14, 14, 3, 3)
        for i in range(1, n):
            if _fin(sr.k[i], sr.d[i]):
                long_c[i] = _cross_up(sr.k, sr.d, i) and sr.k[i] < 20.0
                short_c[i] = _cross_down(sr.k, sr.d, i) and sr.k[i] > 80.0
    elif sid == "S48":
        c = cci(highs, lows, closes, 20)
        long_c = [_cross_level_up(c, 100.0, i) for i in range(n)]
        short_c = [_cross_level_down(c, -100.0, i) for i in range(n)]
    elif sid == "S49":
        wr = williams_r(highs, lows, closes, 14)
        long_c = [_cross_level_up(wr, -80.0, i) for i in range(n)]
        short_c = [_cross_level_down(wr, -20.0, i) for i in range(n)]
    else:  # S50
        rc = roc(closes, 12)
        long_c = [_cross_level_up(rc, 0.0, i) for i in range(n)]
        short_c = [_cross_level_down(rc, 0.0, i) for i in range(n)]
    return _emit_market_signals(sid, n, long_c, short_c, side_mode, stop_cfg, exit_cfg)


def _signals_bands_volatility(
    sid: str,
    highs: list[float],
    lows: list[float],
    closes: list[float],
    volumes: list[float],
    side_mode: SideMode,
    stop_cfg: StopModelConfig,
    exit_cfg: ExitManagementConfig,
) -> tuple[list[EntrySignal], list[ExitSignal]]:
    n = len(closes)
    long_c = [False] * n
    short_c = [False] * n
    long_ex: list[bool] | None = None
    short_ex: list[bool] | None = None

    if sid == "S51":
        bb = bollinger_bands(closes, 20, 2.0)
        for i in range(1, n):
            if _fin(bb.lower[i - 1], bb.lower[i], bb.upper[i - 1], bb.upper[i]):
                long_c[i] = closes[i - 1] < bb.lower[i - 1] and closes[i] >= bb.lower[i]
                short_c[i] = closes[i - 1] > bb.upper[i - 1] and closes[i] <= bb.upper[i]
    elif sid == "S52":
        bb = bollinger_bands(closes, 20, 2.0)
        vma = sma(volumes, 20)
        for i in range(1, n):
            if _fin(bb.upper[i], bb.lower[i], vma[i]):
                vol_ok = volumes[i] >= vma[i]
                long_c[i] = _cross_up(closes, bb.upper, i) and vol_ok
                short_c[i] = _cross_down(closes, bb.lower, i) and vol_ok
    elif sid == "S53":
        bb = bollinger_bands(closes, 20, 2.0)
        kc = keltner_channel(highs, lows, closes, 20, 20, 1.5)
        for i in range(1, n):
            if _fin(
                bb.upper[i - 1],
                bb.lower[i - 1],
                kc.upper[i - 1],
                kc.lower[i - 1],
                bb.upper[i],
                bb.lower[i],
            ):
                was_squeezed = (
                    bb.upper[i - 1] < kc.upper[i - 1] and bb.lower[i - 1] > kc.lower[i - 1]
                )
                long_c[i] = was_squeezed and closes[i] > bb.upper[i]
                short_c[i] = was_squeezed and closes[i] < bb.lower[i]
    elif sid == "S54":
        kc = keltner_channel(highs, lows, closes, 20, 20, 1.5)
        long_c = [_cross_up(closes, kc.upper, i) for i in range(n)]
        short_c = [_cross_down(closes, kc.lower, i) for i in range(n)]
    elif sid in ("S55", "S56"):
        entry_p, exit_p = (20, 10) if sid == "S55" else (55, 20)
        dc_in = donchian_channel(highs, lows, entry_p)
        dc_out = donchian_channel(highs, lows, exit_p)
        long_ex = [False] * n
        short_ex = [False] * n
        for i in range(1, n):
            if _fin(dc_in.upper[i - 1], dc_in.lower[i - 1]):
                long_c[i] = closes[i] > dc_in.upper[i - 1]
                short_c[i] = closes[i] < dc_in.lower[i - 1]
            if _fin(dc_out.lower[i - 1], dc_out.upper[i - 1]):
                long_ex[i] = closes[i] < dc_out.lower[i - 1]
                short_ex[i] = closes[i] > dc_out.upper[i - 1]
    else:  # S57
        a = atr(highs, lows, closes, 14)
        a_ma = sma(a, 50)
        dc = donchian_channel(highs, lows, 20)
        for i in range(2, n):
            if _fin(a[i], a[i - 1], a_ma[i - 1], dc.upper[i - 1], dc.lower[i - 1]):
                expanding = a[i - 1] < a_ma[i - 1] and a[i] > a[i - 1]
                long_c[i] = expanding and closes[i] > dc.upper[i - 1]
                short_c[i] = expanding and closes[i] < dc.lower[i - 1]

    return _emit_market_signals(
        sid, n, long_c, short_c, side_mode, stop_cfg, exit_cfg, long_ex, short_ex
    )


def _signals_trend_family(
    sid: str,
    highs: list[float],
    lows: list[float],
    closes: list[float],
    side_mode: SideMode,
    stop_cfg: StopModelConfig,
    exit_cfg: ExitManagementConfig,
) -> tuple[list[EntrySignal], list[ExitSignal]]:
    n = len(closes)
    long_c = [False] * n
    short_c = [False] * n
    if sid == "S58":
        res = adx(highs, lows, closes, 14)
        for i in range(1, n):
            if _fin(res.adx[i], res.plus_di[i], res.minus_di[i]):
                long_c[i] = res.adx[i] >= 20.0 and _cross_up(res.plus_di, res.minus_di, i)
                short_c[i] = res.adx[i] >= 20.0 and _cross_down(res.plus_di, res.minus_di, i)
    elif sid == "S59":
        st = supertrend(highs, lows, closes, 10, 3.0)
        for i in range(1, n):
            long_c[i] = st.direction[i - 1] == -1 and st.direction[i] == 1
            short_c[i] = st.direction[i - 1] == 1 and st.direction[i] == -1
    elif sid == "S60":
        ich = ichimoku(highs, lows, closes, 9, 26, 52, 26)
        for i in range(1, n):
            if _fin(
                ich.tenkan_sen[i],
                ich.kijun_sen[i],
                ich.senkou_span_a[i],
                ich.senkou_span_b[i],
            ):
                cloud_top = max(ich.senkou_span_a[i], ich.senkou_span_b[i])
                cloud_bot = min(ich.senkou_span_a[i], ich.senkou_span_b[i])
                long_c[i] = closes[i] > cloud_top and _cross_up(ich.tenkan_sen, ich.kijun_sen, i)
                short_c[i] = closes[i] < cloud_bot and _cross_down(ich.tenkan_sen, ich.kijun_sen, i)
    else:  # S61
        sar = parabolic_sar(highs, lows, 0.02, 0.20)
        for i in range(1, n):
            long_c[i] = sar.direction[i - 1] == -1 and sar.direction[i] == 1
            short_c[i] = sar.direction[i - 1] == 1 and sar.direction[i] == -1
    return _emit_market_signals(sid, n, long_c, short_c, side_mode, stop_cfg, exit_cfg)


def _signals_volume_hma(
    sid: str,
    highs: list[float],
    lows: list[float],
    closes: list[float],
    volumes: list[float],
    side_mode: SideMode,
    stop_cfg: StopModelConfig,
    exit_cfg: ExitManagementConfig,
) -> tuple[list[EntrySignal], list[ExitSignal]]:
    n = len(closes)
    long_c = [False] * n
    short_c = [False] * n
    if sid == "S62":
        o = obv(closes, volumes)
        o_ma = sma(o, 20)
        long_c = [_cross_up(o, o_ma, i) for i in range(n)]
        short_c = [_cross_down(o, o_ma, i) for i in range(n)]
    elif sid == "S63":
        mf = mfi(highs, lows, closes, volumes, 14)
        long_c = [_cross_level_up(mf, 20.0, i) for i in range(n)]
        short_c = [_cross_level_down(mf, 80.0, i) for i in range(n)]
    elif sid == "S64":
        vw = rolling_vwap(highs, lows, closes, volumes, 20)
        e20 = ema(closes, 20)
        for i in range(1, n):
            if _fin(e20[i], e20[i - 1]):
                long_c[i] = _cross_up(closes, vw, i) and e20[i] > e20[i - 1]
                short_c[i] = _cross_down(closes, vw, i) and e20[i] < e20[i - 1]
    elif sid == "S65":
        vs = volume_spike(volumes, 20, 1.5)
        dc = donchian_channel(highs, lows, 20)
        for i in range(1, n):
            if _fin(dc.upper[i - 1], dc.lower[i - 1]):
                long_c[i] = vs.is_spike[i] and closes[i] > dc.upper[i - 1]
                short_c[i] = vs.is_spike[i] and closes[i] < dc.lower[i - 1]
    else:  # S66
        h16 = hma(closes, 16)
        h48 = hma(closes, 48)
        long_c = [_cross_up(h16, h48, i) for i in range(n)]
        short_c = [_cross_down(h16, h48, i) for i in range(n)]
    return _emit_market_signals(sid, n, long_c, short_c, side_mode, stop_cfg, exit_cfg)


def _signals_mtf_family(
    sid: str,
    ltf_bars: Sequence[OHLCVBar],
    htf_bars: Sequence[OHLCVBar],
    side_mode: SideMode,
    stop_cfg: StopModelConfig,
    exit_cfg: ExitManagementConfig,
) -> tuple[list[EntrySignal], list[ExitSignal]]:
    """Causal multi-timeframe signals (S67–S71) using strictly closed HTF bars."""
    n = len(ltf_bars)
    aligned_htf = align_htf_to_ltf(ltf_bars, htf_bars)
    htf_index_by_close = {b.close_timestamp_ms: idx for idx, b in enumerate(htf_bars)}

    htf_highs = [b.high for b in htf_bars]
    htf_lows = [b.low for b in htf_bars]
    htf_closes = [b.close for b in htf_bars]

    ltf_highs = [b.high for b in ltf_bars]
    ltf_lows = [b.low for b in ltf_bars]
    ltf_closes = [b.close for b in ltf_bars]

    long_c = [False] * n
    short_c = [False] * n

    if sid == "S67":
        htf_e200 = ema(htf_closes, 200)
        ltf_e7, ltf_e20 = ema(ltf_closes, 7), ema(ltf_closes, 20)
        for i in range(1, n):
            hb = aligned_htf[i]
            if hb is None:
                continue
            hi = htf_index_by_close[hb.close_timestamp_ms]
            if _fin(htf_e200[hi]):
                long_c[i] = hb.close > htf_e200[hi] and _cross_up(ltf_e7, ltf_e20, i)
                short_c[i] = hb.close < htf_e200[hi] and _cross_down(ltf_e7, ltf_e20, i)
    elif sid == "S68":
        htf_e20, htf_e50 = ema(htf_closes, 20), ema(htf_closes, 50)
        ltf_e20 = ema(ltf_closes, 20)
        for i in range(1, n):
            hb = aligned_htf[i]
            if hb is None:
                continue
            hi = htf_index_by_close[hb.close_timestamp_ms]
            if _fin(htf_e20[hi], htf_e50[hi], ltf_e20[i]):
                long_c[i] = (
                    htf_e20[hi] > htf_e50[hi]
                    and ltf_lows[i] <= ltf_e20[i]
                    and ltf_closes[i] > ltf_e20[i]
                )
                short_c[i] = (
                    htf_e20[hi] < htf_e50[hi]
                    and ltf_highs[i] >= ltf_e20[i]
                    and ltf_closes[i] < ltf_e20[i]
                )
    elif sid == "S69":
        htf_m = macd(htf_closes, 12, 26, 9)
        ltf_e7, ltf_e20 = ema(ltf_closes, 7), ema(ltf_closes, 20)
        for i in range(1, n):
            hb = aligned_htf[i]
            if hb is None:
                continue
            hi = htf_index_by_close[hb.close_timestamp_ms]
            if _fin(htf_m.macd[hi], htf_m.signal[hi]):
                long_c[i] = htf_m.macd[hi] > htf_m.signal[hi] and _cross_up(ltf_e7, ltf_e20, i)
                short_c[i] = htf_m.macd[hi] < htf_m.signal[hi] and _cross_down(ltf_e7, ltf_e20, i)
    elif sid == "S70":
        htf_adx = adx(htf_highs, htf_lows, htf_closes, 14)
        ltf_dc = donchian_channel(ltf_highs, ltf_lows, 20)
        for i in range(1, n):
            hb = aligned_htf[i]
            if hb is None:
                continue
            hi = htf_index_by_close[hb.close_timestamp_ms]
            if _fin(
                htf_adx.adx[hi],
                htf_adx.plus_di[hi],
                htf_adx.minus_di[hi],
                ltf_dc.upper[i - 1],
                ltf_dc.lower[i - 1],
            ):
                strong = htf_adx.adx[hi] >= 20.0
                long_c[i] = (
                    strong
                    and htf_adx.plus_di[hi] > htf_adx.minus_di[hi]
                    and ltf_closes[i] > ltf_dc.upper[i - 1]
                )
                short_c[i] = (
                    strong
                    and htf_adx.minus_di[hi] > htf_adx.plus_di[hi]
                    and ltf_closes[i] < ltf_dc.lower[i - 1]
                )
    else:  # S71
        htf_st = supertrend(htf_highs, htf_lows, htf_closes, 10, 3.0)
        ltf_r = rsi(ltf_closes, 14)
        for i in range(1, n):
            hb = aligned_htf[i]
            if hb is None:
                continue
            hi = htf_index_by_close[hb.close_timestamp_ms]
            long_c[i] = htf_st.direction[hi] == 1 and _cross_level_up(ltf_r, 50.0, i)
            short_c[i] = htf_st.direction[hi] == -1 and _cross_level_down(ltf_r, 50.0, i)

    return _emit_market_signals(sid, n, long_c, short_c, side_mode, stop_cfg, exit_cfg)
