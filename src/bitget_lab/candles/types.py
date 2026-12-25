"""Core OHLC types, quantitative candle metrics, causal pivots, and pending-trigger helpers."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from bitget_lab.indicators._validation import is_finite, to_floats, validate_same_length
from bitget_lab.indicators.volatility import atr

SignalSide = Literal["LONG", "SHORT"]
GapMode = Literal["gap_agnostic", "strict_gap"]
EngulfingMode = Literal["body", "range"]
InsideBarTriggerMode = Literal["inner", "mother"]
C24TriggerMode = Literal["max_high_ab", "high_a_only"]
C25TriggerMode = Literal["min_low_ab", "low_a_only"]
PendingOrderStatus = Literal["FILLED", "CANCELLED_INVALIDATED", "EXPIRED", "OPEN"]

SFP_PROXY_NOTE = (
    "OHLC causal proxy using confirmed pivots only; does not represent live orderbook reading."
)
WYCKOFF_PROXY_NOTE = (
    "OHLC causal proxy of range sweep/reclaim; does not prove institutional absorption."
)
C24_IDENTITY_NOTE = (
    "C24: Defesa da mínima do candle vendedor + rompimento (não classificar como engolfo)."
)
C25_IDENTITY_NOTE = (
    "C25: Defesa da máxima do candle comprador + rompimento (espelho SHORT da C24)."
)


@dataclass(frozen=True)
class CandleMetrics:
    """Quantitative OHLC measurements for a single validated candle."""

    open: float
    high: float
    low: float
    close: float
    candle_range: float
    body: float
    upper_shadow: float
    lower_shadow: float
    body_ratio: float
    upper_shadow_ratio: float
    lower_shadow_ratio: float
    close_position: float
    is_bullish: bool
    is_bearish: bool
    is_valid: bool


@dataclass(frozen=True)
class CandlePatternConfig:
    """Measurable, configurable parameters for candlestick & price-action detection (C01–C51)."""

    # Shape & proportion thresholds
    doji_body_max_ratio: float = 0.10
    small_body_max_ratio: float = 0.35
    large_body_min_ratio: float = 0.55
    marubozu_body_min_ratio: float = 0.80
    wick_to_body_min: float = 2.0
    short_shadow_max_ratio: float = 0.25
    long_legged_shadow_min_ratio: float = 0.30
    pin_bar_close_zone: float = 1.0 / 3.0
    outside_bar_close_zone: float = 0.25

    # Context & confirmation
    require_context: bool = True
    context_lookback: int = 5
    atr_period: int = 14

    # Trigger buffer, stop buffer & expiration
    trigger_buffer_atr: float = 0.05
    stop_buffer_atr: float = 0.10
    order_expiry_bars: int = 3

    # Crypto 24/7 gap handling (Piercing Line, Dark Cloud Cover, Kicker)
    gap_mode: GapMode = "gap_agnostic"
    engulfing_mode: EngulfingMode = "body"
    harami_max_body_ratio: float = 0.50
    tweezer_tolerance_atr: float = 0.15
    inside_bar_trigger: InsideBarTriggerMode = "inner"

    # C24 / C25 specific parameters
    c24_strict_defense: bool = False
    c24_trigger_mode: C24TriggerMode = "max_high_ab"
    c25_trigger_mode: C25TriggerMode = "min_low_ab"

    # Two-bar reversal, railroad tracks & kicker
    two_bar_recovery_ratio: float = 0.75
    railroad_body_diff_max: float = 0.25
    kicker_body_min_ratio: float = 0.65

    # Multi-candle, causal pivots (SFP), Wyckoff & flags
    pivot_left: int = 3
    pivot_right: int = 3
    wyckoff_range_lookback: int = 12
    flag_impulse_bars: int = 4
    flag_impulse_atr_mult: float = 2.0
    flag_min_bars: int = 3
    flag_max_bars: int = 5
    flag_max_retrace: float = 0.50


@dataclass(frozen=True)
class PatternSignal:
    """Causal candlestick pattern signal emitted strictly after bar `bar_index` closes."""

    pattern_id: str
    bar_index: int
    side: SignalSide
    trigger_price: float
    invalidation_price: float
    stop_loss_price: float
    expiry_bars: int
    armed_after_bar: int
    proxy_note: str = ""


@dataclass(frozen=True)
class PendingOrderOutcome:
    """Result of simulating a pending stop entry order from `armed_after_bar + 1` onward."""

    status: PendingOrderStatus
    fill_bar: int | None = None
    fill_price: float | None = None
    cancel_bar: int | None = None


def is_valid_ohlc(o: float, h: float, lo: float, c: float) -> bool:
    """Validate finite OHLC consistency with strictly positive range (`high > low`)."""
    if not (is_finite(o) and is_finite(h) and is_finite(lo) and is_finite(c)):
        return False
    if h <= lo:
        return False
    if h < max(o, c) or lo > min(o, c):
        return False
    return True


def compute_bar_metrics(o: float, h: float, lo: float, c: float) -> CandleMetrics:
    """Compute measurable candle proportions safely (handling zero range and invalid OHLC)."""
    if not is_valid_ohlc(o, h, lo, c):
        return CandleMetrics(
            open=o,
            high=h,
            low=lo,
            close=c,
            candle_range=0.0,
            body=0.0,
            upper_shadow=0.0,
            lower_shadow=0.0,
            body_ratio=0.0,
            upper_shadow_ratio=0.0,
            lower_shadow_ratio=0.0,
            close_position=0.5,
            is_bullish=False,
            is_bearish=False,
            is_valid=False,
        )

    rng = h - lo
    body = abs(c - o)
    upper_shadow = h - max(o, c)
    lower_shadow = min(o, c) - lo
    return CandleMetrics(
        open=o,
        high=h,
        low=lo,
        close=c,
        candle_range=rng,
        body=body,
        upper_shadow=upper_shadow,
        lower_shadow=lower_shadow,
        body_ratio=body / rng,
        upper_shadow_ratio=upper_shadow / rng,
        lower_shadow_ratio=lower_shadow / rng,
        close_position=(c - lo) / rng,
        is_bullish=c > o,
        is_bearish=c < o,
        is_valid=True,
    )


def build_metrics_series(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
) -> tuple[list[CandleMetrics], list[float]]:
    """Validate equal lengths and precompute per-bar CandleMetrics and Wilder ATR."""
    validate_same_length(opens=opens, highs=highs, lows=lows, closes=closes)
    os_ = to_floats(opens)
    hs = to_floats(highs)
    ls = to_floats(lows)
    cs = to_floats(closes)
    metrics = [
        compute_bar_metrics(o, h, lo, c)
        for o, h, lo, c in zip(os_, hs, ls, cs, strict=True)
    ]
    return metrics, cs


def compute_atr_series(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    period: int,
) -> list[float]:
    """Compute Wilder ATR with safe fallback to bar range during initial warmup."""
    atr_vals = atr(highs, lows, closes, period=period)
    hs = to_floats(highs)
    ls = to_floats(lows)
    out: list[float] = []
    for idx, val in enumerate(atr_vals):
        if is_finite(val):
            out.append(val)
        elif is_finite(hs[idx]) and is_finite(ls[idx]) and hs[idx] > ls[idx]:
            out.append(hs[idx] - ls[idx])
        else:
            out.append(0.0)
    return out


def has_downtrend_context(
    closes: Sequence[float],
    idx: int,
    lookback: int,
    require_context: bool,
) -> bool:
    """Strictly causal prior downtrend check ending at bar `idx - 1`."""
    if not require_context:
        return True
    if idx < lookback:
        return False
    prev = closes[idx - 1]
    earlier = closes[idx - lookback]
    return is_finite(prev) and is_finite(earlier) and prev < earlier


def has_uptrend_context(
    closes: Sequence[float],
    idx: int,
    lookback: int,
    require_context: bool,
) -> bool:
    """Strictly causal prior uptrend check ending at bar `idx - 1`."""
    if not require_context:
        return True
    if idx < lookback:
        return False
    prev = closes[idx - 1]
    earlier = closes[idx - lookback]
    return is_finite(prev) and is_finite(earlier) and prev > earlier


def causal_confirmed_pivot_lows(
    lows: Sequence[float],
    left: int = 3,
    right: int = 3,
) -> list[float]:
    """Return the most recent causally confirmed pivot low available at each bar `t`.

    A pivot low at index `p` requires `left` bars before and `right` bars after `p`,
    so it ONLY becomes known at bar `p + right`. Therefore, at bar `t`, only pivots
    with `p <= t - right - 1` (confirmed strictly prior to bar `t`) are visible.
    Zero look-ahead is guaranteed.
    """
    ls = to_floats(lows)
    n = len(ls)
    out = [math.nan] * n
    last_confirmed = math.nan

    for t in range(n):
        # Candidate pivot `p` that becomes confirmed at bar `t - 1` (strictly prior to `t`)
        p = t - 1 - right
        if p >= left and (p + right) <= t - 1:
            window = ls[p - left : p + right + 1]
            if all(is_finite(v) for v in window):
                center = ls[p]
                if all(center <= v for v in window) and any(center < v for v in window):
                    last_confirmed = center
        out[t] = last_confirmed
    return out


def causal_confirmed_pivot_highs(
    highs: Sequence[float],
    left: int = 3,
    right: int = 3,
) -> list[float]:
    """Return the most recent causally confirmed pivot high available at each bar `t`.

    A pivot high at index `p` only becomes confirmed at bar `p + right`, and is
    exposed strictly for subsequent bars `t > p + right` (zero look-ahead).
    """
    hs = to_floats(highs)
    n = len(hs)
    out = [math.nan] * n
    last_confirmed = math.nan

    for t in range(n):
        p = t - 1 - right
        if p >= left and (p + right) <= t - 1:
            window = hs[p - left : p + right + 1]
            if all(is_finite(v) for v in window):
                center = hs[p]
                if all(center >= v for v in window) and any(center > v for v in window):
                    last_confirmed = center
        out[t] = last_confirmed
    return out


def evaluate_pending_trigger(
    signal: PatternSignal,
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
) -> PendingOrderOutcome:
    """Evaluate a pending stop-entry order strictly on bars after `signal.armed_after_bar`.

    Rules:
    - Never fills on or before `signal.armed_after_bar` (zero retroactive fills).
    - Evaluates bars `t in [armed_after_bar + 1 .. armed_after_bar + expiry_bars]`.
    - Conservative same-bar conflict rule: if invalidation and trigger are both touched
      on the same bar, cancels the pending order conservatively.
    - Gap handling: if a bar opens beyond the stop trigger price, fills at bar open.
    """
    n = validate_same_length(opens=opens, highs=highs, lows=lows)
    start = signal.armed_after_bar + 1
    end = min(n, start + signal.expiry_bars)

    for idx in range(start, end):
        o = float(opens[idx])
        h = float(highs[idx])
        lo = float(lows[idx])
        if not (is_finite(o) and is_finite(h) and is_finite(lo)):
            continue

        if signal.side == "LONG":
            invalidated = lo <= signal.invalidation_price
            triggered = h >= signal.trigger_price
            if invalidated:
                return PendingOrderOutcome(status="CANCELLED_INVALIDATED", cancel_bar=idx)
            if triggered:
                fill_px = max(o, signal.trigger_price)
                return PendingOrderOutcome(status="FILLED", fill_bar=idx, fill_price=fill_px)
        else:
            invalidated = h >= signal.invalidation_price
            triggered = lo <= signal.trigger_price
            if invalidated:
                return PendingOrderOutcome(status="CANCELLED_INVALIDATED", cancel_bar=idx)
            if triggered:
                fill_px = min(o, signal.trigger_price)
                return PendingOrderOutcome(status="FILLED", fill_bar=idx, fill_price=fill_px)

    if end >= start + signal.expiry_bars:
        return PendingOrderOutcome(status="EXPIRED")
    return PendingOrderOutcome(status="OPEN")
