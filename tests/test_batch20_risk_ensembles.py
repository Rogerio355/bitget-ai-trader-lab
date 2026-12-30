"""Testes unitários do Lote Empírico 20 (grade de risco e Monte Carlo composto em R)."""

from __future__ import annotations

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch20_risk_ensembles import (
    BATCH20_ENSEMBLES,
    build_risk_grid_profiles,
    run_monte_carlo_compounded_r,
)


def test_lote20_profiles_and_ensembles() -> None:
    assert LIVE_TRADING_ENABLED is False
    assert set(BATCH20_ENSEMBLES.keys()) == {"E2_CORE_BALANCEADO", "E2_HTF_ONLY"}
    assert set(BATCH20_ENSEMBLES["E2_CORE_BALANCEADO"]) == {
        "C05_LONG_HYBRID_4H",
        "C34_LONG_3_5R_30M",
        "C51_SHORT_3_5R_30M",
        "C35_SHORT_HYBRID_30M",
    }
    assert set(BATCH20_ENSEMBLES["E2_HTF_ONLY"]) == {
        "C05_LONG_HYBRID_4H",
        "S32_LS_HYBRID_6H",
        "S14_LS_2R_6H",
    }
    profs = build_risk_grid_profiles()
    assert len(profs) == 6
    assert {(p.capital_usdt, p.max_risk_per_trade_pct) for p in profs} == {
        (50.0, 0.5),
        (50.0, 1.0),
        (50.0, 2.0),
        (20.0, 0.5),
        (20.0, 1.0),
        (20.0, 2.0),
    }
    for p in profs:
        assert p.initial_leverage == 5.0
        assert p.max_simultaneous_positions == 2
        assert p.max_total_open_risk_pct == 2.0 * p.max_risk_per_trade_pct


def test_monte_carlo_compounded_r_determinism_and_risk_scaling() -> None:
    r_seq = [2.0, -1.0, 3.5, -1.0, -1.0, 2.0, 1.5, -1.0]
    m05 = run_monte_carlo_compounded_r(r_seq, risk_pct=0.5)
    m05_b = run_monte_carlo_compounded_r(r_seq, risk_pct=0.5)
    m20 = run_monte_carlo_compounded_r(r_seq, risk_pct=2.0)

    assert m05 == m05_b
    assert m05["comp_p05_ret_pct"] <= m05["comp_p50_ret_pct"]
    assert m20["comp_max_dd_p95_pct"] >= m05["comp_max_dd_p95_pct"]
    assert 0.0 <= m05["comp_prob_loss_pct"] <= 100.0
    assert 0.0 <= m20["comp_prob_loss_pct"] <= 100.0
