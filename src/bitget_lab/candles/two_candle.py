"""Two-candle quantitative patterns C12–C31, including strict C24 & C25 implementations."""

from __future__ import annotations

from collections.abc import Sequence

from bitget_lab.candles.types import (
    C24_IDENTITY_NOTE,
    C25_IDENTITY_NOTE,
    CandlePatternConfig,
    PatternSignal,
    build_metrics_series,
    compute_atr_series,
    has_downtrend_context,
    has_uptrend_context,
)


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


def detect_c12_bullish_engulfing(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C12: Bullish Engulfing (LONG) — body or full-range engulfing configurable."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(1, len(metrics)):
        a, b = metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and a.is_bearish and b.is_bullish):
            continue
        if c.engulfing_mode == "range":
            engulfs = b.high >= a.high and b.low <= a.low and b.close > a.open
        else:
            engulfs = b.open <= a.close and b.close >= a.open and b.body > a.body
        if engulfs:
            out.append(_long_sig("C12", idx, b.high, min(a.low, b.low), atrs[idx], c))
    return out


def detect_c13_bearish_engulfing(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C13: Bearish Engulfing (SHORT) — body or full-range engulfing configurable."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(1, len(metrics)):
        a, b = metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and a.is_bullish and b.is_bearish):
            continue
        if c.engulfing_mode == "range":
            engulfs = b.high >= a.high and b.low <= a.low and b.close < a.open
        else:
            engulfs = b.open >= a.close and b.close <= a.open and b.body > a.body
        if engulfs:
            out.append(_short_sig("C13", idx, b.low, max(a.high, b.high), atrs[idx], c))
    return out


def detect_c14_bullish_harami(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C14: Bullish Harami (LONG) — large bearish A, small body B strictly inside body A."""
    c = cfg or CandlePatternConfig()
    metrics, cs = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(1, len(metrics)):
        a, b = metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and a.is_bearish and b.is_bullish):
            continue
        if (
            a.body_ratio >= c.large_body_min_ratio
            and b.body <= c.harami_max_body_ratio * a.body
            and b.open >= a.close
            and b.close <= a.open
            and has_downtrend_context(cs, idx - 1, c.context_lookback, c.require_context)
        ):
            out.append(_long_sig("C14", idx, b.high, min(a.low, b.low), atrs[idx], c))
    return out


def detect_c15_bearish_harami(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C15: Bearish Harami (SHORT) — large bullish A, small body B strictly inside body A."""
    c = cfg or CandlePatternConfig()
    metrics, cs = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(1, len(metrics)):
        a, b = metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and a.is_bullish and b.is_bearish):
            continue
        if (
            a.body_ratio >= c.large_body_min_ratio
            and b.body <= c.harami_max_body_ratio * a.body
            and b.open <= a.close
            and b.close >= a.open
            and has_uptrend_context(cs, idx - 1, c.context_lookback, c.require_context)
        ):
            out.append(_short_sig("C15", idx, b.low, max(a.high, b.high), atrs[idx], c))
    return out


def detect_c16_piercing_line(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C16: Piercing Line (LONG) — supports gap_agnostic (crypto 24/7) and strict_gap."""
    c = cfg or CandlePatternConfig()
    metrics, cs = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(1, len(metrics)):
        a, b = metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and a.is_bearish and b.is_bullish):
            continue
        midpoint_a = 0.5 * (a.open + a.close)
        if c.gap_mode == "strict_gap":
            gap_ok = b.open < a.low
        else:
            gap_ok = b.open <= a.close + 0.1 * a.body or b.low <= a.close
        if (
            gap_ok
            and b.close > midpoint_a
            and b.close < a.open
            and has_downtrend_context(cs, idx - 1, c.context_lookback, c.require_context)
        ):
            out.append(_long_sig("C16", idx, b.high, min(a.low, b.low), atrs[idx], c))
    return out


def detect_c17_dark_cloud_cover(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C17: Dark Cloud Cover (SHORT) — supports gap_agnostic (crypto 24/7) and strict_gap."""
    c = cfg or CandlePatternConfig()
    metrics, cs = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(1, len(metrics)):
        a, b = metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and a.is_bullish and b.is_bearish):
            continue
        midpoint_a = 0.5 * (a.open + a.close)
        if c.gap_mode == "strict_gap":
            gap_ok = b.open > a.high
        else:
            gap_ok = b.open >= a.close - 0.1 * a.body or b.high >= a.close
        if (
            gap_ok
            and b.close < midpoint_a
            and b.close > a.open
            and has_uptrend_context(cs, idx - 1, c.context_lookback, c.require_context)
        ):
            out.append(_short_sig("C17", idx, b.low, max(a.high, b.high), atrs[idx], c))
    return out


def detect_c18_tweezer_bottom(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C18: Tweezer Bottom (LONG) — matching lows within ATR tolerance after downtrend."""
    c = cfg or CandlePatternConfig()
    metrics, cs = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(1, len(metrics)):
        a, b = metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and a.is_bearish and b.is_bullish):
            continue
        tol = c.tweezer_tolerance_atr * max(atrs[idx], a.candle_range)
        if abs(b.low - a.low) <= tol and has_downtrend_context(
            cs, idx - 1, c.context_lookback, c.require_context
        ):
            out.append(_long_sig("C18", idx, b.high, min(a.low, b.low), atrs[idx], c))
    return out


def detect_c19_tweezer_top(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C19: Tweezer Top (SHORT) — matching highs within ATR tolerance after uptrend."""
    c = cfg or CandlePatternConfig()
    metrics, cs = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(1, len(metrics)):
        a, b = metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and a.is_bullish and b.is_bearish):
            continue
        tol = c.tweezer_tolerance_atr * max(atrs[idx], a.candle_range)
        if abs(b.high - a.high) <= tol and has_uptrend_context(
            cs, idx - 1, c.context_lookback, c.require_context
        ):
            out.append(_short_sig("C19", idx, b.low, max(a.high, b.high), atrs[idx], c))
    return out


def detect_c20_inside_bar_long(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C20: Inside Bar breakout LONG."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(1, len(metrics)):
        a, b = metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid):
            continue
        if b.high <= a.high and b.low >= a.low and b.candle_range < a.candle_range:
            trig = a.high if c.inside_bar_trigger == "mother" else b.high
            inv = a.low if c.inside_bar_trigger == "mother" else b.low
            out.append(_long_sig("C20", idx, trig, inv, atrs[idx], c))
    return out


def detect_c21_inside_bar_short(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C21: Inside Bar breakout SHORT."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(1, len(metrics)):
        a, b = metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid):
            continue
        if b.high <= a.high and b.low >= a.low and b.candle_range < a.candle_range:
            trig = a.low if c.inside_bar_trigger == "mother" else b.low
            inv = a.high if c.inside_bar_trigger == "mother" else b.high
            out.append(_short_sig("C21", idx, trig, inv, atrs[idx], c))
    return out


def detect_c22_outside_bar_bullish(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C22: Outside Bar bullish reversal (LONG) — close in upper quartile after downtrend."""
    c = cfg or CandlePatternConfig()
    metrics, cs = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(1, len(metrics)):
        a, b = metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid):
            continue
        if (
            b.high > a.high
            and b.low < a.low
            and b.close_position >= (1.0 - c.outside_bar_close_zone)
            and has_downtrend_context(cs, idx, c.context_lookback, c.require_context)
        ):
            out.append(_long_sig("C22", idx, b.high, b.low, atrs[idx], c))
    return out


def detect_c23_outside_bar_bearish(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C23: Outside Bar bearish reversal (SHORT) — close in lower quartile after uptrend."""
    c = cfg or CandlePatternConfig()
    metrics, cs = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(1, len(metrics)):
        a, b = metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid):
            continue
        if (
            b.high > a.high
            and b.low < a.low
            and b.close_position <= c.outside_bar_close_zone
            and has_uptrend_context(cs, idx, c.context_lookback, c.require_context)
        ):
            out.append(_short_sig("C23", idx, b.low, b.high, atrs[idx], c))
    return out


def detect_c24_defense_of_low_long(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C24: Defesa da mínima do candle vendedor + rompimento (LONG).

    Strict causal rules (never classified as engulfing):
    - Candle A is bearish (`close_A < open_A`).
    - Candle B is bullish (`close_B > open_B`).
    - Low defense: `low_B >= low_A` (or `low_B > low_A` if `cfg.c24_strict_defense=True`).
    - Order is armed ONLY after candle B closes (`armed_after_bar = idx`).
    - Default trigger (`max_high_ab`): buy-stop above `max(high_A, high_B) + buffer`.
    - `high_a_only` variant: ONLY valid if `high_B < high_A` (candle B has NOT already
      touched/exceeded `high_A`; otherwise no retroactive signal is emitted).
    - Invalidation level: `min(low_A, low_B)` (cancels pending order if breached before fill).
    """
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(1, len(metrics)):
        a, b = metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and a.is_bearish and b.is_bullish):
            continue
        defense_ok = (b.low > a.low) if c.c24_strict_defense else (b.low >= a.low)
        if not defense_ok:
            continue

        if c.c24_trigger_mode == "high_a_only":
            # Strictly forbid retroactive fill if B already touched or exceeded high_A
            if b.high >= a.high:
                continue
            trigger_base = a.high
        else:
            trigger_base = max(a.high, b.high)

        pattern_low = min(a.low, b.low)
        out.append(
            _long_sig(
                "C24",
                idx,
                trigger_base,
                pattern_low,
                atrs[idx],
                c,
                note=C24_IDENTITY_NOTE,
            )
        )
    return out


def detect_c25_defense_of_high_short(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C25: Defesa da máxima do candle comprador + rompimento (SHORT mirror of C24).

    Strict causal rules:
    - Candle A is bullish (`close_A > open_A`).
    - Candle B is bearish (`close_B < open_B`).
    - High defense: `high_B <= high_A` (or `high_B < high_A` if `cfg.c24_strict_defense=True`).
    - Order is armed ONLY after candle B closes (`armed_after_bar = idx`).
    - Default trigger (`min_low_ab`): sell-stop below `min(low_A, low_B) - buffer`.
    - `low_a_only` variant: ONLY valid if `low_B > low_A` (candle B has NOT already
      touched/breached `low_A`; otherwise no retroactive signal is emitted).
    - Invalidation level: `max(high_A, high_B)`.
    """
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(1, len(metrics)):
        a, b = metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and a.is_bullish and b.is_bearish):
            continue
        defense_ok = (b.high < a.high) if c.c24_strict_defense else (b.high <= a.high)
        if not defense_ok:
            continue

        if c.c25_trigger_mode == "low_a_only":
            if b.low <= a.low:
                continue
            trigger_base = a.low
        else:
            trigger_base = min(a.low, b.low)

        pattern_high = max(a.high, b.high)
        out.append(
            _short_sig(
                "C25",
                idx,
                trigger_base,
                pattern_high,
                atrs[idx],
                c,
                note=C25_IDENTITY_NOTE,
            )
        )
    return out


def detect_c26_bullish_two_bar_reversal(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C26: Bullish Two-Bar Reversal (LONG) — B recovers >= X% of A's body."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(1, len(metrics)):
        a, b = metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and a.is_bearish and b.is_bullish and a.body > 0.0):
            continue
        recovery = (b.close - a.close) / a.body
        if recovery >= c.two_bar_recovery_ratio:
            out.append(_long_sig("C26", idx, b.high, min(a.low, b.low), atrs[idx], c))
    return out


def detect_c27_bearish_two_bar_reversal(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C27: Bearish Two-Bar Reversal (SHORT) — B gives back >= X% of A's body."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(1, len(metrics)):
        a, b = metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and a.is_bullish and b.is_bearish and a.body > 0.0):
            continue
        giveback = (a.close - b.close) / a.body
        if giveback >= c.two_bar_recovery_ratio:
            out.append(_short_sig("C27", idx, b.low, max(a.high, b.high), atrs[idx], c))
    return out


def detect_c28_bullish_railroad_tracks(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C28: Bullish Railroad Tracks (LONG) — large bearish A + similar-sized bullish B."""
    c = cfg or CandlePatternConfig()
    metrics, cs = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(1, len(metrics)):
        a, b = metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and a.is_bearish and b.is_bullish):
            continue
        max_body = max(a.body, b.body)
        if max_body <= 0.0:
            continue
        diff_ratio = abs(b.body - a.body) / max_body
        if (
            a.body_ratio >= c.large_body_min_ratio
            and b.body_ratio >= c.large_body_min_ratio
            and diff_ratio <= c.railroad_body_diff_max
            and has_downtrend_context(cs, idx - 1, c.context_lookback, c.require_context)
        ):
            out.append(_long_sig("C28", idx, b.high, min(a.low, b.low), atrs[idx], c))
    return out


def detect_c29_bearish_railroad_tracks(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C29: Bearish Railroad Tracks (SHORT) — large bullish A + similar-sized bearish B."""
    c = cfg or CandlePatternConfig()
    metrics, cs = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(1, len(metrics)):
        a, b = metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and a.is_bullish and b.is_bearish):
            continue
        max_body = max(a.body, b.body)
        if max_body <= 0.0:
            continue
        diff_ratio = abs(b.body - a.body) / max_body
        if (
            a.body_ratio >= c.large_body_min_ratio
            and b.body_ratio >= c.large_body_min_ratio
            and diff_ratio <= c.railroad_body_diff_max
            and has_uptrend_context(cs, idx - 1, c.context_lookback, c.require_context)
        ):
            out.append(_short_sig("C29", idx, b.low, max(a.high, b.high), atrs[idx], c))
    return out


def detect_c30_bullish_kicker(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C30: Bullish Kicker adaptado (LONG) — supports gap_agnostic and strict_gap."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(1, len(metrics)):
        a, b = metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and a.is_bearish and b.is_bullish):
            continue
        gap_ok = (b.open >= a.open) if c.gap_mode == "strict_gap" else True
        if (
            gap_ok
            and a.body_ratio >= c.kicker_body_min_ratio
            and b.body_ratio >= c.kicker_body_min_ratio
            and b.close > a.open
        ):
            out.append(_long_sig("C30", idx, b.high, min(a.low, b.low), atrs[idx], c))
    return out


def detect_c31_bearish_kicker(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C31: Bearish Kicker adaptado (SHORT) — supports gap_agnostic and strict_gap."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    out: list[PatternSignal] = []
    for idx in range(1, len(metrics)):
        a, b = metrics[idx - 1], metrics[idx]
        if not (a.is_valid and b.is_valid and a.is_bullish and b.is_bearish):
            continue
        gap_ok = (b.open <= a.open) if c.gap_mode == "strict_gap" else True
        if (
            gap_ok
            and a.body_ratio >= c.kicker_body_min_ratio
            and b.body_ratio >= c.kicker_body_min_ratio
            and b.close < a.open
        ):
            out.append(_short_sig("C31", idx, b.low, max(a.high, b.high), atrs[idx], c))
    return out
