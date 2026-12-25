"""Controlled causal confluence filter arms (Spec V2 Section 6.2, zero look-ahead)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from bitget_lab.engine.types import EntrySignal, OHLCVBar
from bitget_lab.indicators import adx, atr, ema, rsi, sma

FilterName = Literal[
    "trend_ema200",
    "rsi_momentum",
    "adx_regime",
    "volume_confirm",
    "atr_activity",
]

ALL_SINGLE_FILTERS: tuple[FilterName, ...] = (
    "trend_ema200",
    "rsi_momentum",
    "adx_regime",
    "volume_confirm",
    "atr_activity",
)


@dataclass(frozen=True)
class FilterArmSpec:
    """Specification of a controlled confluence filter test arm (0, 1, or 2 filters)."""

    arm_id: str
    filters: tuple[FilterName, ...] = ()


def apply_confluence_filters(
    entry_signals: Sequence[EntrySignal],
    bars: Sequence[OHLCVBar],
    filters: Sequence[FilterName],
) -> list[EntrySignal]:
    """Filter entry signals causally using closed-bar indicator values at `signal_bar_index`."""
    if not filters or not entry_signals or not bars:
        return list(entry_signals)

    active = set(filters)
    highs = [b.high for b in bars]
    lows = [b.low for b in bars]
    closes = [b.close for b in bars]
    volumes = [b.volume for b in bars]

    ema200 = ema(closes, 200) if "trend_ema200" in active else []
    rsi14 = rsi(closes, 14) if "rsi_momentum" in active else []
    adx14 = adx(highs, lows, closes, 14) if "adx_regime" in active else None
    vol_ma20 = sma(volumes, 20) if "volume_confirm" in active else []
    atr14 = atr(highs, lows, closes, 14) if "atr_activity" in active else []
    atr_ma50 = sma(atr14, 50) if "atr_activity" in active else []

    filtered: list[EntrySignal] = []
    for sig in entry_signals:
        idx = sig.signal_bar_index
        if idx < 0 or idx >= len(bars):
            continue

        passed = True

        if "trend_ema200" in active:
            e_val = ema200[idx]
            if not math.isfinite(e_val):
                passed = False
            elif sig.side == "LONG" and closes[idx] <= e_val:
                passed = False
            elif sig.side == "SHORT" and closes[idx] >= e_val:
                passed = False

        if passed and "rsi_momentum" in active:
            r_val = rsi14[idx]
            if not math.isfinite(r_val):
                passed = False
            elif sig.side == "LONG" and r_val < 50.0:
                passed = False
            elif sig.side == "SHORT" and r_val > 50.0:
                passed = False

        if passed and "adx_regime" in active and adx14 is not None:
            a_val = adx14.adx[idx]
            p_di = adx14.plus_di[idx]
            m_di = adx14.minus_di[idx]
            if not (math.isfinite(a_val) and math.isfinite(p_di) and math.isfinite(m_di)):
                passed = False
            elif a_val < 20.0:
                passed = False
            elif sig.side == "LONG" and p_di <= m_di:
                passed = False
            elif sig.side == "SHORT" and m_di <= p_di:
                passed = False

        if passed and "volume_confirm" in active:
            vm = vol_ma20[idx]
            if not math.isfinite(vm) or vm <= 0.0 or volumes[idx] < 1.2 * vm:
                passed = False

        if passed and "atr_activity" in active:
            av = atr14[idx]
            am = atr_ma50[idx]
            if not (math.isfinite(av) and math.isfinite(am)) or av < am:
                passed = False

        if passed:
            filtered.append(sig)

    return filtered
