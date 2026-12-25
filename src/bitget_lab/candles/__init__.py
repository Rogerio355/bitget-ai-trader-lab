"""Quantitative OHLC candlestick & price action patterns C01–C51 (strictly causal)."""

from bitget_lab.candles.detector import (
    CANDLE_PATTERN_DETECTORS,
    PatternDetectorFn,
    detect_all_patterns,
    detect_pattern,
)
from bitget_lab.candles.two_candle import (
    detect_c24_defense_of_low_long,
    detect_c25_defense_of_high_short,
)
from bitget_lab.candles.types import (
    C24_IDENTITY_NOTE,
    C25_IDENTITY_NOTE,
    SFP_PROXY_NOTE,
    WYCKOFF_PROXY_NOTE,
    CandleMetrics,
    CandlePatternConfig,
    PatternSignal,
    PendingOrderOutcome,
    causal_confirmed_pivot_highs,
    causal_confirmed_pivot_lows,
    compute_bar_metrics,
    evaluate_pending_trigger,
    is_valid_ohlc,
)

__all__ = [
    "C24_IDENTITY_NOTE",
    "C25_IDENTITY_NOTE",
    "CANDLE_PATTERN_DETECTORS",
    "CandleMetrics",
    "CandlePatternConfig",
    "PatternDetectorFn",
    "PatternSignal",
    "PendingOrderOutcome",
    "SFP_PROXY_NOTE",
    "WYCKOFF_PROXY_NOTE",
    "causal_confirmed_pivot_highs",
    "causal_confirmed_pivot_lows",
    "compute_bar_metrics",
    "detect_all_patterns",
    "detect_c24_defense_of_low_long",
    "detect_c25_defense_of_high_short",
    "detect_pattern",
    "evaluate_pending_trigger",
    "is_valid_ohlc",
]
