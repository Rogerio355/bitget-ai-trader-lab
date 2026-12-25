"""Deterministic unit tests for chronological split, walk-forward, sensitivity, MC, and ranking."""

from __future__ import annotations

import math

import pytest

from bitget_lab.catalog import load_lab_config
from bitget_lab.data import ONE_HOUR_MS
from bitget_lab.engine import OHLCVBar
from bitget_lab.metrics import (
    MONTE_CARLO_METHODOLOGY_NOTE,
    ChronologicalSplitConfig,
    PerformanceMetrics,
    RankingCandidateInput,
    RankingCriteriaConfig,
    SideBreakdownMetrics,
    analyze_parameter_sensitivity,
    bootstrap_trade_drawdown,
    rank_candidates,
    split_dataset_chronologically,
)
from bitget_lab.risk import ContractSpec, ExitManagementConfig, StopModelConfig
from bitget_lab.strategies import (
    StagedOptimizationConfig,
    StagedOptimizer,
    StopExitCandidate,
    WalkForwardCandidate,
    WalkForwardConfig,
    WalkForwardRunner,
)

BASE_UTC_MS = 1_767_225_600_000


def _synthetic_bars(n: int = 300) -> list[OHLCVBar]:
    bars: list[OHLCVBar] = []
    px = 100.0
    for i in range(n):
        ts = BASE_UTC_MS + i * ONE_HOUR_MS
        wave = 2.6 * math.sin(i * 0.25) + 1.1 * math.cos(i * 0.11)
        drift = 0.08 if (i // 45) % 2 == 0 else -0.06
        o = px
        c = max(10.0, px + wave + drift)
        h = max(o, c) + 0.9 + 0.3 * abs(math.sin(i * 0.4))
        lo = max(1.0, min(o, c) - 0.9 - 0.3 * abs(math.cos(i * 0.35)))
        vol = 1000.0 + 400.0 * (i % 6) + (2000.0 if i % 11 == 0 else 0.0)
        bars.append(
            OHLCVBar(
                timestamp_ms=ts,
                close_timestamp_ms=ts + ONE_HOUR_MS,
                open=o,
                high=h,
                low=lo,
                close=c,
                volume=vol,
            )
        )
        px = c
    return bars


def _contract() -> ContractSpec:
    return ContractSpec(
        symbol="SOLUSDT",
        tick_size=0.01,
        lot_size=0.01,
        min_qty=0.01,
        min_notional_usdt=5.0,
        max_leverage=20.0,
        maintenance_margin_rate=0.005,
        maker_fee_rate=0.0002,
        taker_fee_rate=0.0006,
    )


def _mock_metrics(
    *,
    trades: int,
    net_usdt: float,
    net_pct: float,
    gross_usdt: float,
    pf: float | None,
    exp_usdt: float,
    exp_r: float,
    dd_pct: float,
    sharpe: float = 1.2,
    min_trades: int = 30,
) -> PerformanceMetrics:
    wins = max(0, int(round(trades * 0.55)))
    losses = max(0, trades - wins)
    return PerformanceMetrics(
        side_scope="COMBINED",
        trades_total=trades,
        open_trades_remaining=0,
        winning_trades=wins,
        losing_trades=losses,
        breakeven_trades=0,
        win_rate_pct=(wins / trades * 100.0) if trades > 0 else 0.0,
        net_return_usdt=net_usdt,
        net_return_pct=net_pct,
        gross_return_usdt=gross_usdt,
        total_fees_usdt=max(0.0, gross_usdt - net_usdt),
        total_slippage_spread_usdt=0.5,
        total_funding_pnl_usdt=0.0,
        profit_factor=pf,
        profit_factor_infinite=False,
        expectancy_usdt=exp_usdt,
        expectancy_r=exp_r,
        max_drawdown_usdt=dd_pct * 100.0,
        max_drawdown_pct=dd_pct,
        max_drawdown_duration_bars=8,
        sharpe_ratio=sharpe,
        sortino_ratio=sharpe * 1.3,
        annualization_convention="test_24_7",
        trades_per_month=15.0,
        exposure_pct=35.0,
        avg_mae_usdt=1.0,
        max_mae_usdt=2.5,
        avg_mfe_usdt=2.0,
        max_mfe_usdt=5.0,
        ambiguous_bars_count=0,
        min_trades_threshold=min_trades,
        insufficient_evidence=trades < min_trades,
    )


def test_chronological_split_60_20_20_and_single_use_holdout_vault() -> None:
    bars = _synthetic_bars(100)
    split = split_dataset_chronologically(
        bars,
        ChronologicalSplitConfig(train_ratio=0.60, validation_ratio=0.20, test_ratio=0.20),
    )

    assert len(split.train_bars) == 60
    assert len(split.validation_bars) == 20
    assert split.holdout_bars_count == 20
    assert len(split.calibration_bars) == 80
    assert split.train_end_timestamp_ms <= split.validation_start_timestamp_ms
    assert split.validation_end_timestamp_ms <= split.holdout_start_timestamp_ms
    assert split.holdout_is_untouched is True

    # Calibration bars strictly exclude holdout bars
    assert split.calibration_bars[-1].close_timestamp_ms <= split.holdout_start_timestamp_ms

    # First unlock succeeds; second unlock raises RuntimeError against data snooping!
    holdout = split.unlock_holdout_for_final_test()
    assert len(holdout) == 20
    assert split.holdout_is_untouched is False
    with pytest.raises(RuntimeError, match="data snooping"):
        split.unlock_holdout_for_final_test()


def test_staged_optimizer_isolates_filters_preserves_holdout_and_blocks_cartesian_explosion() -> (
    None
):
    bars = _synthetic_bars(280)
    split = split_dataset_chronologically(bars)
    profile = load_lab_config().get_profile("research_unconstrained")
    optimizer = StagedOptimizer()

    # Budget guardrail must reject excessive candidate count
    over_budget_cfg = StagedOptimizationConfig(
        strategy_id="S11",
        isolated_filters=("trend_ema200", "rsi_momentum", "adx_regime"),
        max_evaluations_budget=3,
    )
    with pytest.raises(ValueError, match="max_evaluations_budget"):
        optimizer.optimize(
            config=over_budget_cfg,
            split=split,
            contract=_contract(),
            profile=profile,
        )

    staged_cfg = StagedOptimizationConfig(
        strategy_id="S11",
        side_mode="LONG_AND_SHORT",
        timeframe="1H",
        isolated_filters=("rsi_momentum", "volume_confirm"),
        max_promoted_filters_for_pairs=2,
        stop_exit_candidates=(
            StopExitCandidate(
                label="atr2.0_tp2.0r",
                stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                exit_config=ExitManagementConfig(target_r_multiple=2.0),
            ),
            StopExitCandidate(
                label="atr1.5_tp1.5r",
                stop_config=StopModelConfig(mode="atr", atr_multiplier=1.5),
                exit_config=ExitManagementConfig(target_r_multiple=1.5),
            ),
        ),
        ranking_criteria=RankingCriteriaConfig(min_trades=2),
    )

    report = optimizer.optimize(
        config=staged_cfg,
        split=split,
        contract=_contract(),
        profile=profile,
    )

    assert report.holdout_touched_during_optimization is False
    assert split.holdout_is_untouched is True
    assert report.baseline_arm.arm_id == "A_baseline"
    assert len(report.isolated_filter_arms) == 2
    assert len(report.stage2_ranked_candidates) == 2
    assert report.counts.planned == (
        report.counts.executed + report.counts.failed + report.counts.discarded
    )

    # Now evaluate the single selected configuration on the untouched holdout set
    holdout_eval = optimizer.evaluate_final_winner_on_holdout(
        report=report,
        split=split,
        contract=_contract(),
        profile=profile,
        min_trades_threshold=2,
    )
    assert split.holdout_is_untouched is False
    assert holdout_eval.selected_filter_arm_id == report.selected_filter_arm.arm_id

    # Re-running optimization on an already-unlocked split is strictly forbidden
    with pytest.raises(RuntimeError, match="holdout was unlocked"):
        optimizer.optimize(
            config=staged_cfg,
            split=split,
            contract=_contract(),
            profile=profile,
        )


def test_walk_forward_runner_has_zero_temporal_leakage() -> None:
    bars = _synthetic_bars(220)
    profile = load_lab_config().get_profile("research_unconstrained")
    runner = WalkForwardRunner()

    wf_cfg = WalkForwardConfig(
        strategy_id="S11",
        side_mode="LONG_AND_SHORT",
        timeframe="1H",
        train_bars=80,
        oos_bars=40,
        step_bars=40,
        anchored=False,
        candidates=(
            WalkForwardCandidate(
                label="atr2.0_tp2.0r",
                filters=(),
                stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                exit_config=ExitManagementConfig(target_r_multiple=2.0),
            ),
            WalkForwardCandidate(
                label="rsi_atr1.5_tp1.5r",
                filters=("rsi_momentum",),
                stop_config=StopModelConfig(mode="atr", atr_multiplier=1.5),
                exit_config=ExitManagementConfig(target_r_multiple=1.5),
            ),
        ),
        ranking_criteria=RankingCriteriaConfig(min_trades=2),
    )

    rep_a = runner.run(config=wf_cfg, bars=bars, contract=_contract(), profile=profile)
    # Windows: [0..80)->[80..120), [40..120)->[120..160), [80..160)->[160..200)
    assert len(rep_a.windows) == 3
    for win in rep_a.windows:
        assert win.train_end_bar == win.oos_start_bar
        assert win.train_end_ts_ms <= win.oos_start_ts_ms

    # Violently perturb bars from index 120 onward (after window 0's OOS end at 120)
    perturbed = list(bars[:120])
    for i in range(120, len(bars)):
        ts = BASE_UTC_MS + i * ONE_HOUR_MS
        perturbed.append(OHLCVBar(ts, ts + ONE_HOUR_MS, 5000.0, 5200.0, 4800.0, 5100.0, 99999.0))

    rep_b = runner.run(config=wf_cfg, bars=perturbed, contract=_contract(), profile=profile)
    # Window 0 ([0..80) train, [80..120) OOS) MUST be 100% identical (zero future leakage!)
    assert rep_a.windows[0] == rep_b.windows[0]


def test_parameter_sensitivity_detects_isolated_overfitting_peak_vs_plateau() -> None:
    center = _mock_metrics(
        trades=50,
        net_usdt=400.0,
        net_pct=40.0,
        gross_usdt=430.0,
        pf=2.1,
        exp_usdt=8.0,
        exp_r=0.80,
        dd_pct=8.0,
    )
    good_neighbors = [
        (
            "n1",
            _mock_metrics(
                trades=48,
                net_usdt=340.0,
                net_pct=34.0,
                gross_usdt=370.0,
                pf=1.9,
                exp_usdt=7.08,
                exp_r=0.70,
                dd_pct=9.0,
            ),
        ),
        (
            "n2",
            _mock_metrics(
                trades=52,
                net_usdt=360.0,
                net_pct=36.0,
                gross_usdt=390.0,
                pf=1.95,
                exp_usdt=6.92,
                exp_r=0.69,
                dd_pct=8.5,
            ),
        ),
    ]
    plateau = analyze_parameter_sensitivity(
        center_label="atr_2.0", center_metrics=center, neighbors=good_neighbors
    )
    assert plateau.is_isolated_peak is False
    assert plateau.positive_neighbors_ratio == pytest.approx(1.0)

    bad_neighbors = [
        (
            "n1_collapse",
            _mock_metrics(
                trades=45,
                net_usdt=-150.0,
                net_pct=-15.0,
                gross_usdt=-120.0,
                pf=0.7,
                exp_usdt=-3.3,
                exp_r=-0.35,
                dd_pct=22.0,
            ),
        ),
        (
            "n2_collapse",
            _mock_metrics(
                trades=46,
                net_usdt=-90.0,
                net_pct=-9.0,
                gross_usdt=-60.0,
                pf=0.82,
                exp_usdt=-1.95,
                exp_r=-0.20,
                dd_pct=19.0,
            ),
        ),
    ]
    spike = analyze_parameter_sensitivity(
        center_label="atr_2.037", center_metrics=center, neighbors=bad_neighbors
    )
    assert spike.is_isolated_peak is True
    assert "overfitting" in spike.diagnosis.lower()


def test_bootstrap_monte_carlo_drawdown_determinism_and_percentiles() -> None:
    pnls = [4.0, -2.5, 3.5, -3.0, 5.0, -2.0, 2.5, -4.0, 6.0, -1.5, 3.0, -2.0] * 4
    mc1 = bootstrap_trade_drawdown(
        pnls,
        initial_capital_usdt=100.0,
        n_simulations=300,
        seed=123,
        mode="resample_with_replacement",
        max_acceptable_drawdown_pct=15.0,
    )
    mc2 = bootstrap_trade_drawdown(
        pnls,
        initial_capital_usdt=100.0,
        n_simulations=300,
        seed=123,
        mode="resample_with_replacement",
        max_acceptable_drawdown_pct=15.0,
    )
    assert mc1 == mc2  # 100% deterministic with same seed
    assert mc1.methodology_note == MONTE_CARLO_METHODOLOGY_NOTE
    assert 0.0 < mc1.dd_pct_p50 <= mc1.dd_pct_p90 <= mc1.dd_pct_p95 <= mc1.dd_pct_p99
    assert mc1.dd_pct_p99 <= mc1.dd_pct_worst

    # Permutation mode preserves exact total net return across every path while varying drawdown!
    mc_perm = bootstrap_trade_drawdown(
        pnls,
        initial_capital_usdt=100.0,
        n_simulations=100,
        seed=99,
        mode="permutation",
    )
    assert mc_perm.net_return_p05_usdt == pytest.approx(sum(pnls))
    assert mc_perm.net_return_p50_usdt == pytest.approx(sum(pnls))
    assert mc_perm.dd_pct_worst >= mc_perm.dd_pct_p50 > 0.0


def test_multi_criteria_ranking_rejects_gross_only_thin_evidence_and_high_drawdown() -> None:
    criteria = RankingCriteriaConfig(
        min_trades=30,
        min_profit_factor=1.10,
        max_allowed_drawdown_pct=20.0,
    )

    # Candidate 1: Huge GROSS profit (+1200), but NET negative (-50) after fees!
    gross_trap = RankingCandidateInput(
        candidate_id="gross_fee_trap",
        strategy_id="S01",
        side_mode="LONG_AND_SHORT",
        metrics=_mock_metrics(
            trades=120,
            net_usdt=-50.0,
            net_pct=-5.0,
            gross_usdt=1200.0,
            pf=0.92,
            exp_usdt=-0.41,
            exp_r=-0.08,
            dd_pct=14.0,
        ),
    )

    # Candidate 2: Lucky 3-trade fluke (+60% return, PF=5.0, only 3 trades < 30!)
    thin_fluke = RankingCandidateInput(
        candidate_id="thin_3_trade_fluke",
        strategy_id="C24",
        side_mode="LONG",
        metrics=_mock_metrics(
            trades=3,
            net_usdt=600.0,
            net_pct=60.0,
            gross_usdt=605.0,
            pf=5.0,
            exp_usdt=200.0,
            exp_r=2.5,
            dd_pct=3.0,
        ),
    )

    # Candidate 3: High profit (+80%), but reckless 45% drawdown (> 20% limit)
    high_dd = RankingCandidateInput(
        candidate_id="reckless_drawdown",
        strategy_id="S55",
        side_mode="LONG",
        metrics=_mock_metrics(
            trades=45,
            net_usdt=800.0,
            net_pct=80.0,
            gross_usdt=830.0,
            pf=1.6,
            exp_usdt=17.7,
            exp_r=0.55,
            dd_pct=45.0,
        ),
    )

    # Candidate 4: Solid, consistent, balanced LONG & SHORT net winner (+28% net, DD 9%, 60 trades)
    solid_comb = _mock_metrics(
        trades=60,
        net_usdt=280.0,
        net_pct=28.0,
        gross_usdt=310.0,
        pf=1.55,
        exp_usdt=4.66,
        exp_r=0.45,
        dd_pct=9.0,
    )
    solid_long = _mock_metrics(
        trades=30,
        net_usdt=145.0,
        net_pct=14.5,
        gross_usdt=160.0,
        pf=1.58,
        exp_usdt=4.83,
        exp_r=0.46,
        dd_pct=6.0,
    )
    solid_short = _mock_metrics(
        trades=30,
        net_usdt=135.0,
        net_pct=13.5,
        gross_usdt=150.0,
        pf=1.52,
        exp_usdt=4.50,
        exp_r=0.44,
        dd_pct=6.5,
    )
    robust_winner = RankingCandidateInput(
        candidate_id="robust_balanced_winner",
        strategy_id="S15",
        side_mode="LONG_AND_SHORT",
        metrics=solid_comb,
        side_breakdown=SideBreakdownMetrics(
            combined=solid_comb,
            long_only=solid_long,
            short_only=solid_short,
        ),
    )

    ranked = rank_candidates([gross_trap, thin_fluke, high_dd, robust_winner], criteria)

    assert ranked[0].candidate_id == "robust_balanced_winner"
    assert ranked[0].rank == 1
    assert ranked[0].eligible is True
    assert ranked[0].side_consistency_component > 0.0

    by_id = {r.candidate_id: r for r in ranked}
    assert by_id["gross_fee_trap"].eligible is False
    assert "NON_POSITIVE_NET_EXPECTANCY" in by_id["gross_fee_trap"].disqualification_reasons
    assert by_id["thin_3_trade_fluke"].eligible is False
    assert by_id["thin_3_trade_fluke"].insufficient_evidence is True
    assert "INSUFFICIENT_TRADES" in by_id["thin_3_trade_fluke"].disqualification_reasons
    assert by_id["reckless_drawdown"].eligible is False
    assert "EXCESSIVE_DRAWDOWN" in by_id["reckless_drawdown"].disqualification_reasons
