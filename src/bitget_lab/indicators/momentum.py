"""Pure causal momentum & oscillator indicators: MACD, RSI, Stoch, StochRSI, CCI, %R, ROC."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from bitget_lab.indicators._validation import (
    NAN,
    is_finite,
    to_floats,
    validate_period,
    validate_same_length,
)
from bitget_lab.indicators.moving_averages import ema, sma


@dataclass(frozen=True)
class MACDResult:
    """MACD output series (macd line, signal line, histogram)."""

    macd: list[float]
    signal: list[float]
    histogram: list[float]


@dataclass(frozen=True)
class StochasticResult:
    """Stochastic / Stochastic RSI output series (%K and %D)."""

    k: list[float]
    d: list[float]


def macd(
    closes: Sequence[float],
    fast_period: int = 12,
    slow_period: int = 26,
    signal_period: int = 9,
) -> MACDResult:
    """Moving Average Convergence Divergence (strictly causal)."""
    validate_period(fast_period, "fast_period", minimum=1)
    validate_period(slow_period, "slow_period", minimum=1)
    validate_period(signal_period, "signal_period", minimum=1)
    if fast_period >= slow_period:
        raise ValueError(
            f"fast_period ({fast_period}) must be strictly less than slow_period ({slow_period})."
        )

    ema_fast = ema(closes, fast_period)
    ema_slow = ema(closes, slow_period)
    macd_line = [
        (f - s) if (is_finite(f) and is_finite(s)) else NAN
        for f, s in zip(ema_fast, ema_slow, strict=True)
    ]
    signal_line = ema(macd_line, signal_period)
    histogram = [
        (m - sig) if (is_finite(m) and is_finite(sig)) else NAN
        for m, sig in zip(macd_line, signal_line, strict=True)
    ]
    return MACDResult(macd=macd_line, signal=signal_line, histogram=histogram)


def rsi(closes: Sequence[float], period: int = 14) -> list[float]:
    """Wilder's Relative Strength Index (strictly causal).

    Edge cases:
    - Flat series (`avg_gain == 0` and `avg_loss == 0`): returns 50.0 (no division by zero).
    - Pure gains (`avg_loss == 0`): returns 100.0.
    - Pure losses (`avg_gain == 0`): returns 0.0.
    """
    validate_period(period, "period", minimum=1)
    xs = to_floats(closes)
    n = len(xs)
    result = [NAN] * n
    if n <= period:
        return result

    gains: list[float] = [NAN] * n
    losses: list[float] = [NAN] * n
    for idx in range(1, n):
        if is_finite(xs[idx]) and is_finite(xs[idx - 1]):
            delta = xs[idx] - xs[idx - 1]
            gains[idx] = max(delta, 0.0)
            losses[idx] = max(-delta, 0.0)

    avg_gain: float | None = None
    avg_loss: float | None = None

    for idx in range(period, n):
        if avg_gain is None or avg_loss is None:
            g_win = gains[idx - period + 1 : idx + 1]
            l_win = losses[idx - period + 1 : idx + 1]
            if all(is_finite(v) for v in g_win) and all(is_finite(v) for v in l_win):
                avg_gain = sum(g_win) / period
                avg_loss = sum(l_win) / period
            else:
                continue
        else:
            if is_finite(gains[idx]) and is_finite(losses[idx]):
                avg_gain = (avg_gain * (period - 1) + gains[idx]) / period
                avg_loss = (avg_loss * (period - 1) + losses[idx]) / period
            else:
                avg_gain = None
                avg_loss = None
                continue

        if avg_gain == 0.0 and avg_loss == 0.0:
            result[idx] = 50.0
        elif avg_loss == 0.0:
            result[idx] = 100.0
        elif avg_gain == 0.0:
            result[idx] = 0.0
        else:
            rs = avg_gain / avg_loss
            result[idx] = 100.0 - (100.0 / (1.0 + rs))
    return result


def stochastic(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    k_period: int = 14,
    k_smooth: int = 3,
    d_period: int = 3,
) -> StochasticResult:
    """Stochastic Oscillator (%K and %D, strictly causal).

    If `highest_high == lowest_low` (zero range), raw %K defaults to 50.0.
    """
    validate_period(k_period, "k_period", minimum=1)
    validate_period(k_smooth, "k_smooth", minimum=1)
    validate_period(d_period, "d_period", minimum=1)
    n = validate_same_length(highs=highs, lows=lows, closes=closes)

    hs = to_floats(highs)
    ls = to_floats(lows)
    cs = to_floats(closes)

    raw_k = [NAN] * n
    for idx in range(k_period - 1, n):
        h_win = hs[idx - k_period + 1 : idx + 1]
        l_win = ls[idx - k_period + 1 : idx + 1]
        c_val = cs[idx]
        if is_finite(c_val) and all(is_finite(v) for v in h_win) and all(
            is_finite(v) for v in l_win
        ):
            highest = max(h_win)
            lowest = min(l_win)
            span = highest - lowest
            raw_k[idx] = 50.0 if span == 0.0 else 100.0 * (c_val - lowest) / span

    k_line = sma(raw_k, k_smooth)
    d_line = sma(k_line, d_period)
    return StochasticResult(k=k_line, d=d_line)


def stoch_rsi(
    closes: Sequence[float],
    rsi_period: int = 14,
    stoch_period: int = 14,
    k_smooth: int = 3,
    d_period: int = 3,
) -> StochasticResult:
    """Stochastic RSI (strictly causal).

    Applies Stochastic normalization to Wilder's RSI over `stoch_period`, then
    smooths `%K` and `%D`. Returns 50.0 when RSI range in the window is zero.
    """
    validate_period(rsi_period, "rsi_period", minimum=1)
    validate_period(stoch_period, "stoch_period", minimum=1)
    validate_period(k_smooth, "k_smooth", minimum=1)
    validate_period(d_period, "d_period", minimum=1)

    rsi_vals = rsi(closes, period=rsi_period)
    n = len(rsi_vals)
    raw = [NAN] * n

    for idx in range(stoch_period - 1, n):
        win = rsi_vals[idx - stoch_period + 1 : idx + 1]
        if all(is_finite(v) for v in win):
            lo = min(win)
            hi = max(win)
            span = hi - lo
            raw[idx] = 50.0 if span == 0.0 else 100.0 * (win[-1] - lo) / span

    k_line = sma(raw, k_smooth)
    d_line = sma(k_line, d_period)
    return StochasticResult(k=k_line, d=d_line)


def cci(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    period: int = 20,
) -> list[float]:
    """Commodity Channel Index (strictly causal).

    If mean absolute deviation is zero (flat typical price), returns 0.0.
    """
    validate_period(period, "period", minimum=1)
    n = validate_same_length(highs=highs, lows=lows, closes=closes)
    hs = to_floats(highs)
    ls = to_floats(lows)
    cs = to_floats(closes)

    tp = [
        (h + lo + c) / 3.0 if (is_finite(h) and is_finite(lo) and is_finite(c)) else NAN
        for h, lo, c in zip(hs, ls, cs, strict=True)
    ]
    result = [NAN] * n
    for idx in range(period - 1, n):
        win = tp[idx - period + 1 : idx + 1]
        if all(is_finite(v) for v in win):
            mean_tp = sum(win) / period
            mad = sum(abs(v - mean_tp) for v in win) / period
            result[idx] = 0.0 if mad == 0.0 else (win[-1] - mean_tp) / (0.015 * mad)
    return result


def williams_r(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    period: int = 14,
) -> list[float]:
    """Williams %R in range [-100, 0] (strictly causal).

    If `highest_high == lowest_low` (zero range), returns -50.0.
    """
    validate_period(period, "period", minimum=1)
    n = validate_same_length(highs=highs, lows=lows, closes=closes)
    hs = to_floats(highs)
    ls = to_floats(lows)
    cs = to_floats(closes)

    result = [NAN] * n
    for idx in range(period - 1, n):
        h_win = hs[idx - period + 1 : idx + 1]
        l_win = ls[idx - period + 1 : idx + 1]
        c_val = cs[idx]
        if is_finite(c_val) and all(is_finite(v) for v in h_win) and all(
            is_finite(v) for v in l_win
        ):
            highest = max(h_win)
            lowest = min(l_win)
            span = highest - lowest
            result[idx] = -50.0 if span == 0.0 else -100.0 * (highest - c_val) / span
    return result


def roc(closes: Sequence[float], period: int = 12) -> list[float]:
    """Rate of Change in percentage terms (strictly causal).

    Returns NaN during warmup (`idx < period`) or when the reference close is 0.0.
    """
    validate_period(period, "period", minimum=1)
    xs = to_floats(closes)
    n = len(xs)
    result = [NAN] * n
    for idx in range(period, n):
        prev = xs[idx - period]
        curr = xs[idx]
        if is_finite(prev) and is_finite(curr) and prev != 0.0:
            result[idx] = 100.0 * (curr - prev) / prev
    return result
