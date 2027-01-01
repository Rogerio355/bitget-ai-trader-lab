"""Testes unitários offline do Lote Empírico 27 (walk-forward, Monte Carlo e outliers)."""

from __future__ import annotations

import pytest

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import load_lab_config
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch11_exits import ExitModeSpec
from bitget_lab.research.batch26_exposure_slippage import simulate_batch26_portfolio
from bitget_lab.research.batch27_walkforward_mc import (
    DEFAULT_MC_SEED,
    ClosedTrade27,
    analyze_top3_outliers,
    run_monte_carlo_r_bootstrap,
    simulate_batch27_portfolio,
    split_window_subperiods,
)
from bitget_lab.risk import ContractSpec, StopModelConfig

TWO_HOURS = 2 * 3_600_000
BASE_TS = 1_750_000_000_000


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


def _bar(i: int, o: float, h: float, lo: float, c: float, v: float = 1000.0) -> OHLCVBar:
    ts = BASE_TS + i * TWO_HOURS
    return OHLCVBar(
        timestamp_ms=ts,
        close_timestamp_ms=ts + TWO_HOURS,
        open=o,
        high=h,
        low=lo,
        close=c,
        volume=v,
        mark_open=o,
        mark_high=h,
        mark_low=lo,
        mark_close=c,
    )


def _trade(idx: int, pnl: float, rm: float, risk_frac: float = 0.02) -> ClosedTrade27:
    return ClosedTrade27(
        symbol=f"SYM{idx}USDT",
        side="LONG",
        entry_ts=BASE_TS + idx * TWO_HOURS,
        exit_ts=BASE_TS + (idx + 1) * TWO_HOURS,
        net_pnl_usdt=pnl,
        r_multiple=rm,
        initial_risk_usdt=1.0,
        equity_at_entry=50.0,
        risk_fraction=risk_frac,
        stress_001_net_usdt=pnl - 0.01,
        stress_003_net_usdt=pnl - 0.03,
        is_liquidation=False,
    )


def test_split_window_subperiods_and_safety_lock() -> None:
    assert LIVE_TRADING_ENABLED is False
    start = 1_000_000
    end = 1_000_000 + 300
    subs = split_window_subperiods(start, end, n_subperiods=3)
    assert subs == [
        (1_000_000, 1_000_100, "P1"),
        (1_000_100, 1_000_200, "P2"),
        (1_000_200, 1_000_300, "P3"),
    ]


def test_baseline_matches_batch26_cap50_and_subperiod_has_zero_lookahead() -> None:
    cfg = load_lab_config()
    _, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    bars = [
        _bar(0, 100.0, 100.2, 99.8, 100.0),
        _bar(1, 100.0, 102.0, 99.9, 101.5),  # TP 2.0R (stop em 99.75)
        _bar(2, 101.5, 102.0, 101.0, 101.5),
        _bar(3, 101.5, 102.0, 101.0, 101.5),
        _bar(4, 101.5, 105.0, 101.0, 104.5),  # TP 2.0R no futuro
        _bar(5, 104.5, 105.0, 104.0, 104.5),
    ]
    bars_perturbed = [
        *bars[:3],
        _bar(3, 101.5, 120.0, 50.0, 60.0),
        _bar(4, 60.0, 150.0, 10.0, 140.0),
        _bar(5, 140.0, 145.0, 130.0, 135.0),
    ]
    sigs = [
        EntrySignal(
            strategy_id="C43",
            signal_bar_index=0,
            side="LONG",
            order_type="MARKET_NEXT_OPEN",
            stop_config=StopModelConfig(mode="explicit"),
            explicit_stop_price=99.75,
        ),
        EntrySignal(
            strategy_id="C43",
            signal_bar_index=3,
            side="LONG",
            order_type="MARKET_NEXT_OPEN",
            stop_config=StopModelConfig(mode="explicit"),
            explicit_stop_price=100.5,
        ),
    ]
    exit_mode = ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0)
    kw = {
        "assets_data": {"AAAUSDT": (_contract("AAAUSDT"), bars)},
        "signals_by_sym": {"AAAUSDT": sigs},
        "atr_by_sym": {"AAAUSDT": [0.5] * 6},
        "qvol_by_sym": {"AAAUSDT": [1000.0 * i for i in range(7)]},
        "exit_mode": exit_mode,
        "timeframe": "2H",
        "profile": p50,
    }
    b26 = simulate_batch26_portfolio(**kw, max_margin_fraction_of_cash=0.50)["rows"][0]
    b27 = simulate_batch27_portfolio(**kw, max_margin_fraction_of_cash=0.50)["rows"][0]
    assert b27["trades_closed"] == b26["trades_closed"]
    assert b27["net_return_usdt"] == pytest.approx(b26["net_return_usdt"])
    assert b27["max_drawdown_pct"] == pytest.approx(b26["max_drawdown_pct"])

    cut = BASE_TS + 3 * TWO_HOURS
    sub_orig = simulate_batch27_portfolio(**kw, bar_start_ms=BASE_TS, bar_end_ms_exclusive=cut)
    kw_pert = {**kw, "assets_data": {"AAAUSDT": (_contract("AAAUSDT"), bars_perturbed)}}
    sub_pert = simulate_batch27_portfolio(
        **kw_pert, bar_start_ms=BASE_TS, bar_end_ms_exclusive=cut
    )
    assert sub_orig["rows"][0] == sub_pert["rows"][0]
    assert sub_orig["rows"][0]["trades_closed"] == 1


def test_monte_carlo_bootstrap_reproducible_and_flags_insufficient_evidence() -> None:
    empty = run_monte_carlo_r_bootstrap([], nominal_risk_pct=2.0, iterations=200, seed=42)
    assert empty["trades_closed"] == 0
    assert empty["insufficient_evidence"] is True

    trades = [
        _trade(i, 1.5 if i % 2 == 0 else -1.0, 1.5 if i % 2 == 0 else -1.0) for i in range(20)
    ]
    mc1 = run_monte_carlo_r_bootstrap(
        trades, nominal_risk_pct=2.0, iterations=1_000, seed=DEFAULT_MC_SEED
    )
    mc2 = run_monte_carlo_r_bootstrap(
        trades, nominal_risk_pct=2.0, iterations=1_000, seed=DEFAULT_MC_SEED
    )
    assert mc1 == mc2
    assert mc1["insufficient_evidence"] is True
    assert mc1["ret_p5_pct"] <= mc1["ret_p50_pct"] <= mc1["ret_p95_pct"]
    assert mc1["dd_p50_pct"] <= mc1["dd_p95_pct"] <= mc1["dd_p99_pct"]
    assert mc1["prob_dd_ge_30_pct"] >= mc1["prob_dd_ge_50_pct"]

    trades_big = [_trade(i, -1.0, -1.0, risk_frac=0.05) for i in range(35)]
    mc_big = run_monte_carlo_r_bootstrap(
        trades_big, nominal_risk_pct=5.0, iterations=500, seed=DEFAULT_MC_SEED
    )
    assert mc_big["insufficient_evidence"] is False
    assert mc_big["prob_dd_ge_50_pct"] == 100.0
    assert mc_big["prob_dd_ge_30_pct"] == 100.0


def test_analyze_top3_outliers_removes_three_best_trades() -> None:
    trades = [
        _trade(0, 10.0, 5.0),
        _trade(1, -2.0, -1.0),
        _trade(2, 8.0, 4.0),
        _trade(3, -1.0, -0.5),
        _trade(4, 6.0, 3.0),
        _trade(5, 1.0, 0.5),
    ]
    res = analyze_top3_outliers(trades, capital_usdt=50.0, remove_k=3)
    assert res["trades_closed"] == 6
    assert res["top3_removed_count"] == 3
    assert res["top3_sum_usdt"] == pytest.approx(24.0)
    assert res["base_net_return_usdt"] == pytest.approx(22.0)
    assert res["no_top3_trades_closed"] == 3
    assert res["no_top3_net_usdt"] == pytest.approx(-2.0)
    assert res["no_top3_net_pct"] == pytest.approx(-4.0)
    assert res["no_top3_profit_factor"] == pytest.approx(1.0 / 3.0, abs=1e-4)
    assert res["delta_ret_pct"] == pytest.approx(-48.0)

    small = analyze_top3_outliers(trades[:2], capital_usdt=50.0, remove_k=3)
    assert small["top3_removed_count"] == 2
    assert small["no_top3_trades_closed"] == 0
    assert small["no_top3_net_usdt"] == 0.0
    assert small["no_top3_profit_factor"] is None
