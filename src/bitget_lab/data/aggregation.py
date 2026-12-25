"""Deterministic UTC 2H candle aggregation and strictly causal multi-timeframe alignment."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from bitget_lab.engine.types import OHLCVBar

ONE_HOUR_MS = 3_600_000
TWO_HOURS_MS = 7_200_000


@dataclass(frozen=True)
class AggregationReport:
    """Audit summary of aggregating closed 1H candles into UTC-aligned 2H bars."""

    input_1h_bars: int
    output_2h_bars: int
    discarded_incomplete_windows: int
    discarded_misaligned_bars: int


def aggregate_1h_to_2h(
    bars_1h: Sequence[OHLCVBar],
) -> tuple[tuple[OHLCVBar, ...], AggregationReport]:
    """Aggregate closed 1H candles into strictly UTC-aligned 2H candles.

    Rules:
    - Each 2H window starts at an exact even UTC hour (`timestamp_ms % 7_200_000 == 0`).
    - Every input candle must be a 1H candle aligned to an exact UTC hour boundary.
    - A 2H bar is emitted ONLY when BOTH consecutive closed 1H candles (`t0` and `t0 + 1H`)
      are present. Incomplete, single-candle, or gapped windows are discarded and counted.
    - Optional mark-price OHLC fields are aggregated when present on both 1H bars.
    """
    buckets: dict[int, dict[int, OHLCVBar]] = defaultdict(dict)
    misaligned = 0

    for bar in bars_1h:
        duration = bar.close_timestamp_ms - bar.timestamp_ms
        if duration != ONE_HOUR_MS or (bar.timestamp_ms % ONE_HOUR_MS) != 0:
            misaligned += 1
            continue
        bucket_start = (bar.timestamp_ms // TWO_HOURS_MS) * TWO_HOURS_MS
        buckets[bucket_start][bar.timestamp_ms] = bar

    out: list[OHLCVBar] = []
    discarded_incomplete = 0

    for bucket_start in sorted(buckets):
        pair_map = buckets[bucket_start]
        first = pair_map.get(bucket_start)
        second = pair_map.get(bucket_start + ONE_HOUR_MS)
        if first is None or second is None:
            discarded_incomplete += 1
            continue

        has_mark = (
            first.mark_open is not None
            and first.mark_high is not None
            and first.mark_low is not None
            and first.mark_close is not None
            and second.mark_open is not None
            and second.mark_high is not None
            and second.mark_low is not None
            and second.mark_close is not None
        )
        out.append(
            OHLCVBar(
                timestamp_ms=bucket_start,
                close_timestamp_ms=bucket_start + TWO_HOURS_MS,
                open=first.open,
                high=max(first.high, second.high),
                low=min(first.low, second.low),
                close=second.close,
                volume=first.volume + second.volume,
                mark_open=first.mark_open if has_mark else None,
                mark_high=(
                    max(first.mark_high, second.mark_high)  # type: ignore[type-var]
                    if has_mark
                    else None
                ),
                mark_low=(
                    min(first.mark_low, second.mark_low)  # type: ignore[type-var]
                    if has_mark
                    else None
                ),
                mark_close=second.mark_close if has_mark else None,
            )
        )

    report = AggregationReport(
        input_1h_bars=len(bars_1h),
        output_2h_bars=len(out),
        discarded_incomplete_windows=discarded_incomplete,
        discarded_misaligned_bars=misaligned,
    )
    return tuple(out), report


def align_htf_to_ltf(
    ltf_bars: Sequence[OHLCVBar],
    htf_bars: Sequence[OHLCVBar],
) -> tuple[OHLCVBar | None, ...]:
    """Align higher-timeframe (HTF) bars to lower-timeframe (LTF) bars causally.

    Strict zero look-ahead invariant:
    At LTF bar `t`, the returned HTF bar is the most recent HTF bar whose
    `close_timestamp_ms <= ltf_bars[t].close_timestamp_ms`. Any HTF bar that is
    still forming at `ltf_bars[t].close_timestamp_ms` is NEVER exposed.
    """
    sorted_htf = sorted(htf_bars, key=lambda b: b.close_timestamp_ms)
    aligned: list[OHLCVBar | None] = []
    htf_idx = 0
    latest_closed: OHLCVBar | None = None

    for ltf in ltf_bars:
        while (
            htf_idx < len(sorted_htf)
            and sorted_htf[htf_idx].close_timestamp_ms <= ltf.close_timestamp_ms
        ):
            latest_closed = sorted_htf[htf_idx]
            htf_idx += 1
        aligned.append(latest_closed)

    return tuple(aligned)


def merge_mark_price_into_bars(
    market_bars: Sequence[OHLCVBar],
    mark_bars: Sequence[OHLCVBar],
) -> tuple[OHLCVBar, ...]:
    """Attach mark-price OHLC values matching each market candle's `timestamp_ms`."""
    mark_by_ts = {b.timestamp_ms: b for b in mark_bars}
    merged: list[OHLCVBar] = []
    for bar in market_bars:
        mb = mark_by_ts.get(bar.timestamp_ms)
        if mb is None:
            merged.append(bar)
        else:
            merged.append(
                OHLCVBar(
                    timestamp_ms=bar.timestamp_ms,
                    close_timestamp_ms=bar.close_timestamp_ms,
                    open=bar.open,
                    high=bar.high,
                    low=bar.low,
                    close=bar.close,
                    volume=bar.volume,
                    mark_open=mb.open,
                    mark_high=mb.high,
                    mark_low=mb.low,
                    mark_close=mb.close,
                )
            )
    return tuple(merged)
