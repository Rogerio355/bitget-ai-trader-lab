"""Data quality validation, deduplication, and anomaly reporting for market candles."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from bitget_lab.engine.types import OHLCVBar

TIMEFRAME_MINUTES: dict[str, int] = {
    "1m": 1,
    "3m": 3,
    "5m": 5,
    "15m": 15,
    "30m": 30,
    "1H": 60,
    "2H": 120,
    "4H": 240,
    "6H": 360,
    "12H": 720,
    "1D": 1440,
}


def timeframe_to_ms(timeframe: str) -> int:
    """Return the exact candle duration in milliseconds for a supported Bitget timeframe."""
    if timeframe not in TIMEFRAME_MINUTES:
        supported = ", ".join(TIMEFRAME_MINUTES)
        raise ValueError(f"Unsupported timeframe {timeframe!r}. Supported: {supported}.")
    return TIMEFRAME_MINUTES[timeframe] * 60_000


@dataclass(frozen=True)
class DataGap:
    """Represents a missing contiguous interval between two consecutive candle timestamps."""

    expected_start_ms: int
    actual_next_ms: int
    missing_bars: int


@dataclass(frozen=True)
class DataQualityReport:
    """Objective quality summary produced after normalizing a raw candle sequence."""

    symbol: str
    timeframe: str
    raw_count: int
    valid_count: int
    invalid_ohlc_count: int
    duplicate_count: int
    zero_volume_count: int
    missing_bars_total: int
    gaps: tuple[DataGap, ...]
    first_timestamp_ms: int | None
    last_timestamp_ms: int | None

    @property
    def is_clean(self) -> bool:
        """Return True when no invalid candles, duplicates, or missing gaps were detected."""
        return (
            self.invalid_ohlc_count == 0
            and self.duplicate_count == 0
            and self.missing_bars_total == 0
        )


def _is_valid_raw_ohlcv(
    ts_ms: int,
    o: float,
    h: float,
    lo: float,
    c: float,
    v: float,
) -> bool:
    if ts_ms < 0:
        return False
    if not all(math.isfinite(x) for x in (o, h, lo, c, v)):
        return False
    if lo <= 0.0 or h < lo or v < 0.0:
        return False
    if h < max(o, c) or lo > min(o, c):
        return False
    return True


def normalize_and_validate_candles(
    raw_rows: Sequence[Mapping[str, Any]],
    *,
    symbol: str,
    timeframe: str,
) -> tuple[tuple[OHLCVBar, ...], DataQualityReport]:
    """Validate, deduplicate, sort in UTC, and audit raw candle rows.

    Each row must contain `timestamp_ms`, `open`, `high`, `low`, `close`, and `volume`.
    Invalid rows are counted and dropped rather than silently corrupted.
    Duplicate timestamps are deduplicated (keeping the latest occurrence) and counted.
    """
    step_ms = timeframe_to_ms(timeframe)
    raw_count = len(raw_rows)
    invalid_count = 0
    duplicate_count = 0
    by_ts: dict[int, OHLCVBar] = {}

    for row in raw_rows:
        try:
            ts_ms = int(row["timestamp_ms"])
            o = float(row["open"])
            h = float(row["high"])
            lo = float(row["low"])
            c = float(row["close"])
            v = float(row.get("volume", 0.0))
        except (KeyError, TypeError, ValueError):
            invalid_count += 1
            continue

        if not _is_valid_raw_ohlcv(ts_ms, o, h, lo, c, v):
            invalid_count += 1
            continue

        if ts_ms in by_ts:
            duplicate_count += 1

        by_ts[ts_ms] = OHLCVBar(
            timestamp_ms=ts_ms,
            close_timestamp_ms=ts_ms + step_ms,
            open=o,
            high=h,
            low=lo,
            close=c,
            volume=v,
        )

    sorted_bars = tuple(by_ts[ts] for ts in sorted(by_ts))
    zero_volume_count = sum(1 for b in sorted_bars if b.volume == 0.0)

    gaps: list[DataGap] = []
    missing_total = 0
    for idx in range(1, len(sorted_bars)):
        prev_ts = sorted_bars[idx - 1].timestamp_ms
        curr_ts = sorted_bars[idx].timestamp_ms
        diff = curr_ts - prev_ts
        if diff > step_ms:
            missing_bars = (diff // step_ms) - 1
            if missing_bars > 0:
                gaps.append(
                    DataGap(
                        expected_start_ms=prev_ts + step_ms,
                        actual_next_ms=curr_ts,
                        missing_bars=missing_bars,
                    )
                )
                missing_total += missing_bars

    report = DataQualityReport(
        symbol=symbol,
        timeframe=timeframe,
        raw_count=raw_count,
        valid_count=len(sorted_bars),
        invalid_ohlc_count=invalid_count,
        duplicate_count=duplicate_count,
        zero_volume_count=zero_volume_count,
        missing_bars_total=missing_total,
        gaps=tuple(gaps),
        first_timestamp_ms=sorted_bars[0].timestamp_ms if sorted_bars else None,
        last_timestamp_ms=sorted_bars[-1].timestamp_ms if sorted_bars else None,
    )
    return sorted_bars, report
