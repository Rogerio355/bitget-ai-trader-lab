"""Testes unitários do Lote Empírico 18 (LONG-only 1H/4H, MTF skip em 4H e TT-first)."""

from __future__ import annotations

import pytest

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch18_long_1h_4h import (
    BATCH18_CAVEATS,
    _forbid_http,
    get_strategies_for_tf,
    select_phase2_tt_first,
)


def test_batch18_mtf_handling_and_invariants() -> None:
    assert LIVE_TRADING_ENABLED is False
    ids_1h, skip_1h = get_strategies_for_tf("1H")
    ids_4h, skip_4h = get_strategies_for_tf("4H")
    assert len(ids_1h) == 122
    assert skip_1h == ()
    assert len(ids_4h) + len(skip_4h) == 122
    assert set(skip_4h) == {"S67", "S68", "S69", "S70", "S71"}
    joined = " ".join(BATCH18_CAVEATS)
    assert "maker_taker_ohlcv" in joined and "mtf_4h_skipped" in joined


def test_batch18_forbid_http() -> None:
    with pytest.raises(RuntimeError, match="OFFLINE_CACHE_ONLY"):
        _forbid_http("https://api.bitget.com/test", {})


def test_select_phase2_prioritizes_taker_taker_survivors() -> None:
    tt = [
        {
            "timeframe": "4H",
            "strategy_id": "S14",
            "exit_mode": "fixed_2_0r",
            "filter_mode": "4H_EMA200_CAUSAL",
            "exec_mode": "taker_taker",
        }
    ]
    mt = [
        {
            "timeframe": "1H",
            "strategy_id": "C43",
            "exit_mode": "hybrid_p50_2_0r_be_trail",
            "filter_mode": "LOCAL_EMA100_CAUSAL",
            "exec_mode": "maker_taker",
        }
    ]
    sel = select_phase2_tt_first(all_summary=tt + mt, survivors_tt=tt, survivors_mt=mt, top_k=2)
    assert sel[0] == ("4H", "S14", "fixed_2_0r", "4H_EMA200_CAUSAL", "taker_taker_survivor")
    assert sel[1] == (
        "1H",
        "C43",
        "hybrid_p50_2_0r_be_trail",
        "LOCAL_EMA100_CAUSAL",
        "maker_taker_survivor_fill",
    )
