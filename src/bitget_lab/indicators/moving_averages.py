"""Pure causal moving-average indicators: SMA, EMA, WMA, and HMA."""

from __future__ import annotations

import math
from collections.abc import Sequence

from bitget_lab.indicators._validation import NAN, is_finite, to_floats, validate_period


def sma(values: Sequence[float], period: int) -> list[float]:
    """Simple Moving Average (strictly causal).

    Warmup: returns NaN for the first `period - 1` bars or whenever any value
    in the rolling window is non-finite.
    """
    validate_period(period, "period", minimum=1)
    xs = to_floats(values)
    n = len(xs)
    result = [NAN] * n
    if n < period:
        return result

    for idx in range(period - 1, n):
        window = xs[idx - period + 1 : idx + 1]
        if all(is_finite(v) for v in window):
            result[idx] = sum(window) / period
    return result


def ema(values: Sequence[float], period: int) -> list[float]:
    """Exponential Moving Average (strictly causal, SMA-seeded).

    Seeds on the first window of `period` consecutive finite values using their
    arithmetic mean, then applies `alpha = 2 / (period + 1)` recursively.
    """
    validate_period(period, "period", minimum=1)
    xs = to_floats(values)
    n = len(xs)
    result = [NAN] * n
    if n < period:
        return result

    alpha = 2.0 / (period + 1.0)
    prev_ema: float | None = None

    for idx in range(n):
        val = xs[idx]
        if prev_ema is None:
            if idx >= period - 1:
                window = xs[idx - period + 1 : idx + 1]
                if all(is_finite(v) for v in window):
                    prev_ema = sum(window) / period
                    result[idx] = prev_ema
        else:
            if is_finite(val):
                prev_ema = alpha * val + (1.0 - alpha) * prev_ema
                result[idx] = prev_ema
            else:
                prev_ema = None
    return result


def wma(values: Sequence[float], period: int) -> list[float]:
    """Weighted Moving Average with linear weights 1..period (strictly causal)."""
    validate_period(period, "period", minimum=1)
    xs = to_floats(values)
    n = len(xs)
    result = [NAN] * n
    if n < period:
        return result

    denom = period * (period + 1) / 2.0
    for idx in range(period - 1, n):
        window = xs[idx - period + 1 : idx + 1]
        if all(is_finite(v) for v in window):
            weighted_sum = sum(v * (weight + 1) for weight, v in enumerate(window))
            result[idx] = weighted_sum / denom
    return result


def hma(values: Sequence[float], period: int) -> list[float]:
    """Hull Moving Average (strictly causal).

    Formula: `WMA(2 * WMA(x, floor(period / 2)) - WMA(x, period), floor(sqrt(period)))`.
    """
    validate_period(period, "period", minimum=1)
    xs = to_floats(values)
    if period == 1:
        return [v if is_finite(v) else NAN for v in xs]

    half_period = max(1, period // 2)
    sqrt_period = max(1, int(math.isqrt(period)))

    wma_half = wma(xs, half_period)
    wma_full = wma(xs, period)

    raw_hull = [
        (2.0 * h - f) if (is_finite(h) and is_finite(f)) else NAN
        for h, f in zip(wma_half, wma_full, strict=True)
    ]
    return wma(raw_hull, sqrt_period)
