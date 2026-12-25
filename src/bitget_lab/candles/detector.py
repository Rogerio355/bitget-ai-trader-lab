"""Unified registry and dispatcher for all 51 candlestick & price action patterns (C01–C51)."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from bitget_lab.candles.multi_candle import (
    detect_c32_morning_star,
    detect_c33_evening_star,
    detect_c34_three_white_soldiers,
    detect_c35_three_black_crows,
    detect_c36_three_inside_up,
    detect_c37_three_inside_down,
    detect_c38_three_outside_up,
    detect_c39_three_outside_down,
    detect_c40_rising_three_methods,
    detect_c41_falling_three_methods,
    detect_c42_nr4_breakout,
    detect_c43_nr7_breakout,
    detect_c44_fakey_bullish,
    detect_c45_fakey_bearish,
    detect_c46_bullish_sfp,
    detect_c47_bearish_sfp,
    detect_c48_wyckoff_spring,
    detect_c49_wyckoff_upthrust,
    detect_c50_bull_flag_breakout,
    detect_c51_bear_flag_breakdown,
)
from bitget_lab.candles.single_candle import (
    detect_c01_hammer,
    detect_c02_shooting_star,
    detect_c03_inverted_hammer,
    detect_c04_hanging_man,
    detect_c05_dragonfly_doji,
    detect_c06_gravestone_doji,
    detect_c07_long_legged_doji,
    detect_c08_bullish_marubozu,
    detect_c09_bearish_marubozu,
    detect_c10_bullish_pin_bar,
    detect_c11_bearish_pin_bar,
)
from bitget_lab.candles.two_candle import (
    detect_c12_bullish_engulfing,
    detect_c13_bearish_engulfing,
    detect_c14_bullish_harami,
    detect_c15_bearish_harami,
    detect_c16_piercing_line,
    detect_c17_dark_cloud_cover,
    detect_c18_tweezer_bottom,
    detect_c19_tweezer_top,
    detect_c20_inside_bar_long,
    detect_c21_inside_bar_short,
    detect_c22_outside_bar_bullish,
    detect_c23_outside_bar_bearish,
    detect_c24_defense_of_low_long,
    detect_c25_defense_of_high_short,
    detect_c26_bullish_two_bar_reversal,
    detect_c27_bearish_two_bar_reversal,
    detect_c28_bullish_railroad_tracks,
    detect_c29_bearish_railroad_tracks,
    detect_c30_bullish_kicker,
    detect_c31_bearish_kicker,
)
from bitget_lab.candles.types import CandlePatternConfig, PatternSignal

PatternDetectorFn = Callable[
    [
        Sequence[float],
        Sequence[float],
        Sequence[float],
        Sequence[float],
        CandlePatternConfig | None,
    ],
    list[PatternSignal],
]

CANDLE_PATTERN_DETECTORS: dict[str, PatternDetectorFn] = {
    "C01": detect_c01_hammer,
    "C02": detect_c02_shooting_star,
    "C03": detect_c03_inverted_hammer,
    "C04": detect_c04_hanging_man,
    "C05": detect_c05_dragonfly_doji,
    "C06": detect_c06_gravestone_doji,
    "C07": detect_c07_long_legged_doji,
    "C08": detect_c08_bullish_marubozu,
    "C09": detect_c09_bearish_marubozu,
    "C10": detect_c10_bullish_pin_bar,
    "C11": detect_c11_bearish_pin_bar,
    "C12": detect_c12_bullish_engulfing,
    "C13": detect_c13_bearish_engulfing,
    "C14": detect_c14_bullish_harami,
    "C15": detect_c15_bearish_harami,
    "C16": detect_c16_piercing_line,
    "C17": detect_c17_dark_cloud_cover,
    "C18": detect_c18_tweezer_bottom,
    "C19": detect_c19_tweezer_top,
    "C20": detect_c20_inside_bar_long,
    "C21": detect_c21_inside_bar_short,
    "C22": detect_c22_outside_bar_bullish,
    "C23": detect_c23_outside_bar_bearish,
    "C24": detect_c24_defense_of_low_long,
    "C25": detect_c25_defense_of_high_short,
    "C26": detect_c26_bullish_two_bar_reversal,
    "C27": detect_c27_bearish_two_bar_reversal,
    "C28": detect_c28_bullish_railroad_tracks,
    "C29": detect_c29_bearish_railroad_tracks,
    "C30": detect_c30_bullish_kicker,
    "C31": detect_c31_bearish_kicker,
    "C32": detect_c32_morning_star,
    "C33": detect_c33_evening_star,
    "C34": detect_c34_three_white_soldiers,
    "C35": detect_c35_three_black_crows,
    "C36": detect_c36_three_inside_up,
    "C37": detect_c37_three_inside_down,
    "C38": detect_c38_three_outside_up,
    "C39": detect_c39_three_outside_down,
    "C40": detect_c40_rising_three_methods,
    "C41": detect_c41_falling_three_methods,
    "C42": detect_c42_nr4_breakout,
    "C43": detect_c43_nr7_breakout,
    "C44": detect_c44_fakey_bullish,
    "C45": detect_c45_fakey_bearish,
    "C46": detect_c46_bullish_sfp,
    "C47": detect_c47_bearish_sfp,
    "C48": detect_c48_wyckoff_spring,
    "C49": detect_c49_wyckoff_upthrust,
    "C50": detect_c50_bull_flag_breakout,
    "C51": detect_c51_bear_flag_breakdown,
}


def detect_pattern(
    pattern_id: str,
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> list[PatternSignal]:
    """Run a single quantitative candlestick pattern detector by ID ('C01'..'C51')."""
    if pattern_id not in CANDLE_PATTERN_DETECTORS:
        raise KeyError(f"Unknown candlestick pattern ID '{pattern_id}'. Expected C01–C51.")
    return CANDLE_PATTERN_DETECTORS[pattern_id](opens, highs, lows, closes, cfg)


def detect_all_patterns(
    opens: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    cfg: CandlePatternConfig | None = None,
) -> dict[str, list[PatternSignal]]:
    """Run all 51 candlestick pattern detectors (C01–C51) and return signals keyed by ID."""
    return {
        pid: fn(opens, highs, lows, closes, cfg)
        for pid, fn in CANDLE_PATTERN_DETECTORS.items()
    }
