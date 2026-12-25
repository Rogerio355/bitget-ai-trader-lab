"""Deterministic unit tests for C01–C51 candlestick patterns, C24/C25 rules, and causality."""

from __future__ import annotations

import math

import pytest

from bitget_lab.candles import (
    CANDLE_PATTERN_DETECTORS,
    SFP_PROXY_NOTE,
    WYCKOFF_PROXY_NOTE,
    CandlePatternConfig,
    causal_confirmed_pivot_highs,
    causal_confirmed_pivot_lows,
    compute_bar_metrics,
    detect_all_patterns,
    detect_pattern,
    evaluate_pending_trigger,
)
from bitget_lab.catalog import StrategyRegistry


def _unpack(
    bars: list[tuple[float, float, float, float]],
) -> tuple[list[float], list[float], list[float], list[float]]:
    opens = [b[0] for b in bars]
    highs = [b[1] for b in bars]
    lows = [b[2] for b in bars]
    closes = [b[3] for b in bars]
    return opens, highs, lows, closes


def test_all_51_candlestick_ids_match_strategy_registry_exactly() -> None:
    registry = StrategyRegistry.from_json_file()
    expected_ids = {s.id for s in registry.list_candlestick()}
    assert len(expected_ids) == 51
    assert set(CANDLE_PATTERN_DETECTORS.keys()) == expected_ids

    with pytest.raises(KeyError, match="Unknown candlestick pattern ID"):
        detect_pattern("C99", [1.0], [2.0], [0.5], [1.5])


def test_zero_range_and_invalid_ohlc_are_safely_ignored() -> None:
    assert compute_bar_metrics(10.0, 10.0, 10.0, 10.0).is_valid is False
    assert compute_bar_metrics(10.0, 9.0, 11.0, 10.0).is_valid is False
    assert compute_bar_metrics(math.nan, 12.0, 8.0, 10.0).is_valid is False

    # Flat zero-range and NaN bars must emit zero signals across all 51 detectors
    bars = [
        (10.0, 10.0, 10.0, 10.0),
        (math.nan, 12.0, 8.0, 10.0),
        (10.0, 9.0, 11.0, 10.0),
        (10.0, 10.0, 10.0, 10.0),
    ]
    o, h, lo, c = _unpack(bars)
    all_sigs = detect_all_patterns(o, h, lo, c, CandlePatternConfig(require_context=False))
    assert all(len(sigs) == 0 for sigs in all_sigs.values())


def test_c24_arming_fill_invalidation_expiration_and_high_a_variant() -> None:
    # Bar 0 (A): bearish open=100, high=102, low=90, close=92
    # Bar 1 (B): bullish open=92, high=99, low=90 (equal low_A!), close=98
    # Note: high_B (99) < high_A (102), so high_a_only is valid here.
    base_ab = [
        (100.0, 102.0, 90.0, 92.0),  # A (bearish)
        (92.0, 99.0, 90.0, 98.0),    # B (bullish, low_B == low_A)
    ]

    # 1. Non-strict defense accepts low_B == low_A; strict defense rejects it
    cfg_default = CandlePatternConfig(
        trigger_buffer_atr=0.0, stop_buffer_atr=0.0, order_expiry_bars=3
    )
    sigs = detect_pattern("C24", *_unpack(base_ab), cfg_default)
    assert len(sigs) == 1
    sig = sigs[0]
    assert sig.pattern_id == "C24"
    assert sig.side == "LONG"
    assert sig.bar_index == 1
    assert sig.armed_after_bar == 1  # Strictly armed ONLY after B closes
    assert sig.trigger_price == pytest.approx(102.0)  # max(high_A, high_B)
    assert sig.invalidation_price == pytest.approx(90.0)
    assert "não classificar como engolfo" in sig.proxy_note.lower()

    cfg_strict = CandlePatternConfig(
        c24_strict_defense=True, trigger_buffer_atr=0.0, stop_buffer_atr=0.0
    )
    assert detect_pattern("C24", *_unpack(base_ab), cfg_strict) == []

    # 2. Fill on subsequent bar (bar 2 breaks above 102 without breaking low 90)
    fill_bars = base_ab + [(98.0, 103.5, 95.0, 103.0)]
    o, h, lo, _ = _unpack(fill_bars)
    outcome_fill = evaluate_pending_trigger(sig, o, h, lo)
    assert outcome_fill.status == "FILLED"
    assert outcome_fill.fill_bar == 2
    assert outcome_fill.fill_price == pytest.approx(102.0)

    # 3. Cancellation when pattern low (90.0) is breached before trigger
    cancel_bars = base_ab + [(95.0, 101.0, 89.5, 91.0), (91.0, 105.0, 91.0, 104.0)]
    o, h, lo, _ = _unpack(cancel_bars)
    outcome_cancel = evaluate_pending_trigger(sig, o, h, lo)
    assert outcome_cancel.status == "CANCELLED_INVALIDATED"
    assert outcome_cancel.cancel_bar == 2

    # 4. Expiration after N=3 bars without breakout or invalidation
    expire_bars = base_ab + [
        (98.0, 101.0, 94.0, 99.0),
        (99.0, 101.5, 95.0, 100.0),
        (100.0, 101.8, 96.0, 100.5),
        (100.5, 106.0, 100.0, 105.0),  # Too late (bar 5 > armed_after_bar + 3)
    ]
    o, h, lo, _ = _unpack(expire_bars)
    outcome_exp = evaluate_pending_trigger(sig, o, h, lo)
    assert outcome_exp.status == "EXPIRED"

    # 5. high_a_only variant: valid when high_B < high_A, REJECTED when high_B >= high_A
    cfg_high_a = CandlePatternConfig(
        c24_trigger_mode="high_a_only", trigger_buffer_atr=0.0, stop_buffer_atr=0.0
    )
    assert len(detect_pattern("C24", *_unpack(base_ab), cfg_high_a)) == 1

    touched_ab = [
        (100.0, 102.0, 90.0, 92.0),  # A
        (92.0, 102.5, 91.0, 101.0),  # B already exceeded high_A=102.0 -> no retroactive trigger!
    ]
    assert detect_pattern("C24", *_unpack(touched_ab), cfg_high_a) == []
    # Default max_high_ab mode still arms above max(high_A, high_B) = 102.5
    sigs_max = detect_pattern("C24", *_unpack(touched_ab), cfg_default)
    assert len(sigs_max) == 1
    assert sigs_max[0].trigger_price == pytest.approx(102.5)


def test_c25_short_mirror_of_c24() -> None:
    # A bullish (open=90, high=102, low=88, close=100)
    # B bearish (open=100, high=101, low=91, close=92) -> high_B < high_A, low_B > low_A
    bars_ab = [
        (90.0, 102.0, 88.0, 100.0),
        (100.0, 101.0, 91.0, 92.0),
    ]
    cfg = CandlePatternConfig(
        c24_strict_defense=True,
        trigger_buffer_atr=0.0,
        stop_buffer_atr=0.0,
        order_expiry_bars=2,
    )
    sigs = detect_pattern("C25", *_unpack(bars_ab), cfg)
    assert len(sigs) == 1
    sig = sigs[0]
    assert sig.side == "SHORT"
    assert sig.trigger_price == pytest.approx(88.0)  # min(low_A, low_B)
    assert sig.invalidation_price == pytest.approx(102.0)

    # low_a_only rejected when B already touched/breached low_A
    cfg_low_a = CandlePatternConfig(
        c25_trigger_mode="low_a_only", trigger_buffer_atr=0.0, stop_buffer_atr=0.0
    )
    assert len(detect_pattern("C25", *_unpack(bars_ab), cfg_low_a)) == 1
    breached_ab = [
        (90.0, 102.0, 88.0, 100.0),
        (100.0, 101.0, 87.5, 92.0),
    ]
    assert detect_pattern("C25", *_unpack(breached_ab), cfg_low_a) == []

    # Fill on bar 2 breakdown below 88.0
    fill_bars = bars_ab + [(92.0, 95.0, 86.0, 87.0)]
    o, h, lo, _ = _unpack(fill_bars)
    outcome = evaluate_pending_trigger(sig, o, h, lo)
    assert outcome.status == "FILLED"
    assert outcome.fill_bar == 2
    assert outcome.fill_price == pytest.approx(88.0)


def test_gap_agnostic_vs_strict_gap_for_piercing_dark_cloud_and_kickers() -> None:
    # Continuous crypto 24/7 Piercing Line (no strict gap below low_A)
    downtrend = [
        (120.0, 121.0, 114.0, 115.0),
        (115.0, 116.0, 109.0, 110.0),
        (110.0, 111.0, 104.0, 105.0),
        (105.0, 106.0, 99.0, 100.0),
        (100.0, 101.0, 94.0, 95.0),
    ]
    piercing_no_gap = downtrend + [
        (95.0, 96.0, 84.0, 85.0),   # A bearish (midpoint=90)
        (85.0, 93.0, 84.5, 92.0),   # B opens at close_A (no gap), closes > 90
    ]
    cfg_agnostic = CandlePatternConfig(gap_mode="gap_agnostic", context_lookback=4)
    cfg_strict = CandlePatternConfig(gap_mode="strict_gap", context_lookback=4)
    assert len(detect_pattern("C16", *_unpack(piercing_no_gap), cfg_agnostic)) == 1
    assert detect_pattern("C16", *_unpack(piercing_no_gap), cfg_strict) == []

    # Bullish Kicker without gap vs with strict gap
    kicker_no_gap = [
        (100.0, 100.5, 89.5, 90.0),  # Strong bearish A
        (90.0, 103.5, 89.8, 103.0),  # Strong bullish B (no gap)
    ]
    assert len(detect_pattern("C30", *_unpack(kicker_no_gap), cfg_agnostic)) == 1
    assert detect_pattern("C30", *_unpack(kicker_no_gap), cfg_strict) == []

    kicker_strict_gap = [
        (100.0, 100.5, 89.5, 90.0),
        (100.5, 111.0, 100.0, 110.5),  # Gaps above open_A
    ]
    assert len(detect_pattern("C30", *_unpack(kicker_strict_gap), cfg_strict)) == 1


def test_sfp_and_wyckoff_are_causal_ohlc_proxies() -> None:
    # Build clear confirmed pivot low at bar 3 (low=90.0), confirmed by bar 6 (right=3),
    # then swept & reclaimed at bar 8 (low=89.0, close=92.0).
    bars = [
        (100.0, 102.0, 98.0, 99.0),
        (99.0, 100.0, 96.0, 97.0),
        (97.0, 98.0, 94.0, 95.0),
        (95.0, 96.0, 90.0, 93.0),   # Pivot low at idx 3 (low=90)
        (93.0, 96.0, 92.0, 95.0),
        (95.0, 98.0, 94.0, 97.0),
        (97.0, 99.0, 95.0, 98.0),   # Pivot 3 becomes confirmed at idx 6
        (98.0, 99.0, 94.0, 95.0),   # idx 7: pivot 3 is now causally visible
        (95.0, 96.0, 89.0, 92.5),   # idx 8: sweeps below 90.0 and closes > 90.0 -> C46!
    ]
    o, h, lo, c = _unpack(bars)
    piv_lows = causal_confirmed_pivot_lows(lo, left=3, right=3)
    # Pivot 3 MUST NOT be visible before idx 7 (must remain NaN on idx 0..6)
    assert all(math.isnan(v) for v in piv_lows[:7])
    assert piv_lows[7] == pytest.approx(90.0)

    cfg = CandlePatternConfig(pivot_left=3, pivot_right=3, wyckoff_range_lookback=6)
    sfp_sigs = detect_pattern("C46", o, h, lo, c, cfg)
    assert len(sfp_sigs) == 1
    assert sfp_sigs[0].bar_index == 8
    assert sfp_sigs[0].proxy_note == SFP_PROXY_NOTE

    wyckoff_sigs = detect_pattern("C48", o, h, lo, c, cfg)
    assert len(wyckoff_sigs) == 1
    assert wyckoff_sigs[0].bar_index == 8
    assert wyckoff_sigs[0].proxy_note == WYCKOFF_PROXY_NOTE

    # Confirm causal pivot highs also have zero look-ahead
    piv_highs = causal_confirmed_pivot_highs(h, left=2, right=2)
    assert all(math.isnan(v) for v in piv_highs[:5])


def test_nr4_nr7_fakey_and_three_soldiers_detection() -> None:
    # NR4 at bar 3 (smallest range of last 4 bars)
    nr_bars = [
        (100.0, 105.0, 95.0, 102.0),  # range 10
        (102.0, 106.0, 98.0, 101.0),  # range 8
        (101.0, 104.0, 98.0, 100.0),  # range 6
        (100.0, 101.5, 99.5, 101.0),  # range 2 -> NR4
    ]
    nr4_sigs = detect_pattern("C42", *_unpack(nr_bars))
    assert len(nr4_sigs) == 2  # LONG and SHORT arms
    assert {s.side for s in nr4_sigs} == {"LONG", "SHORT"}
    assert all(s.bar_index == 3 for s in nr4_sigs)

    # Fakey bullish: mother (idx 0), inside (idx 1), false break below inside + reclaim (idx 2)
    fakey_bars = [
        (100.0, 110.0, 90.0, 105.0),
        (104.0, 108.0, 96.0, 102.0),
        (102.0, 105.0, 93.0, 103.0),
    ]
    fakey_sigs = detect_pattern("C44", *_unpack(fakey_bars))
    assert len(fakey_sigs) == 1
    assert fakey_sigs[0].bar_index == 2

    # Three White Soldiers (C34)
    soldiers = [
        (100.0, 106.0, 99.5, 105.5),
        (105.5, 112.0, 105.0, 111.5),
        (111.5, 118.0, 111.0, 117.5),
    ]
    c34_sigs = detect_pattern("C34", *_unpack(soldiers))
    assert len(c34_sigs) == 1
    assert c34_sigs[0].bar_index == 2


def test_strict_causality_no_lookahead_for_all_51_candlestick_patterns() -> None:
    """Truncating or violently perturbing future bars MUST NOT alter past pattern signals."""
    n = 140
    cutoff = 95
    opens: list[float] = []
    highs: list[float] = []
    lows: list[float] = []
    closes: list[float] = []

    px = 100.0
    for i in range(n):
        wave = 2.2 * math.sin(i * 0.37) + 1.3 * math.cos(i * 0.19)
        o = px
        c = max(5.0, px + wave)
        upper_wick = 0.6 + 1.4 * abs(math.sin(i * 0.83))
        lower_wick = 0.6 + 1.4 * abs(math.cos(i * 0.61))
        h = max(o, c) + upper_wick
        lo = max(0.5, min(o, c) - lower_wick)
        opens.append(o)
        highs.append(h)
        lows.append(lo)
        closes.append(c)
        px = c

    cfg = CandlePatternConfig(require_context=False)
    full_map = detect_all_patterns(opens, highs, lows, closes, cfg)
    trunc_map = detect_all_patterns(
        opens[:cutoff], highs[:cutoff], lows[:cutoff], closes[:cutoff], cfg
    )

    # Perturb future bars >= cutoff violently
    pert_o = opens[:cutoff] + [5000.0] * (n - cutoff)
    pert_h = highs[:cutoff] + [9999.0] * (n - cutoff)
    pert_l = lows[:cutoff] + [1.0] * (n - cutoff)
    pert_c = closes[:cutoff] + [8000.0] * (n - cutoff)
    pert_map = detect_all_patterns(pert_o, pert_h, pert_l, pert_c, cfg)

    assert len(full_map) == 51
    for pid in CANDLE_PATTERN_DETECTORS:
        full_past = [s for s in full_map[pid] if s.bar_index < cutoff]
        trunc_past = trunc_map[pid]
        pert_past = [s for s in pert_map[pid] if s.bar_index < cutoff]
        assert full_past == trunc_past, f"Look-ahead detected in {pid} (truncation)"
        assert full_past == pert_past, f"Look-ahead detected in {pid} (perturbation)"
