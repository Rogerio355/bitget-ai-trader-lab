"""Deterministic mocked unit tests for Bitget public client, 2H aggregation, MTF, and cache."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bitget_lab.data import (
    ONE_HOUR_MS,
    TWO_HOURS_MS,
    BitgetPublicAPIError,
    BitgetPublicClient,
    MarketDataCache,
    aggregate_1h_to_2h,
    align_htf_to_ltf,
    merge_mark_price_into_bars,
    normalize_and_validate_candles,
)
from bitget_lab.engine.types import FundingEvent, OHLCVBar

# Exact even UTC hour boundary: 2026-01-01T00:00:00Z
BASE_UTC_MS = 1_767_225_600_000


def _h1_bar(
    hour_offset: int,
    o: float,
    h: float,
    lo: float,
    c: float,
    v: float = 100.0,
    *,
    mark_offset: float | None = None,
) -> OHLCVBar:
    ts = BASE_UTC_MS + hour_offset * ONE_HOUR_MS
    return OHLCVBar(
        timestamp_ms=ts,
        close_timestamp_ms=ts + ONE_HOUR_MS,
        open=o,
        high=h,
        low=lo,
        close=c,
        volume=v,
        mark_open=(o + mark_offset) if mark_offset is not None else None,
        mark_high=(h + mark_offset) if mark_offset is not None else None,
        mark_low=(lo + mark_offset) if mark_offset is not None else None,
        mark_close=(c + mark_offset) if mark_offset is not None else None,
    )


def test_quality_report_detects_duplicates_gaps_zero_volume_and_invalid_ohlc() -> None:
    raw = [
        {
            "timestamp_ms": BASE_UTC_MS,
            "open": 100.0,
            "high": 102.0,
            "low": 99.0,
            "close": 101.0,
            "volume": 50.0,
        },
        # Duplicate timestamp (latest occurrence kept)
        {
            "timestamp_ms": BASE_UTC_MS,
            "open": 100.0,
            "high": 103.0,
            "low": 99.0,
            "close": 102.0,
            "volume": 0.0,
        },
        # Invalid OHLC (high < close)
        {
            "timestamp_ms": BASE_UTC_MS + ONE_HOUR_MS,
            "open": 100.0,
            "high": 100.5,
            "low": 99.0,
            "close": 102.0,
            "volume": 10.0,
        },
        # Gap of 2 missing hours (hours 1 and 2 missing -> next valid is hour 3)
        {
            "timestamp_ms": BASE_UTC_MS + 3 * ONE_HOUR_MS,
            "open": 102.0,
            "high": 104.0,
            "low": 101.0,
            "close": 103.0,
            "volume": 25.0,
        },
    ]

    bars, report = normalize_and_validate_candles(raw, symbol="SOLUSDT", timeframe="1H")

    assert len(bars) == 2
    assert bars[0].close == pytest.approx(102.0)  # Latest duplicate retained
    assert report.is_clean is False
    assert report.raw_count == 4
    assert report.valid_count == 2
    assert report.duplicate_count == 1
    assert report.invalid_ohlc_count == 1
    assert report.zero_volume_count == 1
    assert report.missing_bars_total == 2
    assert len(report.gaps) == 1
    assert report.gaps[0].expected_start_ms == BASE_UTC_MS + ONE_HOUR_MS
    assert report.gaps[0].actual_next_ms == BASE_UTC_MS + 3 * ONE_HOUR_MS


def test_aggregate_1h_to_2h_discards_incomplete_gapped_and_misaligned_windows() -> None:
    misaligned = OHLCVBar(
        timestamp_ms=BASE_UTC_MS + 30 * 60_000,  # Not aligned to UTC hour!
        close_timestamp_ms=BASE_UTC_MS + 90 * 60_000,
        open=10.0,
        high=11.0,
        low=9.0,
        close=10.5,
        volume=5.0,
    )
    bars_1h = [
        # Complete pair [00:00, 02:00)
        _h1_bar(0, 100.0, 104.0, 99.0, 102.0, 50.0, mark_offset=0.5),
        _h1_bar(1, 102.0, 106.0, 101.0, 105.0, 70.0, mark_offset=0.5),
        # Gapped window [02:00, 04:00) — only 02:00 present, 03:00 missing!
        _h1_bar(2, 105.0, 107.0, 104.0, 106.0, 40.0),
        # Complete pair [04:00, 06:00)
        _h1_bar(4, 106.0, 110.0, 103.0, 108.0, 60.0),
        _h1_bar(5, 108.0, 109.0, 102.0, 104.0, 80.0),
        # Trailing incomplete single candle [06:00, 07:00)
        _h1_bar(6, 104.0, 105.0, 103.0, 104.5, 20.0),
        misaligned,
    ]

    bars_2h, report = aggregate_1h_to_2h(bars_1h)

    assert len(bars_2h) == 2
    assert report.input_1h_bars == 7
    assert report.output_2h_bars == 2
    assert report.discarded_incomplete_windows == 2  # [02:00,04:00) and [06:00,08:00)
    assert report.discarded_misaligned_bars == 1

    # Verify OHLCV and mark-price aggregation of first 2H bar
    b0 = bars_2h[0]
    assert b0.timestamp_ms == BASE_UTC_MS
    assert b0.close_timestamp_ms == BASE_UTC_MS + TWO_HOURS_MS
    assert b0.open == pytest.approx(100.0)
    assert b0.high == pytest.approx(106.0)
    assert b0.low == pytest.approx(99.0)
    assert b0.close == pytest.approx(105.0)
    assert b0.volume == pytest.approx(120.0)
    assert b0.mark_open == pytest.approx(100.5)
    assert b0.mark_high == pytest.approx(106.5)
    assert b0.mark_low == pytest.approx(99.5)
    assert b0.mark_close == pytest.approx(105.5)


def test_align_htf_to_ltf_is_strictly_causal_no_lookahead() -> None:
    # LTF = 1H bars (0..5), HTF = 2H bars ([0,2), [2,4), [4,6))
    ltf_bars = [_h1_bar(i, 100.0 + i, 102.0 + i, 99.0 + i, 101.0 + i) for i in range(6)]
    htf_bars, _ = aggregate_1h_to_2h(ltf_bars)

    aligned = align_htf_to_ltf(ltf_bars, htf_bars)
    assert len(aligned) == 6
    # Bar 0 (00:00..01:00): HTF [00:00,02:00) is STILL FORMING -> must be None!
    assert aligned[0] is None
    # Bar 1 (01:00..02:00): HTF [00:00,02:00) just closed -> visible!
    assert aligned[1] is not None and aligned[1].timestamp_ms == BASE_UTC_MS
    # Bar 2 (02:00..03:00): HTF [02:00,04:00) still forming -> stays on [00:00,02:00)!
    assert aligned[2] is not None and aligned[2].timestamp_ms == BASE_UTC_MS
    # Bar 3 (03:00..04:00): HTF [02:00,04:00) closed -> visible!
    assert aligned[3] is not None and aligned[3].timestamp_ms == BASE_UTC_MS + 2 * ONE_HOUR_MS
    # Bar 4: stays on [02:00,04:00); Bar 5: switches to [04:00,06:00)
    assert aligned[4] is not None and aligned[4].timestamp_ms == BASE_UTC_MS + 2 * ONE_HOUR_MS
    assert aligned[5] is not None and aligned[5].timestamp_ms == BASE_UTC_MS + 4 * ONE_HOUR_MS

    # Truncating future LTF/HTF bars must not alter past aligned entries
    aligned_trunc = align_htf_to_ltf(ltf_bars[:4], htf_bars[:2])
    assert aligned[:4] == aligned_trunc


def test_bitget_public_client_pagination_backoff_funding_contracts_and_cache(
    tmp_path: Path,
) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []
    sleeps: list[float] = []
    candle_call_count = 0

    def mock_http_get(url: str, params: dict[str, Any]) -> dict[str, Any]:
        nonlocal candle_call_count
        calls.append((url, params))

        if url.endswith("/history-candles"):
            candle_call_count += 1
            if candle_call_count == 1:
                # Simulate transient rate limit -> triggers backoff retry!
                return {"code": "42900", "msg": "Too many requests", "data": []}
            if candle_call_count == 2:
                # Page 1 (newest 2 bars, matches page_limit=2 so client paginates further back)
                return {
                    "code": "00000",
                    "data": [
                        [str(BASE_UTC_MS + 3 * ONE_HOUR_MS), "103", "105", "102", "104", "30"],
                        [str(BASE_UTC_MS + 2 * ONE_HOUR_MS), "102", "104", "101", "103", "20"],
                    ],
                }
            # Page 2 (oldest 2 bars)
            return {
                "code": "00000",
                "data": [
                    [str(BASE_UTC_MS + 1 * ONE_HOUR_MS), "101", "103", "100", "102", "15"],
                    [str(BASE_UTC_MS + 0 * ONE_HOUR_MS), "100", "102", "99", "101", "10"],
                ],
            }

        if url.endswith("/history-mark-candles"):
            return {
                "code": "00000",
                "data": [
                    [str(BASE_UTC_MS + 0 * ONE_HOUR_MS), "100.1", "102.1", "99.1", "101.1", "0"],
                    [str(BASE_UTC_MS + 1 * ONE_HOUR_MS), "101.1", "103.1", "100.1", "102.1", "0"],
                ],
            }

        if url.endswith("/history-fund-rate"):
            return {
                "code": "00000",
                "data": [
                    {
                        "fundingTime": str(BASE_UTC_MS + 2 * ONE_HOUR_MS),
                        "fundingRate": "0.0001",
                        "markPrice": "102.5",
                    }
                ],
            }

        if url.endswith("/contracts"):
            return {
                "code": "00000",
                "data": [
                    {
                        "symbol": "SOLUSDT",
                        "pricePlace": "2",
                        "priceEndStep": "1",
                        "sizeMultiplier": "0.1",
                        "minTradeNum": "0.1",
                        "minTradeUSDT": "5",
                        "maxLever": "20",
                        "makerFeeRate": "0.0002",
                        "takerFeeRate": "0.0006",
                        "keepMarginRate": "0.005",
                    }
                ],
            }

        raise AssertionError(f"Unexpected URL: {url}")

    cache = MarketDataCache(tmp_path / "data_cache")
    client = BitgetPublicClient(
        http_get=mock_http_get,
        sleep_fn=sleeps.append,
        max_retries=2,
        backoff_base_seconds=0.25,
        page_limit=2,
        request_interval_seconds=0.0,
        cache=cache,
    )

    end_ms = BASE_UTC_MS + 4 * ONE_HOUR_MS
    bars_1h, report_1h = client.fetch_candles(
        symbol="SOLUSDT",
        timeframe="1H",
        start_ms=BASE_UTC_MS,
        end_ms=end_ms,
    )
    assert len(bars_1h) == 4
    assert report_1h.is_clean is True
    assert sleeps == [0.25]  # Backoff occurred once on 42900

    # Second fetch hits local cache -> zero extra HTTP calls!
    calls_before = len(calls)
    bars_cached, _ = client.fetch_candles(
        symbol="SOLUSDT",
        timeframe="1H",
        start_ms=BASE_UTC_MS,
        end_ms=end_ms,
    )
    assert len(calls) == calls_before
    assert bars_cached == bars_1h

    # Fetching 2H reuses cached 1H bars and aggregates deterministically
    bars_2h, report_2h = client.fetch_candles(
        symbol="SOLUSDT",
        timeframe="2H",
        start_ms=BASE_UTC_MS,
        end_ms=end_ms,
    )
    assert len(bars_2h) == 2
    assert report_2h.is_clean is True
    assert len(calls) == calls_before  # No extra network call needed!

    # Mark candles merge
    mark_bars, _ = client.fetch_candles(
        symbol="SOLUSDT",
        timeframe="1H",
        start_ms=BASE_UTC_MS,
        end_ms=end_ms,
        is_mark_price=True,
    )
    merged = merge_mark_price_into_bars(bars_1h, mark_bars)
    assert merged[0].mark_open == pytest.approx(100.1)
    assert merged[2].mark_open is None

    # Funding & contracts
    funding = client.fetch_funding_history(symbol="SOLUSDT", start_ms=BASE_UTC_MS, end_ms=end_ms)
    assert funding == (
        FundingEvent(timestamp_ms=BASE_UTC_MS + 2 * ONE_HOUR_MS, rate=0.0001, mark_price=102.5),
    )

    contracts = client.fetch_contracts()
    assert len(contracts) == 1
    assert contracts[0].symbol == "SOLUSDT"
    assert contracts[0].tick_size == pytest.approx(0.01)
    assert contracts[0].lot_size == pytest.approx(0.1)


def test_cache_integrity_and_api_error_handling(tmp_path: Path) -> None:
    cache = MarketDataCache(tmp_path / "cache")
    bar = _h1_bar(0, 10.0, 12.0, 9.0, 11.0)
    path, _ = cache.save_candles(
        symbol="BTCUSDT",
        timeframe="1H",
        kind="market",
        start_ms=BASE_UTC_MS,
        end_ms=BASE_UTC_MS + ONE_HOUR_MS,
        bars=[bar],
    )
    # Tampering with cached JSON must fail SHA-256 verification
    path.write_text(path.read_text(encoding="utf-8").replace("11.0", "99.0"), encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        cache.load_candles(
            symbol="BTCUSDT",
            timeframe="1H",
            kind="market",
            start_ms=BASE_UTC_MS,
            end_ms=BASE_UTC_MS + ONE_HOUR_MS,
        )

    # Non-retryable Bitget API error raises BitgetPublicAPIError immediately
    client = BitgetPublicClient(
        http_get=lambda _u, _p: {"code": "40001", "msg": "bad symbol", "data": []},
        sleep_fn=lambda _s: None,
    )
    with pytest.raises(BitgetPublicAPIError, match="40001"):
        client.fetch_contracts(use_cache=False)
