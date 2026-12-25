"""Pure causal volatility, bands, and channel indicators: TR, ATR, BB, Keltner, Donchian."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from bitget_lab.indicators._validation import (
    NAN,
    is_finite,
    to_floats,
    validate_period,
    validate_positive_float,
    validate_same_length,
)
from bitget_lab.indicators.moving_averages import ema, sma


@dataclass(frozen=True)
class BollingerBandsResult:
    """Bollinger Bands output series (middle, upper, lower, bandwidth)."""

    middle: list[float]
    upper: list[float]
    lower: list[float]
    bandwidth: list[float]


@dataclass(frozen=True)
class KeltnerChannelResult:
    """Keltner Channel output series (middle EMA, upper, lower)."""

    middle: list[float]
    upper: list[float]
    lower: list[float]


@dataclass(frozen=True)
class DonchianChannelResult:
    """Donchian Channel output series (upper, lower, middle)."""

    upper: list[float]
    lower: list[float]
    middle: list[float]


def true_range(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
) -> list[float]:
    """True Range (strictly causal).

    At index 0, uses `high[0] - low[0]`. For `t >= 1`, uses
    `max(high[t] - low[t], abs(high[t] - close[t-1]), abs(low[t] - close[t-1]))`.
    """
    n = validate_same_length(highs=highs, lows=lows, closes=closes)
    hs = to_floats(highs)
    ls = to_floats(lows)
    cs = to_floats(closes)

    result = [NAN] * n
    for idx in range(n):
        h = hs[idx]
        lo = ls[idx]
        if not (is_finite(h) and is_finite(lo)):
            continue
        if idx == 0 or not is_finite(cs[idx - 1]):
            result[idx] = max(0.0, h - lo)
        else:
            prev_c = cs[idx - 1]
            result[idx] = max(h - lo, abs(h - prev_c), abs(lo - prev_c))
    return result


def atr(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    period: int = 14,
) -> list[float]:
    """Wilder's Average True Range (strictly causal).

    Seeds at the first window of `period` consecutive finite True Range values
    using their arithmetic mean, then applies Wilder smoothing.
    """
    validate_period(period, "period", minimum=1)
    tr = true_range(highs, lows, closes)
    n = len(tr)
    result = [NAN] * n
    if n < period:
        return result

    prev_atr: float | None = None
    for idx in range(n):
        val = tr[idx]
        if prev_atr is None:
            if idx >= period - 1:
                win = tr[idx - period + 1 : idx + 1]
                if all(is_finite(v) for v in win):
                    prev_atr = sum(win) / period
                    result[idx] = prev_atr
        else:
            if is_finite(val):
                prev_atr = (prev_atr * (period - 1) + val) / period
                result[idx] = prev_atr
            else:
                prev_atr = None
    return result


def bollinger_bands(
    closes: Sequence[float],
    period: int = 20,
    std_dev: float = 2.0,
) -> BollingerBandsResult:
    """Bollinger Bands using population standard deviation (strictly causal).

    `bandwidth` is `(upper - lower) / middle`, or NaN when `middle == 0.0`.
    """
    validate_period(period, "period", minimum=1)
    mult = validate_positive_float(std_dev, "std_dev")
    xs = to_floats(closes)
    n = len(xs)

    middle = sma(xs, period)
    upper = [NAN] * n
    lower = [NAN] * n
    bandwidth = [NAN] * n

    for idx in range(period - 1, n):
        mid = middle[idx]
        if not is_finite(mid):
            continue
        win = xs[idx - period + 1 : idx + 1]
        variance = sum((v - mid) ** 2 for v in win) / period
        sigma = math.sqrt(variance)
        up = mid + mult * sigma
        lo = mid - mult * sigma
        upper[idx] = up
        lower[idx] = lo
        bandwidth[idx] = (up - lo) / mid if mid != 0.0 else NAN

    return BollingerBandsResult(
        middle=middle,
        upper=upper,
        lower=lower,
        bandwidth=bandwidth,
    )


def keltner_channel(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    ema_period: int = 20,
    atr_period: int = 20,
    multiplier: float = 1.5,
) -> KeltnerChannelResult:
    """Keltner Channel around EMA(closes) +/- multiplier * ATR (strictly causal)."""
    validate_period(ema_period, "ema_period", minimum=1)
    validate_period(atr_period, "atr_period", minimum=1)
    mult = validate_positive_float(multiplier, "multiplier")
    n = validate_same_length(highs=highs, lows=lows, closes=closes)

    middle = ema(closes, ema_period)
    atr_vals = atr(highs, lows, closes, atr_period)
    upper = [NAN] * n
    lower = [NAN] * n

    for idx in range(n):
        mid = middle[idx]
        a = atr_vals[idx]
        if is_finite(mid) and is_finite(a):
            upper[idx] = mid + mult * a
            lower[idx] = mid - mult * a

    return KeltnerChannelResult(middle=middle, upper=upper, lower=lower)


def donchian_channel(
    highs: Sequence[float],
    lows: Sequence[float],
    period: int = 20,
) -> DonchianChannelResult:
    """Donchian Channel over rolling `period` closed bars (strictly causal).

    At index `t`, `upper[t] = max(high[t - period + 1 : t + 1])` and
    `lower[t] = min(low[t - period + 1 : t + 1])`. Strategies checking a breakout
    against the previous `N` candles compare `close[t]` against `upper[t - 1]`.
    """
    validate_period(period, "period", minimum=1)
    n = validate_same_length(highs=highs, lows=lows)
    hs = to_floats(highs)
    ls = to_floats(lows)

    upper = [NAN] * n
    lower = [NAN] * n
    middle = [NAN] * n

    for idx in range(period - 1, n):
        h_win = hs[idx - period + 1 : idx + 1]
        l_win = ls[idx - period + 1 : idx + 1]
        if all(is_finite(v) for v in h_win) and all(is_finite(v) for v in l_win):
            hi = max(h_win)
            lo = min(l_win)
            upper[idx] = hi
            lower[idx] = lo
            middle[idx] = 0.5 * (hi + lo)

    return DonchianChannelResult(upper=upper, lower=lower, middle=middle)
