"""Testes unitários do Lote Empírico 16 (LONG-only 122 templates, gate Fase 1 e offline)."""

from __future__ import annotations

import pytest

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch16_long_ltf import (
    BATCH16_CAVEATS,
    BATCH16_FILTERS,
    _forbid_http,
    _load_long_strategy_ids,
    aggregate_phase1_and_select_survivors,
)


def test_lote16_loads_all_122_long_templates_and_caveats() -> None:
    assert LIVE_TRADING_ENABLED is False
    ids = _load_long_strategy_ids()
    assert len(ids) == 122
    assert len(set(ids)) == 122
    assert "C34" in ids and "S14" in ids
    assert BATCH16_FILTERS == ("4H_EMA200_CAUSAL", "LOCAL_EMA100_CAUSAL")
    joined = " ".join(BATCH16_CAVEATS)
    assert "maker_taker_ohlcv" in joined and "15m_absent_from_lote13_cache" in joined


def test_forbid_http_raises_immediately() -> None:
    with pytest.raises(RuntimeError, match="OFFLINE_CACHE_ONLY"):
        _forbid_http("https://api.bitget.com/test", {})


def test_phase1_survivor_gate_requires_both_windows_n30_and_55pct_coins() -> None:
    rows = []
    # C34 passa: 12/20 moedas positivas em W1 (60%) e 11/17 em W2 (64.7%), n>=30, net>0
    for i in range(12):
        rows.append(
            {
                "window_id": "W1_2025_2026_BEAR_MIX",
                "symbol": f"S{i}",
                "strategy_id": "C34",
                "exit_mode": "fixed_3_5r",
                "filter_mode": "4H_EMA200_CAUSAL",
                "exec_mode": "taker_taker",
                "trades_closed": 4,
                "wins_count": 2,
                "net_sum_usdt": 10.0,
                "gross_wins_usdt": 20.0,
                "gross_losses_usdt": 10.0,
                "r_sum": 1.0,
                "st01_net_usdt": 9.0,
                "st03_net_usdt": 7.0,
                "liquidations": 0,
            }
        )
    for i in range(11):
        rows.append(
            {
                "window_id": "W2_2024_BULL_MIX",
                "symbol": f"S{i}",
                "strategy_id": "C34",
                "exit_mode": "fixed_3_5r",
                "filter_mode": "4H_EMA200_CAUSAL",
                "exec_mode": "taker_taker",
                "trades_closed": 4,
                "wins_count": 3,
                "net_sum_usdt": 15.0,
                "gross_wins_usdt": 20.0,
                "gross_losses_usdt": 5.0,
                "r_sum": 2.0,
                "st01_net_usdt": 14.0,
                "st03_net_usdt": 12.0,
                "liquidations": 0,
            }
        )
    # C01 falha por % de moedas positivas (< 55%) em W2 (apenas 5/17)
    for i in range(5):
        rows.append(
            {
                "window_id": "W2_2024_BULL_MIX",
                "symbol": f"S{i}",
                "strategy_id": "C01",
                "exit_mode": "fixed_3_5r",
                "filter_mode": "4H_EMA200_CAUSAL",
                "exec_mode": "taker_taker",
                "trades_closed": 10,
                "wins_count": 6,
                "net_sum_usdt": 20.0,
                "gross_wins_usdt": 30.0,
                "gross_losses_usdt": 10.0,
                "r_sum": 2.0,
                "st01_net_usdt": 19.0,
                "st03_net_usdt": 18.0,
                "liquidations": 0,
            }
        )

    all_s, surv = aggregate_phase1_and_select_survivors(
        per_symbol_rows=rows,
        strategy_ids=("C34", "C01"),
        symbols_available_by_window={"W1_2025_2026_BEAR_MIX": 20, "W2_2024_BULL_MIX": 17},
    )
    assert len(surv) == 1
    assert surv[0]["strategy_id"] == "C34"
    assert surv[0]["w1_pct_coins_pos"] == 60.0
    assert surv[0]["w2_pct_coins_pos"] == pytest.approx(64.71, abs=0.01)
    assert len(all_s) == 2 * 3 * 2 * 2  # 2 strats × 3 exits × 2 filters × 2 execs
