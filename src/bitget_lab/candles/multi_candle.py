"""Multi-candle & price-action structure patterns C32–C51 (strictly causal)."""

from __future__ import annotations

from collections.abc import Sequence

from bitget_lab.candles.types import (
    SFP_PROXY_NOTE,
    WYCKOFF_PROXY_NOTE,
    CandlePatternConfig,
    PatternSignal,
    build_metrics_series,
    causal_confirmed_pivot_highs,
    causal_confirmed_pivot_lows,
    compute_atr_series,
    has_downtrend_context,
    has_uptrend_context,
)
from bitget_lab.indicators._validation import is_finite


def _long_sig(
    pid: str,
    idx: int,
    trigger_base: float,
    invalidation_base: float,
    atr_val: float,
    cfg: CandlePatternConfig,
    note: str = "",
) -> PatternSignal:
    return PatternSignal(
        pattern_id=pid,
        bar_index=idx,
        side="LONG",
        trigger_price=trigger_base + cfg.trigger_buffer_atr * atr_val,
        invalidation_price=invalidation_base,
        stop_loss_price=invalidation_base - cfg.stop_buffer_atr * atr_val,
        expiry_bars=cfg.order_expiry_bars,
        armed_after_bar=idx,
        proxy_note=note,
    )


def _short_sig(
    pid: str,
    idx: int,
    trigger_base: float,
    invalidation_base: float,
    atr_val: float,
    cfg: CandlePatternConfig,
    note: str = "",
) -> PatternSignal:
    return PatternSignal(
        pattern_id=pid,
        bar_index=idx,
        side="SHORT",
        trigger_price=trigger_base - cfg.trigger_buffer_atr * atr_val,
        invalidation_price=invalidation_base,
        stop_loss_price=invalidation_base + cfg.stop_buffer_atr * atr_val,
        expiry_bars=cfg.order_expiry_bars,
        armed_after_bar=idx,
        proxy_note=note,
    )


def detect_c32_morning_star(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C32: Morning Star (LONG) — gap not mandatory for 24/7 crypto."""
    c = cfg or CandlePatternConfig()
    metrics, cs = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(2, len(metrics)):
        a, b, d = metrics[idx - 2], metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and d.is_valid):
            continue
        mid_a = 0.5 * (a.open + a.close)
        if (
            a.is_bearish
            and a.body_ratio >= c.large_body_min_ratio
            and b.body_ratio <= c.small_body_max_ratio
            and d.is_bullish
            and d.close > mid_a
            and has_downtrend_context(cs, idx - 2, c.context_lookback, c.require_context)
        ):
            trio_low = min(a.low, b.low, d.low)
            out.append(_long_sig("C32", idx, d.high, trio_low, atrs[idx], c))
    return out


def detect_c33_evening_star(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C33: Evening Star (SHORT) — gap not mandatory for 24/7 crypto."""
    c = cfg or CandlePatternConfig()
    metrics, cs = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(2, len(metrics)):
        a, b, d = metrics[idx - 2], metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and d.is_valid):
            continue
        mid_a = 0.5 * (a.open + a.close)
        if (
            a.is_bullish
            and a.body_ratio >= c.large_body_min_ratio
            and b.body_ratio <= c.small_body_max_ratio
            and d.is_bearish
            and d.close < mid_a
            and has_uptrend_context(cs, idx - 2, c.context_lookback, c.require_context)
        ):
            trio_high = max(a.high, b.high, d.high)
            out.append(_short_sig("C33", idx, d.low, trio_high, atrs[idx], c))
    return out


def detect_c34_three_white_soldiers(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C34: Three White Soldiers (LONG)."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(2, len(metrics)):
        a, b, d = metrics[idx - 2], metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and d.is_valid):
            continue
        if (
            a.is_bullish
            and b.is_bullish
            and d.is_bullish
            and a.body_ratio >= c.large_body_min_ratio
            and b.body_ratio >= c.large_body_min_ratio
            and d.body_ratio >= c.large_body_min_ratio
            and a.upper_shadow_ratio <= c.short_shadow_max_ratio
            and b.upper_shadow_ratio <= c.short_shadow_max_ratio
            and d.upper_shadow_ratio <= c.short_shadow_max_ratio
            and b.close > a.close
            and d.close > b.close
        ):
            out.append(_long_sig("C34", idx, d.high, min(a.low, b.low, d.low), atrs[idx], c))
    return out


def detect_c35_three_black_crows(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C35: Three Black Crows (SHORT)."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(2, len(metrics)):
        a, b, d = metrics[idx - 2], metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and d.is_valid):
            continue
        if (
            a.is_bearish
            and b.is_bearish
            and d.is_bearish
            and a.body_ratio >= c.large_body_min_ratio
            and b.body_ratio >= c.large_body_min_ratio
            and d.body_ratio >= c.large_body_min_ratio
            and a.lower_shadow_ratio <= c.short_shadow_max_ratio
            and b.lower_shadow_ratio <= c.short_shadow_max_ratio
            and d.lower_shadow_ratio <= c.short_shadow_max_ratio
            and b.close < a.close
            and d.close < b.close
        ):
            out.append(_short_sig("C35", idx, d.low, max(a.high, b.high, d.high), atrs[idx], c))
    return out


def detect_c36_three_inside_up(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C36: Three Inside Up (LONG) — bullish harami confirmed by bar C closing above A."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(2, len(metrics)):
        a, b, d = metrics[idx - 2], metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and d.is_valid):
            continue
        harami_ok = (
            a.is_bearish
            and b.is_bullish
            and b.open >= a.close
            and b.close <= a.open
            and b.body <= c.harami_max_body_ratio * a.body
        )
        if harami_ok and d.is_bullish and d.close > a.open:
            out.append(_long_sig("C36", idx, d.high, min(a.low, b.low, d.low), atrs[idx], c))
    return out


def detect_c37_three_inside_down(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C37: Three Inside Down (SHORT) — bearish harami confirmed by bar C closing below A."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(2, len(metrics)):
        a, b, d = metrics[idx - 2], metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and d.is_valid):
            continue
        harami_ok = (
            a.is_bullish
            and b.is_bearish
            and b.open <= a.close
            and b.close >= a.open
            and b.body <= c.harami_max_body_ratio * a.body
        )
        if harami_ok and d.is_bearish and d.close < a.open:
            out.append(_short_sig("C37", idx, d.low, max(a.high, b.high, d.high), atrs[idx], c))
    return out


def detect_c38_three_outside_up(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C38: Three Outside Up (LONG) — bullish engulfing + continuation bar C."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(2, len(metrics)):
        a, b, d = metrics[idx - 2], metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and d.is_valid):
            continue
        engulf_ok = (
            a.is_bearish
            and b.is_bullish
            and b.open <= a.close
            and b.close >= a.open
            and b.body > a.body
        )
        if engulf_ok and d.is_bullish and d.close > b.close:
            out.append(_long_sig("C38", idx, d.high, min(a.low, b.low, d.low), atrs[idx], c))
    return out


def detect_c39_three_outside_down(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C39: Three Outside Down (SHORT) — bearish engulfing + continuation bar C."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(2, len(metrics)):
        a, b, d = metrics[idx - 2], metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and d.is_valid):
            continue
        engulf_ok = (
            a.is_bullish
            and b.is_bearish
            and b.open >= a.close
            and b.close <= a.open
            and b.body > a.body
        )
        if engulf_ok and d.is_bearish and d.close < b.close:
            out.append(_short_sig("C39", idx, d.low, max(a.high, b.high, d.high), atrs[idx], c))
    return out


def detect_c40_rising_three_methods(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C40: Rising Three Methods (LONG) — wide bullish bar, 2–4 pullback bars, breakout."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(3, len(metrics)):
        brk = metrics[idx]
        if not (brk.is_valid and brk.is_bullish):
            continue
        matched = False
        for pull_len in (3, 2, 4):
            first_idx = idx - pull_len - 1
            if first_idx < 0:
                continue
            first = metrics[first_idx]
            middle = metrics[first_idx + 1 : idx]
            if not (
                first.is_valid
                and first.is_bullish
                and first.body_ratio >= c.large_body_min_ratio
                and all(m.is_valid for m in middle)
            ):
                continue
            contained = all(
                m.high <= first.high and m.low >= first.low and m.body < first.body
                for m in middle
            )
            if contained and brk.close > first.high:
                pattern_low = min(first.low, *(m.low for m in middle))
                out.append(_long_sig("C40", idx, brk.high, pattern_low, atrs[idx], c))
                matched = True
                break
        if matched:
            continue
    return out


def detect_c41_falling_three_methods(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C41: Falling Three Methods (SHORT) — wide bearish bar, 2–4 bounce bars, breakdown."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(3, len(metrics)):
        brk = metrics[idx]
        if not (brk.is_valid and brk.is_bearish):
            continue
        for pull_len in (3, 2, 4):
            first_idx = idx - pull_len - 1
            if first_idx < 0:
                continue
            first = metrics[first_idx]
            middle = metrics[first_idx + 1 : idx]
            if not (
                first.is_valid
                and first.is_bearish
                and first.body_ratio >= c.large_body_min_ratio
                and all(m.is_valid for m in middle)
            ):
                continue
            contained = all(
                m.high <= first.high and m.low >= first.low and m.body < first.body
                for m in middle
            )
            if contained and brk.close < first.low:
                pattern_high = max(first.high, *(m.high for m in middle))
                out.append(_short_sig("C41", idx, brk.low, pattern_high, atrs[idx], c))
                break
    return out


def _detect_narrow_range(
    pid: str,
    window_len: int,
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(window_len - 1, len(metrics)):
        win = metrics[idx - window_len + 1 : idx + 1]
        if not all(m.is_valid for m in win):
            continue
        curr = win[-1]
        prev_min = min(m.candle_range for m in win[:-1])
        if curr.candle_range < prev_min:
            out.append(_long_sig(pid, idx, curr.high, curr.low, atrs[idx], c))
            out.append(_short_sig(pid, idx, curr.low, curr.high, atrs[idx], c))
    return out


def detect_c42_nr4_breakout(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C42: NR4 breakout (LONG & SHORT) — narrowest range of the last 4 closed bars."""
    return _detect_narrow_range("C42", 4, opens, highs, lows, closes, cfg)


def detect_c43_nr7_breakout(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C43: NR7 breakout (LONG & SHORT) — narrowest range of the last 7 closed bars."""
    return _detect_narrow_range("C43", 7, opens, highs, lows, closes, cfg)


def detect_c44_fakey_bullish(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C44: Fakey bullish (LONG) — inside bar followed by false breakdown and reclaim."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(2, len(metrics)):
        mother, inside, reclaim = metrics[idx - 2], metrics[idx - 1], metrics[idx]
        if not (mother.is_valid and inside.is_valid and reclaim.is_valid):
            continue
        is_inside = inside.high <= mother.high and inside.low >= mother.low
        swept_below = reclaim.low < inside.low
        reclaimed = reclaim.close > inside.low
        if is_inside and swept_below and reclaimed:
            out.append(
                _long_sig(
                    "C44",
                    idx,
                    max(reclaim.high, inside.high),
                    reclaim.low,
                    atrs[idx],
                    c,
                )
            )
    return out


def detect_c45_fakey_bearish(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C45: Fakey bearish (SHORT) — inside bar followed by false breakout and reclaim."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(2, len(metrics)):
        mother, inside, reclaim = metrics[idx - 2], metrics[idx - 1], metrics[idx]
        if not (mother.is_valid and inside.is_valid and reclaim.is_valid):
            continue
        is_inside = inside.high <= mother.high and inside.low >= mother.low
        swept_above = reclaim.high > inside.high
        reclaimed = reclaim.close < inside.high
        if is_inside and swept_above and reclaimed:
            out.append(
                _short_sig(
                    "C45",
                    idx,
                    min(reclaim.low, inside.low),
                    reclaim.high,
                    atrs[idx],
                    c,
                )
            )
    return out


def detect_c46_bullish_sfp(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C46: Bullish Swing Failure Pattern (LONG, causal OHLC proxy).

    Uses strictly causal confirmed pivot lows (confirmed prior to bar `t`, zero look-ahead).
    """
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    piv_lows = causal_confirmed_pivot_lows(lows, left=c.pivot_left, right=c.pivot_right)
    out: list[PatternSignal] = []
    for idx, m in enumerate(metrics):
        piv = piv_lows[idx]
        if m.is_valid and is_finite(piv) and m.low < piv and m.close > piv:
            out.append(_long_sig("C46", idx, m.high, m.low, atrs[idx], c, note=SFP_PROXY_NOTE))
    return out


def detect_c47_bearish_sfp(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C47: Bearish Swing Failure Pattern (SHORT, causal OHLC proxy).

    Uses strictly causal confirmed pivot highs (confirmed prior to bar `t`, zero look-ahead).
    """
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    piv_highs = causal_confirmed_pivot_highs(highs, left=c.pivot_left, right=c.pivot_right)
    out: list[PatternSignal] = []
    for idx, m in enumerate(metrics):
        piv = piv_highs[idx]
        if m.is_valid and is_finite(piv) and m.high > piv and m.close < piv:
            out.append(_short_sig("C47", idx, m.low, m.high, atrs[idx], c, note=SFP_PROXY_NOTE))
    return out


def detect_c48_wyckoff_spring(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C48: Wyckoff Spring (LONG, causal OHLC proxy — not institutional orderflow proof)."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    lookback = c.wyckoff_range_lookback
    out: list[PatternSignal] = []
    for idx in range(lookback, len(metrics)):
        curr = metrics[idx]
        prior = metrics[idx - lookback : idx]
        if not (curr.is_valid and all(m.is_valid for m in prior)):
            continue
        support = min(m.low for m in prior)
        if curr.low < support and curr.close > support:
            out.append(
                _long_sig("C48", idx, curr.high, curr.low, atrs[idx], c, note=WYCKOFF_PROXY_NOTE)
            )
    return out


def detect_c49_wyckoff_upthrust(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C49: Wyckoff Upthrust (SHORT, causal OHLC proxy — not institutional orderflow proof)."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    lookback = c.wyckoff_range_lookback
    out: list[PatternSignal] = []
    for idx in range(lookback, len(metrics)):
        curr = metrics[idx]
        prior = metrics[idx - lookback : idx]
        if not (curr.is_valid and all(m.is_valid for m in prior)):
            continue
        resistance = max(m.high for m in prior)
        if curr.high > resistance and curr.close < resistance:
            out.append(
                _short_sig("C49", idx, curr.low, curr.high, atrs[idx], c, note=WYCKOFF_PROXY_NOTE)
            )
    return out


def detect_c50_bull_flag_breakout(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C50: Bull Flag breakout (LONG) — strong bullish impulse + tight pullback + breakout."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(c.flag_impulse_bars + c.flag_min_bars, len(metrics)):
        brk = metrics[idx]
        if not (brk.is_valid and brk.is_bullish):
            continue
        for flag_len in range(c.flag_min_bars, c.flag_max_bars + 1):
            imp_end = idx - flag_len - 1
            imp_start = imp_end - c.flag_impulse_bars + 1
            if imp_start < 0:
                continue
            impulse_bars = metrics[imp_start : imp_end + 1]
            flag_bars = metrics[imp_end + 1 : idx]
            if not (all(m.is_valid for m in impulse_bars) and all(m.is_valid for m in flag_bars)):
                continue
            imp_low = min(m.low for m in impulse_bars)
            imp_high = max(m.high for m in impulse_bars)
            imp_gain = impulse_bars[-1].close - impulse_bars[0].open
            if imp_gain < c.flag_impulse_atr_mult * max(atrs[imp_end], 1e-9):
                continue
            flag_high = max(m.high for m in flag_bars)
            flag_low = min(m.low for m in flag_bars)
            retrace = (imp_high - flag_low) / max(imp_high - imp_low, 1e-9)
            avg_imp_range = sum(m.candle_range for m in impulse_bars) / len(impulse_bars)
            avg_flag_range = sum(m.candle_range for m in flag_bars) / len(flag_bars)
            if (
                retrace <= c.flag_max_retrace
                and avg_flag_range <= avg_imp_range
                and brk.close > flag_high
            ):
                out.append(_long_sig("C50", idx, brk.high, flag_low, atrs[idx], c))
                break
    return out


def detect_c51_bear_flag_breakdown(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C51: Bear Flag breakdown (SHORT) — strong bearish impulse + tight bounce + breakdown."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(c.flag_impulse_bars + c.flag_min_bars, len(metrics)):
        brk = metrics[idx]
        if not (brk.is_valid and brk.is_bearish):
            continue
        for flag_len in range(c.flag_min_bars, c.flag_max_bars + 1):
            imp_end = idx - flag_len - 1
            imp_start = imp_end - c.flag_impulse_bars + 1
            if imp_start < 0:
                continue
            impulse_bars = metrics[imp_start : imp_end + 1]
            flag_bars = metrics[imp_end + 1 : idx]
            if not (all(m.is_valid for m in impulse_bars) and all(m.is_valid for m in flag_bars)):
                continue
            imp_low = min(m.low for m in impulse_bars)
            imp_high = max(m.high for m in impulse_bars)
            imp_drop = impulse_bars[0].open - impulse_bars[-1].close
            if imp_drop < c.flag_impulse_atr_mult * max(atrs[imp_end], 1e-9):
                continue
            flag_high = max(m.high for m in flag_bars)
            flag_low = min(m.low for m in flag_bars)
            retrace = (flag_high - imp_low) / max(imp_high - imp_low, 1e-9)
            avg_imp_range = sum(m.candle_range for m in impulse_bars) / len(impulse_bars)
            avg_flag_range = sum(m.candle_range for m in flag_bars) / len(flag_bars)
            if (
                retrace <= c.flag_max_retrace
                and avg_flag_range <= avg_imp_range
                and brk.close < flag_low
            ):
                out.append(_short_sig("C51", idx, brk.low, flag_high, atrs[idx], c))
                break
    return out
