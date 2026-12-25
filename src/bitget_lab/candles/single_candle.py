"""Single-candle quantitative patterns C01–C11 (strictly causal)."""

from __future__ import annotations

from collections.abc import Sequence

from bitget_lab.candles.types import (
    CandleMetrics,
    CandlePatternConfig,
    PatternSignal,
    build_metrics_series,
    compute_atr_series,
    has_downtrend_context,
    has_uptrend_context,
)


def _long_signal(
    pattern_id: str,
    idx: int,
    high: float,
    low: float,
    atr_val: float,
    cfg: CandlePatternConfig,
    proxy_note: str = "",
) -> PatternSignal:
    trig_buf = cfg.trigger_buffer_atr * atr_val
    stop_buf = cfg.stop_buffer_atr * atr_val
    return PatternSignal(
        pattern_id=pattern_id,
        bar_index=idx,
        side="LONG",
        trigger_price=high + trig_buf,
        invalidation_price=low,
        stop_loss_price=low - stop_buf,
        expiry_bars=cfg.order_expiry_bars,
        armed_after_bar=idx,
        proxy_note=proxy_note,
    )


def _short_signal(
    pattern_id: str,
    idx: int,
    high: float,
    low: float,
    atr_val: float,
    cfg: CandlePatternConfig,
    proxy_note: str = "",
) -> PatternSignal:
    trig_buf = cfg.trigger_buffer_atr * atr_val
    stop_buf = cfg.stop_buffer_atr * atr_val
    return PatternSignal(
        pattern_id=pattern_id,
        bar_index=idx,
        side="SHORT",
        trigger_price=low - trig_buf,
        invalidation_price=high,
        stop_loss_price=high + stop_buf,
        expiry_bars=cfg.order_expiry_bars,
        armed_after_bar=idx,
        proxy_note=proxy_note,
    )


def _is_hammer_shape(m: CandleMetrics, cfg: CandlePatternConfig) -> bool:
    if not m.is_valid or m.body <= 0.0:
        return False
    return (
        m.body_ratio <= cfg.small_body_max_ratio
        and m.lower_shadow >= cfg.wick_to_body_min * m.body
        and m.upper_shadow_ratio <= cfg.short_shadow_max_ratio
    )


def _is_shooting_star_shape(m: CandleMetrics, cfg: CandlePatternConfig) -> bool:
    if not m.is_valid or m.body <= 0.0:
        return False
    return (
        m.body_ratio <= cfg.small_body_max_ratio
        and m.upper_shadow >= cfg.wick_to_body_min * m.body
        and m.lower_shadow_ratio <= cfg.short_shadow_max_ratio
    )


def detect_c01_hammer(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C01: Hammer (LONG) — downtrend context + small top body + long lower shadow."""
    c = cfg or CandlePatternConfig()
    metrics, cs = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    signals: list[PatternSignal] = []
    for idx, m in enumerate(metrics):
        if _is_hammer_shape(m, c) and has_downtrend_context(
            cs, idx, c.context_lookback, c.require_context
        ):
            signals.append(_long_signal("C01", idx, m.high, m.low, atrs[idx], c))
    return signals


def detect_c02_shooting_star(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C02: Shooting Star (SHORT) — uptrend context + small bottom body + long upper shadow."""
    c = cfg or CandlePatternConfig()
    metrics, cs = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    signals: list[PatternSignal] = []
    for idx, m in enumerate(metrics):
        if _is_shooting_star_shape(m, c) and has_uptrend_context(
            cs, idx, c.context_lookback, c.require_context
        ):
            signals.append(_short_signal("C02", idx, m.high, m.low, atrs[idx], c))
    return signals


def detect_c03_inverted_hammer(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C03: Inverted Hammer (LONG) — downtrend context + long upper shadow + small bottom body."""
    c = cfg or CandlePatternConfig()
    metrics, cs = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    signals: list[PatternSignal] = []
    for idx, m in enumerate(metrics):
        if _is_shooting_star_shape(m, c) and has_downtrend_context(
            cs, idx, c.context_lookback, c.require_context
        ):
            signals.append(_long_signal("C03", idx, m.high, m.low, atrs[idx], c))
    return signals


def detect_c04_hanging_man(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C04: Hanging Man (SHORT) — hammer shape in uptrend confirmed by next bar closing below."""
    c = cfg or CandlePatternConfig()
    metrics, cs = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    signals: list[PatternSignal] = []
    for idx in range(1, len(metrics)):
        prev = metrics[idx - 1]
        curr = metrics[idx]
        if not (prev.is_valid and curr.is_valid):
            continue
        if (
            _is_hammer_shape(prev, c)
            and has_uptrend_context(cs, idx - 1, c.context_lookback, c.require_context)
            and curr.close < min(prev.open, prev.close)
        ):
            signals.append(
                _short_signal("C04", idx, max(prev.high, curr.high), curr.low, atrs[idx], c)
            )
    return signals


def detect_c05_dragonfly_doji(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C05: Dragonfly Doji (LONG) — downtrend + body <= 10% range + dominant lower shadow."""
    c = cfg or CandlePatternConfig()
    metrics, cs = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    signals: list[PatternSignal] = []
    for idx, m in enumerate(metrics):
        if (
            m.is_valid
            and m.body_ratio <= c.doji_body_max_ratio
            and m.lower_shadow_ratio >= 0.65
            and m.upper_shadow_ratio <= c.short_shadow_max_ratio
            and has_downtrend_context(cs, idx, c.context_lookback, c.require_context)
        ):
            signals.append(_long_signal("C05", idx, m.high, m.low, atrs[idx], c))
    return signals


def detect_c06_gravestone_doji(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C06: Gravestone Doji (SHORT) — uptrend + body <= 10% range + dominant upper shadow."""
    c = cfg or CandlePatternConfig()
    metrics, cs = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    signals: list[PatternSignal] = []
    for idx, m in enumerate(metrics):
        if (
            m.is_valid
            and m.body_ratio <= c.doji_body_max_ratio
            and m.upper_shadow_ratio >= 0.65
            and m.lower_shadow_ratio <= c.short_shadow_max_ratio
            and has_uptrend_context(cs, idx, c.context_lookback, c.require_context)
        ):
            signals.append(_short_signal("C06", idx, m.high, m.low, atrs[idx], c))
    return signals


def detect_c07_long_legged_doji(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C07: Long-legged Doji (LONG in downtrend, SHORT in uptrend)."""
    c = cfg or CandlePatternConfig()
    metrics, cs = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    signals: list[PatternSignal] = []
    for idx, m in enumerate(metrics):
        if (
            m.is_valid
            and m.body_ratio <= c.doji_body_max_ratio
            and m.upper_shadow_ratio >= c.long_legged_shadow_min_ratio
            and m.lower_shadow_ratio >= c.long_legged_shadow_min_ratio
        ):
            if has_downtrend_context(cs, idx, c.context_lookback, c.require_context):
                signals.append(_long_signal("C07", idx, m.high, m.low, atrs[idx], c))
            if has_uptrend_context(cs, idx, c.context_lookback, c.require_context):
                signals.append(_short_signal("C07", idx, m.high, m.low, atrs[idx], c))
    return signals


def detect_c08_bullish_marubozu(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C08: Bullish Marubozu (LONG) — bullish candle with body/range >= threshold."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    return [
        _long_signal("C08", idx, m.high, m.low, atrs[idx], c)
        for idx, m in enumerate(metrics)
        if m.is_valid and m.is_bullish and m.body_ratio >= c.marubozu_body_min_ratio
    ]


def detect_c09_bearish_marubozu(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C09: Bearish Marubozu (SHORT) — bearish candle with body/range >= threshold."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    return [
        _short_signal("C09", idx, m.high, m.low, atrs[idx], c)
        for idx, m in enumerate(metrics)
        if m.is_valid and m.is_bearish and m.body_ratio >= c.marubozu_body_min_ratio
    ]


def detect_c10_bullish_pin_bar(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C10: Bullish Pin Bar (LONG) — lower shadow >= 2x body and close in upper third."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    return [
        _long_signal("C10", idx, m.high, m.low, atrs[idx], c)
        for idx, m in enumerate(metrics)
        if m.is_valid
        and m.body > 0.0
        and m.lower_shadow >= c.wick_to_body_min * m.body
        and m.close_position >= (1.0 - c.pin_bar_close_zone)
    ]


def detect_c11_bearish_pin_bar(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """C11: Bearish Pin Bar (SHORT) — upper shadow >= 2x body and close in lower third."""
    c = cfg or CandlePatternConfig()
    metrics, _ = build_metrics_series(opens, highs, lows, closes)
    atrs = compute_atr_series(highs, lows, closes, c.atr_period)
    return [
        _short_signal("C11", idx, m.high, m.low, atrs[idx], c)
        for idx, m in enumerate(metrics)
        if m.is_valid
        and m.body > 0.0
        and m.upper_shadow >= c.wick_to_body_min * m.body
        and m.close_position <= c.pin_bar_close_zone
    ]
