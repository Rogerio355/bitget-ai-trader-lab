"""Testes unitários do Lote Empírico 19 (ATR stop, causalidade multi-TF, correlação e MC)."""

from __future__ import annotations

import pytest

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.engine import EntrySignal
from bitget_lab.research.batch19_ensemble_robustness import (
    BATCH19_ENSEMBLES,
    BATCH19_STRATEGIES,
    ClosedTradeRecord,
    _forbid_http,
    build_return_correlation_matrices,
    override_signal_atr_stop,
    run_monte_carlo_bootstrap,
)
from bitget_lab.risk import StopModelConfig


def test_invariants_and_forbid_http() -> None:
    assert LIVE_TRADING_ENABLED is False
    assert len(BATCH19_STRATEGIES) == 8
    assert set(BATCH19_ENSEMBLES.keys()) == {
        "E1_DUO_LTF_HTF",
        "E2_CORE_BALANCEADO",
        "E3_MULTI_TF_ALL",
    }
    assert len(BATCH19_ENSEMBLES["E1_DUO_LTF_HTF"]) == 2
    assert len(BATCH19_ENSEMBLES["E2_CORE_BALANCEADO"]) == 4
    assert len(BATCH19_ENSEMBLES["E3_MULTI_TF_ALL"]) == 8
    with pytest.raises(RuntimeError, match="OFFLINE_CACHE_ONLY"):
        _forbid_http("https://api.bitget.com/test", {})


def test_override_signal_atr_stop_clears_explicit() -> None:
    sig = EntrySignal(
        strategy_id="C05",
        signal_bar_index=10,
        side="LONG",
        order_type="STOP_ENTRY",
        trigger_price=101.0,
        invalidation_price=99.0,
        expiry_bars=2,
        stop_config=StopModelConfig(mode="explicit"),
        explicit_stop_price=98.0,
    )
    o15 = override_signal_atr_stop(sig, 1.5)
    o25 = override_signal_atr_stop(sig, 2.5)
    assert o15.stop_config.mode == "atr"
    assert o15.stop_config.atr_multiplier == 1.5
    assert o15.explicit_stop_price is None
    assert o25.stop_config.atr_multiplier == 2.5
    assert sig.explicit_stop_price == 98.0  # original imutável


def test_correlation_symmetry_and_monte_carlo_determinism() -> None:
    t0 = 1_704_067_200_000
    day = 86_400_000
    a = [
        ClosedTradeRecord("A", "BTCUSDT", "LONG", t0, t0 + i * day, float(v), 1.0, 0.0, 0.0)
        for i, v in enumerate([1.0, -0.5, 2.0, -1.0, 1.5])
    ]
    b = [
        ClosedTradeRecord("B", "ETHUSDT", "SHORT", t0, t0 + i * day, float(-v), -1.0, 0.0, 0.0)
        for i, v in enumerate([1.0, -0.5, 2.0, -1.0, 1.5])
    ]
    cd, cw = build_return_correlation_matrices(
        {"A": a, "B": b}, capital_usdt=50.0, start_ms=t0, end_ms=t0 + 6 * day
    )
    assert cd["A"]["A"] == 1.0
    assert cd["A"]["B"] == cd["B"]["A"] == -1.0
    assert cw["A"]["A"] == 1.0

    mc1 = run_monte_carlo_bootstrap([1.0, -0.5, 2.0, -1.0, 1.5], capital_usdt=50.0)
    mc2 = run_monte_carlo_bootstrap([1.0, -0.5, 2.0, -1.0, 1.5], capital_usdt=50.0)
    assert mc1 == mc2
    assert mc1["p05_ret_pct"] <= mc1["p50_ret_pct"]
    assert 0.0 <= mc1["prob_loss_pct"] <= 100.0
    assert mc1["max_dd_p95_pct"] >= 0.0
