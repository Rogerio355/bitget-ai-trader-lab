"""Public Bitget market data ingestion, UTC 2H aggregation, MTF alignment, cache, and quality."""

from bitget_lab.data.aggregation import (
    ONE_HOUR_MS,
    TWO_HOURS_MS,
    AggregationReport,
    aggregate_1h_to_2h,
    align_htf_to_ltf,
    merge_mark_price_into_bars,
)
from bitget_lab.data.bitget_client import (
    BITGET_NATIVE_GRANULARITIES,
    BitgetPublicAPIError,
    BitgetPublicClient,
    parse_contract_spec,
)
from bitget_lab.data.cache import MarketDataCache
from bitget_lab.data.quality import (
    TIMEFRAME_MINUTES,
    DataGap,
    DataQualityReport,
    normalize_and_validate_candles,
    timeframe_to_ms,
)

__all__ = [
    "AggregationReport",
    "BITGET_NATIVE_GRANULARITIES",
    "BitgetPublicAPIError",
    "BitgetPublicClient",
    "DataGap",
    "DataQualityReport",
    "MarketDataCache",
    "ONE_HOUR_MS",
    "TIMEFRAME_MINUTES",
    "TWO_HOURS_MS",
    "aggregate_1h_to_2h",
    "align_htf_to_ltf",
    "merge_mark_price_into_bars",
    "normalize_and_validate_candles",
    "parse_contract_spec",
    "timeframe_to_ms",
]
