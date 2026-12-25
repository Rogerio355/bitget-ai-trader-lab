"""Pure causal volume & price-volume indicators: OBV, MFI, rolling/anchored VWAP, volume spike."""

from __future__ import annotations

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
from bitget_lab.indicators.moving_averages import sma


@dataclass(frozen=True)
class VolumeSpikeResult:
    """Volume spike output series (rolling volume MA, relative ratio, spike flag)."""

    volume_ma: list[float]
    ratio: list[float]
    is_spike: list[bool]


def obv(closes: Sequence[float], volumes: Sequence[float]) -> list[float]:
    """On-Balance Volume (strictly causal).

    Starts at 0.0 on bar 0. For `t >= 1`: adds `volume[t]` if `close[t] > close[t-1]`,
    subtracts `volume[t]` if `close[t] < close[t-1]`, and leaves unchanged when equal.
    """
    n = validate_same_length(closes=closes, volumes=volumes)
    cs = to_floats(closes)
    vs = to_floats(volumes)

    result = [NAN] * n
    if n == 0:
        return result

    if is_finite(cs[0]) and is_finite(vs[0]):
        result[0] = 0.0

    for idx in range(1, n):
        if not (
            is_finite(result[idx - 1])
            and is_finite(cs[idx])
            and is_finite(cs[idx - 1])
            and is_finite(vs[idx])
        ):
            continue
        if cs[idx] > cs[idx - 1]:
            result[idx] = result[idx - 1] + vs[idx]
        elif cs[idx] < cs[idx - 1]:
            result[idx] = result[idx - 1] - vs[idx]
        else:
            result[idx] = result[idx - 1]
    return result


def mfi(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    volumes: Sequence[float],
    period: int = 14,
) -> list[float]:
    """Money Flow Index in [0, 100] (strictly causal).

    Edge cases:
    - Both positive and negative flow sums are 0.0 -> returns 50.0.
    - Negative flow sum is 0.0 (positive > 0) -> returns 100.0.
    - Positive flow sum is 0.0 (negative > 0) -> returns 0.0.
    """
    validate_period(period, "period", minimum=1)
    n = validate_same_length(highs=highs, lows=lows, closes=closes, volumes=volumes)
    hs = to_floats(highs)
    ls = to_floats(lows)
    cs = to_floats(closes)
    vs = to_floats(volumes)

    result = [NAN] * n
    if n <= period:
        return result

    tp = [
        (h + lo + c) / 3.0 if (is_finite(h) and is_finite(lo) and is_finite(c)) else NAN
        for h, lo, c in zip(hs, ls, cs, strict=True)
    ]

    pos_flow = [NAN] * n
    neg_flow = [NAN] * n
    for idx in range(1, n):
        if is_finite(tp[idx]) and is_finite(tp[idx - 1]) and is_finite(vs[idx]):
            raw_mf = tp[idx] * vs[idx]
            if tp[idx] > tp[idx - 1]:
                pos_flow[idx] = raw_mf
                neg_flow[idx] = 0.0
            elif tp[idx] < tp[idx - 1]:
                pos_flow[idx] = 0.0
                neg_flow[idx] = raw_mf
            else:
                pos_flow[idx] = 0.0
                neg_flow[idx] = 0.0

    for idx in range(period, n):
        p_win = pos_flow[idx - period + 1 : idx + 1]
        n_win = neg_flow[idx - period + 1 : idx + 1]
        if all(is_finite(v) for v in p_win) and all(is_finite(v) for v in n_win):
            pos_sum = sum(p_win)
            neg_sum = sum(n_win)
            if pos_sum == 0.0 and neg_sum == 0.0:
                result[idx] = 50.0
            elif neg_sum == 0.0:
                result[idx] = 100.0
            elif pos_sum == 0.0:
                result[idx] = 0.0
            else:
                ratio = pos_sum / neg_sum
                result[idx] = 100.0 - (100.0 / (1.0 + ratio))
    return result


def rolling_vwap(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    volumes: Sequence[float],
    window: int = 20,
    reset_flags: Sequence[bool] | None = None,
) -> list[float]:
    """Rolling (or session-anchored) Volume-Weighted Average Price (strictly causal).

    Reset / window rule (explicitly documented for 24/7 crypto futures):
    - **Rolling mode (`reset_flags is None`, default):** computes VWAP over a fixed
      sliding window of the last `window` closed candles (`[t - window + 1 .. t]`).
      No daily/session reset occurs; warmup is `window - 1` bars (NaN).
    - **Anchored / session-reset mode (`reset_flags` provided):** whenever
      `reset_flags[t]` is `True`, cumulative `typical_price * volume` and `volume`
      reset at bar `t`, and VWAP accumulates causally from that anchor bar forward
      (capped to at most `window` bars if `window` is smaller, or full session when
      accumulating since the last reset).

    Returns NaN when cumulative volume in the active window is <= 0.0 (safe guard
    against zero-volume bars / division by zero).
    """
    validate_period(window, "window", minimum=1)
    n = validate_same_length(highs=highs, lows=lows, closes=closes, volumes=volumes)
    if reset_flags is not None and len(reset_flags) != n:
        raise ValueError(
            f"reset_flags length ({len(reset_flags)}) must match series length ({n})."
        )

    hs = to_floats(highs)
    ls = to_floats(lows)
    cs = to_floats(closes)
    vs = to_floats(volumes)

    tp = [
        (h + lo + c) / 3.0 if (is_finite(h) and is_finite(lo) and is_finite(c)) else NAN
        for h, lo, c in zip(hs, ls, cs, strict=True)
    ]

    result = [NAN] * n

    if reset_flags is None:
        for idx in range(window - 1, n):
            tp_win = tp[idx - window + 1 : idx + 1]
            v_win = vs[idx - window + 1 : idx + 1]
            if all(is_finite(x) for x in tp_win) and all(is_finite(v) for v in v_win):
                vol_sum = sum(v_win)
                if vol_sum > 0.0:
                    pv_sum = sum(p * v for p, v in zip(tp_win, v_win, strict=True))
                    result[idx] = pv_sum / vol_sum
        return result

    anchor_idx = 0
    for idx in range(n):
        if reset_flags[idx]:
            anchor_idx = idx
        start = max(anchor_idx, idx - window + 1)
        tp_win = tp[start : idx + 1]
        v_win = vs[start : idx + 1]
        if all(is_finite(x) for x in tp_win) and all(is_finite(v) for v in v_win):
            vol_sum = sum(v_win)
            if vol_sum > 0.0:
                pv_sum = sum(p * v for p, v in zip(tp_win, v_win, strict=True))
                result[idx] = pv_sum / vol_sum
    return result


def volume_spike(
    volumes: Sequence[float],
    ma_period: int = 20,
    multiplier: float = 1.5,
) -> VolumeSpikeResult:
    """Volume Spike detector relative to rolling SMA of volume (strictly causal).

    `ratio[t] = volume[t] / volume_ma[t]` when `volume_ma[t] > 0`, else NaN.
    `is_spike[t]` is True when `ratio[t] >= multiplier`.
    """
    validate_period(ma_period, "ma_period", minimum=1)
    mult = validate_positive_float(multiplier, "multiplier")
    vs = to_floats(volumes)
    n = len(vs)

    vol_ma = sma(vs, ma_period)
    ratio = [NAN] * n
    is_spike = [False] * n

    for idx in range(n):
        v = vs[idx]
        m = vol_ma[idx]
        if is_finite(v) and is_finite(m) and m > 0.0:
            r = v / m
            ratio[idx] = r
            is_spike[idx] = r >= mult

    return VolumeSpikeResult(volume_ma=vol_ma, ratio=ratio, is_spike=is_spike)
