"""Pure causal trend indicators: ADX/DI, Supertrend, causal Ichimoku, Parabolic SAR."""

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
from bitget_lab.indicators.volatility import atr, true_range


@dataclass(frozen=True)
class ADXResult:
    """Wilder ADX and Directional Indicator outputs (+DI, -DI, ADX)."""

    adx: list[float]
    plus_di: list[float]
    minus_di: list[float]


@dataclass(frozen=True)
class SupertrendResult:
    """Supertrend output series (`direction`: +1 bullish, -1 bearish, 0 warmup)."""

    supertrend: list[float]
    direction: list[int]
    upper_band: list[float]
    lower_band: list[float]


@dataclass(frozen=True)
class IchimokuResult:
    """Strictly causal Ichimoku Cloud output series (zero look-ahead).

    `senkou_span_a[t]` and `senkou_span_b[t]` represent the cloud lines active at
    bar `t`, computed from bar `t - displacement` and projected forward by
    `displacement` bars. `chikou_lagged_close[t]` is `close[t - displacement]`
    so causal strategies can compare `close[t]` against historical close without
    shifting future closes backward onto past bars.
    """

    tenkan_sen: list[float]
    kijun_sen: list[float]
    senkou_span_a: list[float]
    senkou_span_b: list[float]
    chikou_lagged_close: list[float]


@dataclass(frozen=True)
class ParabolicSARResult:
    """Parabolic SAR output series (`direction`: +1 bullish, -1 bearish, 0 warmup)."""

    sar: list[float]
    direction: list[int]


def adx(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    period: int = 14,
) -> ADXResult:
    """Wilder's Average Directional Index (+DI, -DI, ADX; strictly causal).

    Handles zero-range / flat markets safely by outputting 0.0 for DI/DX instead
    of raising ZeroDivisionError.
    """
    validate_period(period, "period", minimum=1)
    n = validate_same_length(highs=highs, lows=lows, closes=closes)
    hs = to_floats(highs)
    ls = to_floats(lows)
    tr = true_range(hs, ls, closes)

    plus_di = [NAN] * n
    minus_di = [NAN] * n
    adx_line = [NAN] * n

    if n <= period:
        return ADXResult(adx=adx_line, plus_di=plus_di, minus_di=minus_di)

    plus_dm = [NAN] * n
    minus_dm = [NAN] * n
    for idx in range(1, n):
        if is_finite(hs[idx]) and is_finite(hs[idx - 1]) and is_finite(ls[idx]) and is_finite(
            ls[idx - 1]
        ):
            up_move = hs[idx] - hs[idx - 1]
            down_move = ls[idx - 1] - ls[idx]
            plus_dm[idx] = up_move if (up_move > down_move and up_move > 0.0) else 0.0
            minus_dm[idx] = down_move if (down_move > up_move and down_move > 0.0) else 0.0

    smooth_tr: float | None = None
    smooth_plus_dm: float | None = None
    smooth_minus_dm: float | None = None
    dx_values: list[float] = [NAN] * n
    prev_adx: float | None = None

    for idx in range(period, n):
        if smooth_tr is None or smooth_plus_dm is None or smooth_minus_dm is None:
            tr_win = tr[idx - period + 1 : idx + 1]
            p_win = plus_dm[idx - period + 1 : idx + 1]
            m_win = minus_dm[idx - period + 1 : idx + 1]
            if (
                all(is_finite(v) for v in tr_win)
                and all(is_finite(v) for v in p_win)
                and all(is_finite(v) for v in m_win)
            ):
                smooth_tr = sum(tr_win)
                smooth_plus_dm = sum(p_win)
                smooth_minus_dm = sum(m_win)
            else:
                continue
        else:
            if is_finite(tr[idx]) and is_finite(plus_dm[idx]) and is_finite(minus_dm[idx]):
                smooth_tr = smooth_tr - (smooth_tr / period) + tr[idx]
                smooth_plus_dm = smooth_plus_dm - (smooth_plus_dm / period) + plus_dm[idx]
                smooth_minus_dm = smooth_minus_dm - (smooth_minus_dm / period) + minus_dm[idx]
            else:
                smooth_tr = None
                smooth_plus_dm = None
                smooth_minus_dm = None
                prev_adx = None
                continue

        if smooth_tr == 0.0:
            pdi = 0.0
            mdi = 0.0
        else:
            pdi = 100.0 * smooth_plus_dm / smooth_tr
            mdi = 100.0 * smooth_minus_dm / smooth_tr

        plus_di[idx] = pdi
        minus_di[idx] = mdi
        di_sum = pdi + mdi
        dx_values[idx] = 0.0 if di_sum == 0.0 else 100.0 * abs(pdi - mdi) / di_sum

        if prev_adx is None:
            if idx >= 2 * period - 1:
                dx_win = dx_values[idx - period + 1 : idx + 1]
                if all(is_finite(v) for v in dx_win):
                    prev_adx = sum(dx_win) / period
                    adx_line[idx] = prev_adx
        else:
            prev_adx = (prev_adx * (period - 1) + dx_values[idx]) / period
            adx_line[idx] = prev_adx

    return ADXResult(adx=adx_line, plus_di=plus_di, minus_di=minus_di)


def supertrend(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    atr_period: int = 10,
    multiplier: float = 3.0,
) -> SupertrendResult:
    """Supertrend indicator (strictly causal).

    Direction is +1 (uptrend, using lower band) or -1 (downtrend, using upper band),
    and 0 during ATR warmup.
    """
    validate_period(atr_period, "atr_period", minimum=1)
    mult = validate_positive_float(multiplier, "multiplier")
    n = validate_same_length(highs=highs, lows=lows, closes=closes)
    hs = to_floats(highs)
    ls = to_floats(lows)
    cs = to_floats(closes)
    atr_vals = atr(hs, ls, cs, period=atr_period)

    st_line = [NAN] * n
    direction = [0] * n
    final_upper = [NAN] * n
    final_lower = [NAN] * n

    for idx in range(n):
        a = atr_vals[idx]
        if not (is_finite(hs[idx]) and is_finite(ls[idx]) and is_finite(cs[idx]) and is_finite(a)):
            continue

        hl2 = 0.5 * (hs[idx] + ls[idx])
        basic_upper = hl2 + mult * a
        basic_lower = hl2 - mult * a

        if idx == 0 or direction[idx - 1] == 0:
            final_upper[idx] = basic_upper
            final_lower[idx] = basic_lower
            if cs[idx] >= hl2:
                direction[idx] = 1
                st_line[idx] = final_lower[idx]
            else:
                direction[idx] = -1
                st_line[idx] = final_upper[idx]
            continue

        prev_upper = final_upper[idx - 1]
        prev_lower = final_lower[idx - 1]
        prev_close = cs[idx - 1]
        prev_dir = direction[idx - 1]

        final_upper[idx] = (
            basic_upper if (basic_upper < prev_upper or prev_close > prev_upper) else prev_upper
        )
        final_lower[idx] = (
            basic_lower if (basic_lower > prev_lower or prev_close < prev_lower) else prev_lower
        )

        if prev_dir == 1:
            if cs[idx] < final_lower[idx]:
                direction[idx] = -1
                st_line[idx] = final_upper[idx]
            else:
                direction[idx] = 1
                st_line[idx] = final_lower[idx]
        else:
            if cs[idx] > final_upper[idx]:
                direction[idx] = 1
                st_line[idx] = final_lower[idx]
            else:
                direction[idx] = -1
                st_line[idx] = final_upper[idx]

    return SupertrendResult(
        supertrend=st_line,
        direction=direction,
        upper_band=final_upper,
        lower_band=final_lower,
    )


def _midpoint_channel(highs: list[float], lows: list[float], period: int) -> list[float]:
    n = len(highs)
    result = [NAN] * n
    for idx in range(period - 1, n):
        h_win = highs[idx - period + 1 : idx + 1]
        l_win = lows[idx - period + 1 : idx + 1]
        if all(is_finite(v) for v in h_win) and all(is_finite(v) for v in l_win):
            result[idx] = 0.5 * (max(h_win) + min(l_win))
    return result


def ichimoku(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    tenkan_period: int = 9,
    kijun_period: int = 26,
    senkou_b_period: int = 52,
    displacement: int = 26,
) -> IchimokuResult:
    """Strictly causal Ichimoku Kinko Hyo (zero look-ahead).

    Senkou Span A and B are shifted *forward* by `displacement` bars so that
    `senkou_span_a[t]` and `senkou_span_b[t]` depend strictly on bars `<= t - displacement`.
    No future closes are ever shifted backward onto earlier bars.
    """
    validate_period(tenkan_period, "tenkan_period", minimum=1)
    validate_period(kijun_period, "kijun_period", minimum=1)
    validate_period(senkou_b_period, "senkou_b_period", minimum=1)
    validate_period(displacement, "displacement", minimum=1)
    n = validate_same_length(highs=highs, lows=lows, closes=closes)

    hs = to_floats(highs)
    ls = to_floats(lows)
    cs = to_floats(closes)

    tenkan = _midpoint_channel(hs, ls, tenkan_period)
    kijun = _midpoint_channel(hs, ls, kijun_period)
    raw_span_a = [
        0.5 * (t + k) if (is_finite(t) and is_finite(k)) else NAN
        for t, k in zip(tenkan, kijun, strict=True)
    ]
    raw_span_b = _midpoint_channel(hs, ls, senkou_b_period)

    senkou_a = [NAN] * n
    senkou_b = [NAN] * n
    chikou_lagged = [NAN] * n

    for idx in range(displacement, n):
        senkou_a[idx] = raw_span_a[idx - displacement]
        senkou_b[idx] = raw_span_b[idx - displacement]
        chikou_lagged[idx] = cs[idx - displacement]

    return IchimokuResult(
        tenkan_sen=tenkan,
        kijun_sen=kijun,
        senkou_span_a=senkou_a,
        senkou_span_b=senkou_b,
        chikou_lagged_close=chikou_lagged,
    )


def parabolic_sar(
    highs: Sequence[float],
    lows: Sequence[float],
    step: float = 0.02,
    max_step: float = 0.20,
) -> ParabolicSARResult:
    """Wilder's Parabolic SAR (strictly causal).

    Initializes direction on bar 1 using bar 0 and bar 1 only (`high[1] >= high[0]`
    -> bullish, else bearish). Bar 0 is warmup (`NaN`, direction `0`).
    """
    af_step = validate_positive_float(step, "step")
    af_max = validate_positive_float(max_step, "max_step")
    if af_step > af_max:
        raise ValueError(f"step ({af_step}) cannot exceed max_step ({af_max}).")

    n = validate_same_length(highs=highs, lows=lows)
    hs = to_floats(highs)
    ls = to_floats(lows)

    sar_line = [NAN] * n
    direction = [0] * n
    if n < 2:
        return ParabolicSARResult(sar=sar_line, direction=direction)

    if not (is_finite(hs[0]) and is_finite(ls[0]) and is_finite(hs[1]) and is_finite(ls[1])):
        return ParabolicSARResult(sar=sar_line, direction=direction)

    bullish = hs[1] >= hs[0]
    af = af_step
    if bullish:
        sar = ls[0]
        ep = max(hs[0], hs[1])
        direction[1] = 1
    else:
        sar = hs[0]
        ep = min(ls[0], ls[1])
        direction[1] = -1
    sar_line[1] = sar

    for idx in range(2, n):
        h = hs[idx]
        lo = ls[idx]
        if not (is_finite(h) and is_finite(lo)):
            break

        next_sar = sar + af * (ep - sar)

        if bullish:
            next_sar = min(next_sar, ls[idx - 1], ls[idx - 2])
            if lo < next_sar:
                bullish = False
                sar = ep
                ep = lo
                af = af_step
            else:
                sar = next_sar
                if h > ep:
                    ep = h
                    af = min(af + af_step, af_max)
        else:
            next_sar = max(next_sar, hs[idx - 1], hs[idx - 2])
            if h > next_sar:
                bullish = True
                sar = ep
                ep = h
                af = af_step
            else:
                sar = next_sar
                if lo < ep:
                    ep = lo
                    af = min(af + af_step, af_max)

        sar_line[idx] = sar
        direction[idx] = 1 if bullish else -1

    return ParabolicSARResult(sar=sar_line, direction=direction)
