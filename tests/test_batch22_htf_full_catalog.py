"""Testes unitários do Lote Empírico 22 (6H/12H/1D, MTF skip, gates n>=20/n>=30)."""

from __future__ import annotations

import pytest

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch22_htf_full_catalog import (
    BATCH22_CAVEATS,
    _forbid_http,
    aggregate_phase1_htf,
    get_htf_strategies,
    select_balanced_htf_survivors,
)


def test_batch22_invariants_and_mtf_skip() -> None:
    assert LIVE_TRADING_ENABLED is False
    kept, skipped = get_htf_strategies()
    assert len(kept) == 117
    assert set(skipped) == {"S67", "S68", "S69", "S70", "S71"}
    joined = " ".join(BATCH22_CAVEATS)
    assert "maker_taker_ohlcv_ref_only" in joined
    assert "mtf_htf_skipped" in joined
    assert "insufficient_evidence_flag" in joined


def test_batch22_forbid_http() -> None:
    with pytest.raises(RuntimeError, match="OFFLINE_CACHE_ONLY"):
        _forbid_http("https://api.bitget.com/test", {})


def test_batch22_aggregate_gates_n20_vs_n30_and_insufficient_evidence() -> None:
    # W1 tem 35 trades (12/20 pos = 60%); W2 tem 22 trades (11/17 pos = 64.7%) -> n>=20, IE=True
    rows = []
    for i in range(20):
        rows.append(
            {
                "window_id": "W1_2025_2026_BEAR_MIX",
                "timeframe": "6H",
                "side": "LONG",
                "symbol": f"S{i}",
                "strategy_id": "C43",
                "exit_mode": "fixed_2_0r",
                "filter_mode": "4H_EMA200_CAUSAL",
                "exec_mode": "taker_taker",
                "trades_closed": 2 if i < 15 else 1,
                "wins_count": 1,
                "net_sum_usdt": 10.0 if i < 12 else -5.0,
                "gross_wins_usdt": 20.0 if i < 12 else 0.0,
                "gross_losses_usdt": 10.0 if i < 12 else 5.0,
                "r_sum": 0.5 if i < 12 else -0.2,
                "st01_net_usdt": 9.0 if i < 12 else -5.5,
                "st03_net_usdt": 7.0 if i < 12 else -6.0,
                "liquidations": 0,
            }
        )
    for i in range(17):
        rows.append(
            {
                "window_id": "W2_2024_BULL_MIX",
                "timeframe": "6H",
                "side": "LONG",
                "symbol": f"S{i}",
                "strategy_id": "C43",
                "exit_mode": "fixed_2_0r",
                "filter_mode": "4H_EMA200_CAUSAL",
                "exec_mode": "taker_taker",
                "trades_closed": 2 if i < 5 else 1,
                "wins_count": 1,
                "net_sum_usdt": 12.0 if i < 11 else -4.0,
                "gross_wins_usdt": 20.0 if i < 11 else 0.0,
                "gross_losses_usdt": 8.0 if i < 11 else 4.0,
                "r_sum": 0.6 if i < 11 else -0.2,
                "st01_net_usdt": 11.0 if i < 11 else -4.5,
                "st03_net_usdt": 9.0 if i < 11 else -5.0,
                "liquidations": 0,
            }
        )
    avail = {
        "6H": {"W1_2025_2026_BEAR_MIX": 20, "W2_2024_BULL_MIX": 17},
        "12H": {"W1_2025_2026_BEAR_MIX": 20, "W2_2024_BULL_MIX": 17},
        "1D": {"W1_2025_2026_BEAR_MIX": 20, "W2_2024_BULL_MIX": 17},
    }
    agg = aggregate_phase1_htf(
        per_symbol_rows=rows, strategy_ids=("C43",), avail_counts_tf=avail
    )
    assert len(agg) == 1
    r = agg[0]
    assert r["w1_trades"] == 35
    assert r["w2_trades"] == 22
    assert r["passes_n20_gate"] is True
    assert r["passes_n30_gate"] is False
    assert r["insufficient_evidence"] is True
    assert r["both_st03_positive"] is True


def test_select_balanced_htf_survivors_balances_tf_and_side() -> None:
    def _row(tf: str, side: str, sid: str, n30: bool = True) -> dict[str, object]:
        return {
            "timeframe": tf,
            "side": side,
            "strategy_id": sid,
            "exit_mode": "fixed_2_0r",
            "filter_mode": "4H_EMA200_CAUSAL",
            "passes_n30_gate": n30,
            "passes_n20_gate": True,
            "both_positive": True,
        }

    rows = [
        _row("6H", "SHORT", "A"),
        _row("6H", "SHORT", "B"),
        _row("6H", "SHORT", "C"),
        _row("6H", "LONG", "D"),
        _row("12H", "LONG", "E"),
        _row("1D", "SHORT", "F", n30=False),
    ]
    sel = select_balanced_htf_survivors(rows, per_bucket=2, max_total=5)
    assert len(sel) == 5
    short_6h = [x for x in sel if x[0] == "6H" and x[1] == "SHORT"]
    assert len(short_6h) == 2
    assert any(x[0] == "12H" and x[1] == "LONG" for x in sel)
    assert any(x[0] == "1D" and x[5] == "tt_n20_insuff" for x in sel)
