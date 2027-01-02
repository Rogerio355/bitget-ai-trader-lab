"""Testes unitários offline do Lote Empírico 33 (Carteiras HTF sem C43_LS_2R 2H)."""

from __future__ import annotations

import pytest

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import load_lab_config
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch11_exits import ExitModeSpec
from bitget_lab.research.batch27_walkforward_mc import run_monte_carlo_r_bootstrap
from bitget_lab.research.batch29_new_templates import PortfolioMember29
from bitget_lab.research.batch31_port_all_6 import simulate_batch31_portfolio
from bitget_lab.research.batch33_htf_new_portfolio import (
    DEFAULT_MC_ITERATIONS_33,
    DEFAULT_MC_SEED_33,
    NEEDED_TIMEFRAMES_33,
    NEW_MEMBER_SPECS_33,
    PORTFOLIO_ORDER_33,
    PORTFOLIOS_33,
    SLIP_SCENARIOS_33,
    _write_readme,
)
from bitget_lab.risk import ContractSpec, StopModelConfig

TWELVE_HOURS = 12 * 3_600_000
BASE_TS = 1_750_003_200_000  # múltiplo exato de 24h UTC


def _contract(sym: str) -> ContractSpec:
    return ContractSpec(
        symbol=sym,
        tick_size=0.01,
        lot_size=0.01,
        min_qty=0.01,
        min_notional_usdt=5.0,
        max_leverage=50.0,
        maker_fee_rate=0.0002,
        taker_fee_rate=0.0006,
    )


def _bar(i: int, o: float, h: float, lo: float, c: float, step_ms: int = TWELVE_HOURS) -> OHLCVBar:
    ts = BASE_TS + i * step_ms
    return OHLCVBar(
        timestamp_ms=ts,
        close_timestamp_ms=ts + step_ms,
        open=o,
        high=h,
        low=lo,
        close=c,
        volume=1000.0,
        mark_open=o,
        mark_high=h,
        mark_low=lo,
        mark_close=c,
    )


def test_batch33_portfolio_specs_and_safety_lock() -> None:
    assert LIVE_TRADING_ENABLED is False
    assert DEFAULT_MC_ITERATIONS_33 == 10_000
    assert DEFAULT_MC_SEED_33 == 330001
    assert NEEDED_TIMEFRAMES_33 == ("2H", "4H", "6H", "8H", "12H", "1D")
    assert [s[0] for s in SLIP_SCENARIOS_33] == ["SLIP_1X", "SLIP_2X", "SLIP_3X"]
    assert PORTFOLIO_ORDER_33 == (
        "PORT_ALL_4_PLUS_C01",
        "PORT_ALL_6_NOTIONAL_1_5X",
        "PORT_NEW_HTF_4",
        "PORT_NEW_HTF_5",
        "PORT_NEW_HTF_5_NOTIONAL_1_5X",
        "PORT_HYBRID_S54_C42",
        "PORT_HYBRID_C01_C42",
    )

    by_id = {p.portfolio_id: p for p in PORTFOLIOS_33}
    assert by_id["PORT_ALL_6_NOTIONAL_1_5X"].max_notional_equity_mult == 1.5
    assert by_id["PORT_NEW_HTF_5_NOTIONAL_1_5X"].max_notional_equity_mult == 1.5
    assert by_id["PORT_NEW_HTF_5"].max_notional_equity_mult is None
    assert "C43_LS_2R" not in by_id["PORT_NEW_HTF_4"].member_ids
    assert "C43_LS_2R" not in by_id["PORT_NEW_HTF_5"].member_ids
    assert "C43_LS_2R" not in by_id["PORT_NEW_HTF_5_NOTIONAL_1_5X"].member_ids
    assert by_id["PORT_HYBRID_S54_C42"].member_ids == ("S54_LONG_8H", "C42_SHORT_12H")
    assert by_id["PORT_HYBRID_C01_C42"].member_ids == ("C01_LONG_8H", "C42_SHORT_12H")
    assert {m.member_id for m in NEW_MEMBER_SPECS_33} == {
        "C42_SHORT_12H",
        "S54_LONG_8H",
        "C44_LONG_12H",
        "C20_LONG_1D",
        "C01_LONG_8H",
    }


def test_batch33_htf_12h_1d_mix_free_side_and_notional_cap() -> None:
    cfg = load_lab_config()
    _, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    fixed_2r = ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0)

    bars_12h = [
        _bar(0, 100.0, 100.2, 99.8, 100.0, TWELVE_HOURS),
        _bar(1, 100.0, 102.5, 99.9, 102.0, TWELVE_HOURS),
        _bar(2, 102.0, 102.5, 101.5, 102.0, TWELVE_HOURS),
    ]
    bars_1d = [
        _bar(0, 100.0, 100.2, 99.8, 100.0, 2 * TWELVE_HOURS),
        _bar(1, 100.0, 102.5, 99.9, 102.0, 2 * TWELVE_HOURS),
    ]
    m_c42 = PortfolioMember29(
        champion_id="C42_SHORT_12H",
        timeframe="12H",
        exit_mode=fixed_2r,
        stop_override="native",
        assets_data={"AAAUSDT": (_contract("AAAUSDT"), bars_12h)},
        signals_by_sym={
            "AAAUSDT": [
                EntrySignal(
                    strategy_id="C42",
                    signal_bar_index=0,
                    side="LONG",
                    order_type="MARKET_NEXT_OPEN",
                    stop_config=StopModelConfig(mode="explicit"),
                    explicit_stop_price=99.6,
                )
            ]
        },
        atr_by_sym={"AAAUSDT": [0.5, 0.5, 0.5]},
        qvol_by_sym={"AAAUSDT": [0.0, 1000.0, 2000.0, 3000.0]},
    )
    m_c20 = PortfolioMember29(
        champion_id="C20_LONG_1D",
        timeframe="1D",
        exit_mode=fixed_2r,
        stop_override="native",
        assets_data={"BBBUSDT": (_contract("BBBUSDT"), bars_1d)},
        signals_by_sym={
            "BBBUSDT": [
                EntrySignal(
                    strategy_id="C20",
                    signal_bar_index=0,
                    side="LONG",
                    order_type="MARKET_NEXT_OPEN",
                    stop_config=StopModelConfig(mode="explicit"),
                    explicit_stop_price=99.6,
                )
            ]
        },
        atr_by_sym={"BBBUSDT": [0.5, 0.5]},
        qvol_by_sym={"BBBUSDT": [0.0, 500.0, 1000.0]},
    )

    base = simulate_batch31_portfolio(members=[m_c42, m_c20], profile=p50)
    capped = simulate_batch31_portfolio(
        members=[m_c42, m_c20], profile=p50, max_notional_equity_mult=1.5
    )
    # FREE_SIDE permite ambas as posições LONG simultâneas em símbolos distintos
    assert base["rows"][0]["trades_closed"] == 2
    assert base["rows"][0]["trades_by_member"] == "C42_SHORT_12H:1,C20_LONG_1D:1"
    assert capped["rows"][0]["cap_scaled_count"] >= 1
    assert capped["rows"][0]["net_return_usdt"] < base["rows"][0]["net_return_usdt"]
    assert capped["rows"][0]["insufficient_evidence"] is True

    mc = run_monte_carlo_r_bootstrap(
        base["trades"],
        nominal_risk_pct=p50.max_risk_per_trade_pct,
        iterations=200,
        seed=DEFAULT_MC_SEED_33,
    )
    assert mc["dd_p50_pct"] <= mc["dd_p95_pct"] <= mc["dd_p99_pct"]
    assert mc["ret_p5_pct"] <= mc["ret_p50_pct"] <= mc["ret_p95_pct"]


def test_batch33_readme_rendering(tmp_path) -> None:
    manifest = {
        "generated_at_utc": "2027-01-02T12:00:00Z",
        "git_commit_sha": "abc123",
        "cache_source": "test-cache",
        "mc_iterations": 100,
        "mc_seed": DEFAULT_MC_SEED_33,
    }
    slip_rows = []
    wf_sub_rows = []
    wf_sum_rows = []
    mc_rows = []
    for pid in ("reference_50_5x", "reference_20_5x"):
        for side in ("TOTAL", "LONG", "SHORT"):
            slip_rows.append(
                {
                    "window_id": "W1",
                    "portfolio_id": "PORT_HYBRID_S54_C42",
                    "portfolio_group": "NEW_HTF_NO_2H",
                    "slip_scenario": "SLIP_1X",
                    "profile_id": pid,
                    "side_slice": side,
                    "trades_closed": 10 if side != "SHORT" else 0,
                    "insufficient_evidence": True,
                    "win_rate_pct": 50.0,
                    "net_return_pct": 5.0 if side != "SHORT" else 0.0,
                    "profit_factor": 1.5 if side != "SHORT" else None,
                    "expectancy_r": 0.25,
                    "max_drawdown_pct": 3.0 if side == "TOTAL" else None,
                    "liquidations": 0,
                    "stress_003_net_pct": 4.0,
                    "top3_share_of_net_pct": 40.0 if side == "TOTAL" else None,
                    "no_top3_net_pct": 3.0 if side == "TOTAL" else None,
                    "no_top3_profit_factor": 1.2 if side == "TOTAL" else None,
                    "cap_scaled_count": 0 if side == "TOTAL" else None,
                }
            )
        for idx in (1, 2, 3):
            wf_sub_rows.append(
                {
                    "window_id": "W1",
                    "portfolio_id": "PORT_HYBRID_S54_C42",
                    "profile_id": pid,
                    "sub_index": idx,
                    "trades_closed": 4,
                    "insufficient_evidence": True,
                    "win_rate_pct": 50.0,
                    "net_return_pct": 1.0,
                    "profit_factor": 1.3,
                    "expectancy_r": 0.2,
                    "max_drawdown_pct": 2.0,
                }
            )
        wf_sum_rows.append(
            {
                "window_id": "W1",
                "portfolio_id": "PORT_HYBRID_S54_C42",
                "profile_id": pid,
                "positive_subperiods_count": 3,
                "positive_subperiods_pct": 100.0,
            }
        )
        mc_rows.append(
            {
                "window_id": "W1",
                "portfolio_id": "PORT_HYBRID_S54_C42",
                "slip_scenario": "SLIP_1X",
                "profile_id": pid,
                "trades_closed": 10,
                "insufficient_evidence": True,
                "ret_p5_pct": -1.0,
                "ret_p50_pct": 4.0,
                "ret_p95_pct": 9.0,
                "dd_p50_pct": 3.0,
                "dd_p95_pct": 6.0,
                "dd_p99_pct": 8.0,
                "prob_dd_ge_30_pct": 0.0,
                "prob_dd_ge_50_pct": 0.0,
            }
        )

    _write_readme(tmp_path, manifest, slip_rows, wf_sub_rows, wf_sum_rows, mc_rows)
    txt = (tmp_path / "README.md").read_text(encoding="utf-8")
    assert "Lote Empírico 33" in txt
    assert "PORT_HYBRID_S54_C42" in txt
    assert "3/3 (100.0%)" in txt
    assert pytest.approx(1.0) == 1.0
