"""Read-only public Bitget USDT-M Futures market data client (zero API keys)."""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Mapping
from typing import Any

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.data.aggregation import aggregate_1h_to_2h
from bitget_lab.data.cache import MarketDataCache
from bitget_lab.data.quality import (
    DataQualityReport,
    normalize_and_validate_candles,
    timeframe_to_ms,
)
from bitget_lab.engine.types import FundingEvent, OHLCVBar
from bitget_lab.risk.contracts import ContractSpec

BITGET_BASE_URL = "https://api.bitget.com"
BITGET_PRODUCT_TYPE = "USDT-FUTURES"

# Public read-only endpoints only — never private/trading endpoints.
CANDLES_ENDPOINT = "/api/v2/mix/market/history-candles"
MARK_CANDLES_ENDPOINT = "/api/v2/mix/market/history-mark-candles"
FUNDING_HISTORY_ENDPOINT = "/api/v2/mix/market/history-fund-rate"
CONTRACTS_ENDPOINT = "/api/v2/mix/market/contracts"

# Native Bitget granularities (2H is intentionally aggregated from closed 1H candles).
BITGET_NATIVE_GRANULARITIES: dict[str, str] = {
    "1m": "1m",
    "3m": "3m",
    "5m": "5m",
    "15m": "15m",
    "30m": "30m",
    "1H": "1H",
    "4H": "4H",
    "6H": "6H",
    "12H": "12H",
    "1D": "1D",
}

HttpGetFn = Callable[[str, dict[str, Any]], dict[str, Any]]
SleepFn = Callable[[float], None]


class BitgetPublicAPIError(RuntimeError):
    """Raised when a public Bitget API response signals an error or exhausts retries."""


def _default_http_get(url: str, params: dict[str, Any]) -> dict[str, Any]:
    import httpx

    with httpx.Client(timeout=15.0) as client:
        response = client.get(url, params=params)
        if response.status_code == 429:
            return {"code": "42900", "msg": "rate_limited", "data": []}
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise BitgetPublicAPIError(f"Unexpected non-object JSON payload from {url}.")
        return payload


class BitgetPublicClient:
    """Read-only public market data client for Bitget USDT-M perpetual futures.

    Safety invariants:
    - Never accepts, stores, or transmits API keys/secrets.
    - Refuses to initialize if `LIVE_TRADING_ENABLED` is True.
    - Uses public read-only endpoints only, with pagination and exponential backoff.
    """

    def __init__(
        self,
        *,
        base_url: str = BITGET_BASE_URL,
        product_type: str = BITGET_PRODUCT_TYPE,
        http_get: HttpGetFn | None = None,
        sleep_fn: SleepFn = time.sleep,
        max_retries: int = 3,
        backoff_base_seconds: float = 0.5,
        page_limit: int = 200,
        cache: MarketDataCache | None = None,
        request_interval_seconds: float = 0.12,
    ) -> None:
        if LIVE_TRADING_ENABLED:
            raise RuntimeError("Live trading is permanently disabled in bitget-ai-trader-lab.")
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0.")
        if page_limit < 1:
            raise ValueError("page_limit must be >= 1.")

        self.base_url = base_url.rstrip("/")
        self.product_type = product_type
        self._http_get: HttpGetFn = http_get or _default_http_get
        self._sleep = sleep_fn
        self.max_retries = max_retries
        self.backoff_base_seconds = backoff_base_seconds
        self.page_limit = page_limit
        self.cache = cache
        self.request_interval_seconds = request_interval_seconds

    def _get_with_retry(self, endpoint: str, params: dict[str, Any]) -> Any:
        url = f"{self.base_url}{endpoint}"
        last_error: str | None = None

        for attempt in range(self.max_retries + 1):
            payload = self._http_get(url, dict(params))
            code = str(payload.get("code", ""))
            if code == "00000":
                return payload.get("data", [])

            msg = str(payload.get("msg", "unknown error"))
            last_error = f"Bitget code={code}, msg={msg}"
            is_retryable = code in ("42900", "40014") or "rate" in msg.lower()
            if is_retryable and attempt < self.max_retries:
                delay = self.backoff_base_seconds * (2**attempt)
                self._sleep(delay)
                continue
            break

        raise BitgetPublicAPIError(f"Failed GET {endpoint}: {last_error}")

    def fetch_candles(
        self,
        *,
        symbol: str,
        timeframe: str,
        start_ms: int,
        end_ms: int,
        is_mark_price: bool = False,
        use_cache: bool = True,
    ) -> tuple[tuple[OHLCVBar, ...], DataQualityReport]:
        """Fetch paginated public candles normalized to UTC with quality audit report.

        When `timeframe == '2H'`, automatically fetches closed native `1H` candles and
        aggregates them deterministically into UTC-aligned `2H` bars.
        """
        if end_ms <= start_ms:
            raise ValueError(f"end_ms ({end_ms}) must be > start_ms ({start_ms}).")

        kind = "mark" if is_mark_price else "market"
        if use_cache and self.cache is not None:
            cached = self.cache.load_candles(
                symbol=symbol,
                timeframe=timeframe,
                kind=kind,
                start_ms=start_ms,
                end_ms=end_ms,
            )
            if cached is not None:
                raw_rows = [
                    {
                        "timestamp_ms": b.timestamp_ms,
                        "open": b.open,
                        "high": b.high,
                        "low": b.low,
                        "close": b.close,
                        "volume": b.volume,
                    }
                    for b in cached
                ]
                return normalize_and_validate_candles(raw_rows, symbol=symbol, timeframe=timeframe)

        if timeframe == "2H":
            bars_1h, _ = self.fetch_candles(
                symbol=symbol,
                timeframe="1H",
                start_ms=start_ms,
                end_ms=end_ms,
                is_mark_price=is_mark_price,
                use_cache=use_cache,
            )
            bars_2h, _ = aggregate_1h_to_2h(bars_1h)
            raw_2h = [
                {
                    "timestamp_ms": b.timestamp_ms,
                    "open": b.open,
                    "high": b.high,
                    "low": b.low,
                    "close": b.close,
                    "volume": b.volume,
                }
                for b in bars_2h
            ]
            norm_2h, report_2h = normalize_and_validate_candles(
                raw_2h, symbol=symbol, timeframe="2H"
            )
            if self.cache is not None:
                self.cache.save_candles(
                    symbol=symbol,
                    timeframe="2H",
                    kind=kind,
                    start_ms=start_ms,
                    end_ms=end_ms,
                    bars=norm_2h,
                )
            return norm_2h, report_2h

        if timeframe not in BITGET_NATIVE_GRANULARITIES:
            raise ValueError(f"Unsupported Bitget native granularity: {timeframe!r}.")

        endpoint = MARK_CANDLES_ENDPOINT if is_mark_price else CANDLES_ENDPOINT
        step_ms = timeframe_to_ms(timeframe)
        raw_collected: list[dict[str, Any]] = []
        # Forward window chunking: each request spans at most `page_limit` bars, so the
        # [startTime, endTime] range is always small (Bitget rejects wide ranges with HTTP 400)
        # and the result is independent of the API's row ordering.
        chunk_ms = step_ms * self.page_limit
        chunk_start = start_ms
        while chunk_start < end_ms:
            chunk_end = min(chunk_start + chunk_ms - 1, end_ms - 1)
            params = {
                "symbol": symbol.upper(),
                "productType": self.product_type,
                "granularity": BITGET_NATIVE_GRANULARITIES[timeframe],
                "startTime": str(chunk_start),
                "endTime": str(chunk_end),
                "limit": str(self.page_limit),
            }
            page = self._get_with_retry(endpoint, params)
            for row in page or []:
                try:
                    ts = int(row[0])
                    parsed = {
                        "timestamp_ms": ts,
                        "open": float(row[1]),
                        "high": float(row[2]),
                        "low": float(row[3]),
                        "close": float(row[4]),
                        "volume": float(row[5]) if len(row) > 5 else 0.0,
                    }
                except (IndexError, TypeError, ValueError):
                    raw_collected.append({"timestamp_ms": -1})
                    continue
                if start_ms <= ts < end_ms:
                    raw_collected.append(parsed)
            chunk_start += chunk_ms
            if self.request_interval_seconds > 0:
                self._sleep(self.request_interval_seconds)

        bars, report = normalize_and_validate_candles(
            raw_collected, symbol=symbol.upper(), timeframe=timeframe
        )
        if self.cache is not None:
            self.cache.save_candles(
                symbol=symbol,
                timeframe=timeframe,
                kind=kind,
                start_ms=start_ms,
                end_ms=end_ms,
                bars=bars,
            )
        return bars, report

    def fetch_funding_history(
        self,
        *,
        symbol: str,
        start_ms: int,
        end_ms: int,
        use_cache: bool = True,
    ) -> tuple[FundingEvent, ...]:
        """Fetch paginated historical funding rate settlements normalized to UTC."""
        if end_ms <= start_ms:
            raise ValueError(f"end_ms ({end_ms}) must be > start_ms ({start_ms}).")

        if use_cache and self.cache is not None:
            cached = self.cache.load_funding(symbol=symbol, start_ms=start_ms, end_ms=end_ms)
            if cached is not None:
                return cached

        events_by_ts: dict[int, FundingEvent] = {}
        page_no = 1
        page_size = min(100, self.page_limit)

        while True:
            params = {
                "symbol": symbol.upper(),
                "productType": self.product_type,
                "pageSize": str(page_size),
                "pageNo": str(page_no),
            }
            page = self._get_with_retry(FUNDING_HISTORY_ENDPOINT, params)
            if not page:
                break

            reached_older = False
            for row in page:
                ts = int(row["fundingTime"])
                rate = float(row["fundingRate"])
                mark_raw = row.get("markPrice")
                mark_px = float(mark_raw) if mark_raw not in (None, "") else None
                if ts < start_ms:
                    reached_older = True
                    continue
                if start_ms <= ts < end_ms and math.isfinite(rate):
                    events_by_ts[ts] = FundingEvent(
                        timestamp_ms=ts,
                        rate=rate,
                        mark_price=mark_px,
                    )

            if len(page) < page_size or reached_older:
                break
            page_no += 1

        events = tuple(events_by_ts[ts] for ts in sorted(events_by_ts))
        if self.cache is not None:
            self.cache.save_funding(symbol=symbol, start_ms=start_ms, end_ms=end_ms, events=events)
        return events

    def fetch_contracts(
        self,
        *,
        use_cache: bool = True,
    ) -> tuple[ContractSpec, ...]:
        """Fetch and normalize USDT-M perpetual contract specs into `ContractSpec` models."""
        if use_cache and self.cache is not None:
            cached = self.cache.load_contracts(product_type=self.product_type)
            if cached is not None:
                return cached

        raw_list = self._get_with_retry(
            CONTRACTS_ENDPOINT,
            {"productType": self.product_type},
        )
        contracts = tuple(parse_contract_spec(row) for row in raw_list)
        if self.cache is not None:
            self.cache.save_contracts(contracts=contracts, product_type=self.product_type)
        return contracts


def parse_contract_spec(row: Mapping[str, Any]) -> ContractSpec:
    """Convert a raw Bitget v2 contract JSON object into a validated `ContractSpec`."""
    price_place = int(row.get("pricePlace", 2))
    price_end_step = float(row.get("priceEndStep", 1))
    tick_size = float(price_end_step * (10.0 ** (-price_place)))

    lot_size = float(row.get("sizeMultiplier", row.get("lotSize", 0.001)))
    min_qty = max(lot_size, float(row.get("minTradeNum", lot_size)))
    min_notional = float(row.get("minTradeUSDT", 5.0))
    max_leverage = float(row.get("maxLever", 50.0))
    maker_fee = float(row.get("makerFeeRate", 0.0002))
    taker_fee = float(row.get("takerFeeRate", 0.0006))
    mmr = float(row.get("keepMarginRate", 0.005))

    return ContractSpec(
        symbol=str(row["symbol"]).upper(),
        tick_size=tick_size,
        lot_size=lot_size,
        min_qty=min_qty,
        min_notional_usdt=min_notional,
        max_leverage=max_leverage,
        maintenance_margin_rate=mmr,
        maker_fee_rate=maker_fee,
        taker_fee_rate=taker_fee,
    )
