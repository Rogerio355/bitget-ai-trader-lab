"""Testes unitários do Lote Empírico 17 (15m LONG, seleção TT/MT e ressalvas)."""

from __future__ import annotations

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch17_long_15m import (
    BATCH17_CAVEATS,
    BATCH17_TIMEFRAME,
    C34_BASELINE_KEY,
    select_phase2_candidates,
)


def test_batch17_invariants_and_caveats() -> None:
    assert LIVE_TRADING_ENABLED is False
    assert BATCH17_TIMEFRAME == "15m"
    joined = " ".join(BATCH17_CAVEATS)
    assert "maker_taker_ohlcv" in joined
    assert "INITUSDT" in joined and "HOMEUSDT" in joined and "SKYAIUSDT" in joined


def test_select_phase2_balances_tt_and_mt_and_includes_c34() -> None:
    survivors = [
        {
            "strategy_id": "S01",
            "exit_mode": "fixed_2_0r",
            "filter_mode": "4H_EMA200_CAUSAL",
            "exec_mode": "taker_taker",
        },
        {
            "strategy_id": "C43",
            "exit_mode": "hybrid_p50_2_0r_be_trail",
            "filter_mode": "LOCAL_EMA100_CAUSAL",
            "exec_mode": "maker_taker",
        },
        {
            "strategy_id": "C20",
            "exit_mode": "fixed_3_5r",
            "filter_mode": "LOCAL_EMA100_CAUSAL",
            "exec_mode": "maker_taker",
        },
    ]
    sel = select_phase2_candidates(all_summary=survivors, survivors=survivors, top_k=4)
    assert ("S01", "fixed_2_0r", "4H_EMA200_CAUSAL") in sel
    assert ("C43", "hybrid_p50_2_0r_be_trail", "LOCAL_EMA100_CAUSAL") in sel
    assert C34_BASELINE_KEY in sel
