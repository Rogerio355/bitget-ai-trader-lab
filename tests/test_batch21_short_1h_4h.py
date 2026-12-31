"""Testes unitários do Lote Empírico 21 (SHORT-only 1H/4H, MTF skip e peso W2)."""

from __future__ import annotations

import pytest

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.engine import OHLCVBar
from bitget_lab.research.batch21_short_1h_4h import (
    BATCH21_CAVEATS,
    _build_short_filter_masks,
    _forbid_http,
    _rank_short_rows_w2_weighted,
    get_short_strategies_for_tf,
)


def _bars_trending(prices: list[float], step_ms: int) -> list[OHLCVBar]:
    return [
        OHLCVBar(
            timestamp_ms=i * step_ms,
            close_timestamp_ms=(i + 1) * step_ms,
            open=p,
            high=p + 1.0,
            low=p - 1.0,
            close=p,
            volume=100.0,
        )
        for i, p in enumerate(prices)
    ]


def test_batch21_mtf_handling_and_invariants() -> None:
    assert LIVE_TRADING_ENABLED is False
    ids_1h, skip_1h = get_short_strategies_for_tf("1H")
    ids_4h, skip_4h = get_short_strategies_for_tf("4H")
    assert len(ids_1h) == 122
    assert skip_1h == ()
    assert len(ids_4h) + len(skip_4h) == 122
    assert set(skip_4h) == {"S67", "S68", "S69", "S70", "S71"}
    joined = " ".join(BATCH21_CAVEATS)
    assert "maker_taker_ohlcv" in joined
    assert "mtf_4h_skipped" in joined
    assert "w2_bull_weight_alert" in joined


def test_batch21_forbid_http() -> None:
    with pytest.raises(RuntimeError, match="OFFLINE_CACHE_ONLY"):
        _forbid_http("https://api.bitget.com/test", {})


def test_batch21_short_filter_masks_require_close_below_ema() -> None:
    # Série em queda forte -> close < EMA100 e < EMA200 4H no final
    down = [500.0 - i * 1.0 for i in range(260)]
    bars_1h = _bars_trending(down, 3_600_000)
    macro_4h = _bars_trending(down, 4 * 3_600_000)
    masks_down = _build_short_filter_masks(bars_1h, macro_4h)
    assert masks_down["LOCAL_EMA100_CAUSAL"][-1] is True

    # Série em alta forte -> SHORT bloqueado (close > EMA100 e > EMA200 4H)
    up = [100.0 + i * 1.0 for i in range(260)]
    bars_up = _bars_trending(up, 3_600_000)
    macro_up = _bars_trending(up, 4 * 3_600_000)
    masks_up = _build_short_filter_masks(bars_up, macro_up)
    assert masks_up["LOCAL_EMA100_CAUSAL"][-1] is False
    assert masks_up["4H_EMA200_CAUSAL"][-1] is False


def test_batch21_w2_weighted_ranking_prefers_bull_window_resilience() -> None:
    rows = [
        {
            "strategy_id": "A_BEAR_ONLY",
            "passes_phase1_gate": True,
            "both_st03_positive": True,
            "w1_er": 0.40,
            "w2_er": 0.02,
            "min_er": 0.02,
            "w2_pf": 1.05,
        },
        {
            "strategy_id": "B_ALL_WEATHER",
            "passes_phase1_gate": True,
            "both_st03_positive": True,
            "w1_er": 0.20,
            "w2_er": 0.20,
            "min_er": 0.20,
            "w2_pf": 1.35,
        },
    ]
    ranked = _rank_short_rows_w2_weighted(rows)
    assert ranked[0]["strategy_id"] == "B_ALL_WEATHER"
    assert ranked[0]["weighted_er_w2_65"] == pytest.approx(0.20, abs=1e-4)
    assert ranked[1]["weighted_er_w2_65"] == pytest.approx(0.153, abs=1e-4)
