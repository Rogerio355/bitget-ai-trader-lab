"""Controlled staged optimizer comparing isolated filters vs baseline without touching holdout."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from itertools import combinations
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.candles import CandlePatternConfig
from bitget_lab.catalog import AccountProfile, StrategyRegistry
from bitget_lab.engine import (
    EntrySignal,
    ExecutionConfig,
    ExitSignal,
    FundingEvent,
    OHLCVBar,
    SimulatedExecutionEngine,
)
from bitget_lab.metrics import (
    BatchExecutionCounts,
    ChronologicalDatasetSplit,
    PerformanceMetrics,
    RankedStrategyEntry,
    RankingCandidateInput,
    RankingCriteriaConfig,
    SideBreakdownMetrics,
    compute_performance_metrics,
    compute_side_breakdown,
    evaluate_candidate_score,
    rank_candidates,
)
from bitget_lab.risk import ContractSpec, ExitManagementConfig, StopModelConfig
from bitget_lab.strategies.filters import (
    ALL_SINGLE_FILTERS,
    FilterArmSpec,
    FilterName,
    apply_confluence_filters,
)
from bitget_lab.strategies.signals import SideMode, generate_strategy_signals


class StopExitCandidate(BaseModel):
    """Named pair of stop and exit management configurations for Stage 2 optimization."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    label: str = Field(min_length=1)
    stop_config: StopModelConfig = Field(default_factory=StopModelConfig)
    exit_config: ExitManagementConfig = Field(default_factory=ExitManagementConfig)


def default_staged_stop_exit_candidates() -> tuple[StopExitCandidate, ...]:
    """Bounded default Stage 2 risk/exit candidates (no Cartesian explosion)."""
    return (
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
        StopExitCandidate(
            label="atr2.5_tp3.0r",
            stop_config=StopModelConfig(mode="atr", atr_multiplier=2.5),
            exit_config=ExitManagementConfig(target_r_multiple=3.0),
        ),
        StopExitCandidate(
            label="atr2.0_trail2.0",
            stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
            exit_config=ExitManagementConfig(
                target_r_multiple=None,
                trailing_atr_multiplier=2.0,
            ),
        ),
    )


class StagedOptimizationConfig(BaseModel):
    """Bounded staged optimization configuration (prevents blind Cartesian searches)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    strategy_id: str = Field(min_length=3)
    side_mode: SideMode = "LONG_AND_SHORT"
    timeframe: str = Field(default="1H", min_length=2)
    htf_timeframe: str | None = None
    isolated_filters: tuple[FilterName, ...] = ALL_SINGLE_FILTERS
    max_promoted_filters_for_pairs: int = Field(default=2, ge=0, le=3)
    stop_exit_candidates: tuple[StopExitCandidate, ...] = Field(
        default_factory=default_staged_stop_exit_candidates
    )
    ranking_criteria: RankingCriteriaConfig = Field(default_factory=RankingCriteriaConfig)
    execution_config: ExecutionConfig = Field(default_factory=ExecutionConfig)
    max_evaluations_budget: int = Field(default=50, ge=2, le=200)


class FilterArmEvaluation(BaseModel):
    """Comparison of one filter arm (isolated or 2-filter pair) against baseline."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    arm_id: str
    filters: tuple[FilterName, ...]
    train_metrics: PerformanceMetrics
    validation_metrics: PerformanceMetrics
    validation_score: float
    delta_score_vs_baseline: float
    added_net_value: bool


class StagedOptimizationReport(BaseModel):
    """Complete Stage 1 (filters) + Stage 2 (stops/targets) calibration report."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    strategy_id: str
    side_mode: SideMode
    timeframe: str
    profile_id: str
    counts: BatchExecutionCounts
    baseline_arm: FilterArmEvaluation
    isolated_filter_arms: tuple[FilterArmEvaluation, ...]
    paired_filter_arms: tuple[FilterArmEvaluation, ...]
    selected_filter_arm: FilterArmEvaluation
    stage2_ranked_candidates: tuple[RankedStrategyEntry, ...]
    selected_stop_exit: StopExitCandidate
    holdout_touched_during_optimization: Literal[False] = False


class LockedHoldoutEvaluation(BaseModel):
    """Single-shot evaluation of the selected staged configuration on untouched holdout data."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    strategy_id: str
    side_mode: SideMode
    selected_filter_arm_id: str
    selected_filters: tuple[FilterName, ...]
    selected_stop_exit_label: str
    holdout_metrics: PerformanceMetrics
    holdout_side_breakdown: SideBreakdownMetrics


def simulate_subwindow_causally(
    *,
    engine: SimulatedExecutionEngine,
    strategy_id: str,
    side_mode: SideMode,
    timeframe: str,
    prefix_bars: Sequence[OHLCVBar],
    window_start_idx: int,
    filters: Sequence[FilterName],
    stop_config: StopModelConfig,
    exit_config: ExitManagementConfig,
    min_trades_threshold: int,
    htf_bars: Sequence[OHLCVBar] | None = None,
    funding_events: Sequence[FundingEvent] = (),
    candle_config: CandlePatternConfig | None = None,
) -> tuple[PerformanceMetrics, SideBreakdownMetrics]:
    """Simulate `prefix_bars[window_start_idx:]` with causal warmup from `[:window_start_idx]`.

    Because `prefix_bars` stops at the end of the target slice, zero future bars beyond
    the slice exist. Indicators warm up causally on `prefix_bars[:window_start_idx]`, while
    only signals emitted inside `[window_start_idx, len(prefix_bars))` are executed.
    """
    end_idx = len(prefix_bars)
    window_bars = prefix_bars[window_start_idx:end_idx]
    if not window_bars:
        raise ValueError("Window slice cannot be empty.")

    clipped_htf = (
        tuple(hb for hb in htf_bars if hb.close_timestamp_ms <= window_bars[-1].close_timestamp_ms)
        if htf_bars is not None
        else None
    )

    entries, exits = generate_strategy_signals(
        strategy_id=strategy_id,
        bars=prefix_bars,
        side_mode=side_mode,
        htf_bars=clipped_htf,
        stop_config=stop_config,
        exit_config=exit_config,
        candle_config=candle_config,
    )
    entries = apply_confluence_filters(entries, prefix_bars, filters)

    shifted_entries: list[EntrySignal] = [
        replace(s, signal_bar_index=s.signal_bar_index - window_start_idx)
        for s in entries
        if window_start_idx <= s.signal_bar_index < end_idx
    ]
    shifted_exits: list[ExitSignal] = [
        replace(x, signal_bar_index=x.signal_bar_index - window_start_idx)
        for x in exits
        if window_start_idx <= x.signal_bar_index < end_idx
    ]

    win_start_ts = window_bars[0].timestamp_ms
    win_end_ts = window_bars[-1].close_timestamp_ms
    win_funding = [
        fev for fev in funding_events if win_start_ts <= fev.timestamp_ms < win_end_ts
    ]

    sim = engine.run(
        window_bars,
        entry_signals=shifted_entries,
        exit_signals=shifted_exits,
        funding_events=win_funding,
    )
    side_filter = None if side_mode == "LONG_AND_SHORT" else side_mode
    primary = compute_performance_metrics(
        sim,
        timeframe=timeframe,
        bars_count=len(window_bars),
        side_filter=side_filter,
        min_trades_threshold=min_trades_threshold,
    )
    breakdown = compute_side_breakdown(
        sim,
        timeframe=timeframe,
        bars_count=len(window_bars),
        min_trades_threshold=min_trades_threshold,
    )
    return primary, breakdown


class StagedOptimizer:
    """Two-stage controlled optimizer (Stage 1: isolated filters; Stage 2: stops & exits)."""

    def __init__(
        self,
        *,
        registry: StrategyRegistry | None = None,
        candle_config: CandlePatternConfig | None = None,
    ) -> None:
        if LIVE_TRADING_ENABLED:
            raise RuntimeError("Live trading is permanently disabled in bitget-ai-trader-lab.")
        self.registry = registry or StrategyRegistry.from_json_file()
        self.candle_config = candle_config or CandlePatternConfig()

    def optimize(
        self,
        *,
        config: StagedOptimizationConfig,
        split: ChronologicalDatasetSplit,
        contract: ContractSpec,
        profile: AccountProfile,
        htf_bars: Sequence[OHLCVBar] | None = None,
        funding_events: Sequence[FundingEvent] = (),
    ) -> StagedOptimizationReport:
        """Run Stage 1 + Stage 2 calibration on train/validation ONLY (holdout stays untouched)."""
        if LIVE_TRADING_ENABLED or config.execution_config.live_trading_enabled:
            raise RuntimeError("Live trading is permanently disabled in bitget-ai-trader-lab.")
        if not split.holdout_is_untouched:
            raise RuntimeError("Cannot run optimization on a dataset whose holdout was unlocked.")
        if not config.stop_exit_candidates:
            raise ValueError("stop_exit_candidates cannot be empty.")

        max_pairs = (
            config.max_promoted_filters_for_pairs
            * (config.max_promoted_filters_for_pairs - 1)
            // 2
        )
        worst_case_evals = (
            1 + len(config.isolated_filters) + max_pairs + len(config.stop_exit_candidates)
        )
        if worst_case_evals > config.max_evaluations_budget:
            raise ValueError(
                f"Planned staged evaluations ({worst_case_evals}) exceed "
                f"max_evaluations_budget ({config.max_evaluations_budget}). "
                "Refusing blind combinatorial search."
            )

        template = self.registry.get(config.strategy_id)
        if config.side_mode == "LONG" and not template.supports_long:
            raise ValueError(f"Strategy {template.id} does not support LONG.")
        if config.side_mode == "SHORT" and not template.supports_short:
            raise ValueError(f"Strategy {template.id} does not support SHORT.")

        engine = SimulatedExecutionEngine(
            contract=contract,
            profile=profile,
            config=config.execution_config,
        )

        train_bars = split.train_bars
        cal_bars = split.calibration_bars  # Strictly train + validation (excludes holdout!)
        val_start_idx = len(train_bars)

        planned = 0
        executed = 0
        failed = 0
        discarded = 0

        ref_stop = config.stop_exit_candidates[0].stop_config
        ref_exit = config.stop_exit_candidates[0].exit_config

        def _eval_filter_arm(
            spec: FilterArmSpec,
            baseline_score: float | None,
        ) -> FilterArmEvaluation:
            nonlocal planned, executed
            planned += 1
            t_metrics, _ = simulate_subwindow_causally(
                engine=engine,
                strategy_id=config.strategy_id,
                side_mode=config.side_mode,
                timeframe=config.timeframe,
                prefix_bars=train_bars,
                window_start_idx=0,
                filters=spec.filters,
                stop_config=ref_stop,
                exit_config=ref_exit,
                min_trades_threshold=config.ranking_criteria.min_trades,
                htf_bars=htf_bars,
                funding_events=funding_events,
                candle_config=self.candle_config,
            )
            v_metrics, v_breakdown = simulate_subwindow_causally(
                engine=engine,
                strategy_id=config.strategy_id,
                side_mode=config.side_mode,
                timeframe=config.timeframe,
                prefix_bars=cal_bars,
                window_start_idx=val_start_idx,
                filters=spec.filters,
                stop_config=ref_stop,
                exit_config=ref_exit,
                min_trades_threshold=config.ranking_criteria.min_trades,
                htf_bars=htf_bars,
                funding_events=funding_events,
                candle_config=self.candle_config,
            )
            executed += 1
            scored = evaluate_candidate_score(
                RankingCandidateInput(
                    candidate_id=spec.arm_id,
                    strategy_id=config.strategy_id,
                    side_mode=config.side_mode,
                    metrics=v_metrics,
                    train_metrics=t_metrics,
                    side_breakdown=v_breakdown,
                ),
                config.ranking_criteria,
            )
            v_score = scored.composite_score
            base_s = v_score if baseline_score is None else baseline_score
            delta = v_score - base_s
            return FilterArmEvaluation(
                arm_id=spec.arm_id,
                filters=spec.filters,
                train_metrics=t_metrics,
                validation_metrics=v_metrics,
                validation_score=v_score,
                delta_score_vs_baseline=delta,
                added_net_value=delta > 1e-9,
            )

        # Stage 1A: Unfiltered baseline
        baseline_eval = _eval_filter_arm(FilterArmSpec("A_baseline", ()), baseline_score=None)

        # Stage 1B: Compare each single confluence filter ISOLATED against baseline
        isolated_evals: list[FilterArmEvaluation] = []
        for fname in config.isolated_filters:
            arm_eval = _eval_filter_arm(
                FilterArmSpec(f"iso_{fname}", (fname,)),
                baseline_score=baseline_eval.validation_score,
            )
            isolated_evals.append(arm_eval)

        # Stage 1C: Only promote isolated filters that added net value for limited 2-filter pairs
        improving = sorted(
            (e for e in isolated_evals if e.added_net_value),
            key=lambda e: -e.validation_score,
        )
        promoted = improving[: config.max_promoted_filters_for_pairs]

        paired_evals: list[FilterArmEvaluation] = []
        if len(promoted) >= 2:
            for a, b in combinations(promoted, 2):
                pair_filters = (a.filters[0], b.filters[0])
                pair_id = f"pair_{pair_filters[0]}__{pair_filters[1]}"
                paired_evals.append(
                    _eval_filter_arm(
                        FilterArmSpec(pair_id, pair_filters),
                        baseline_score=baseline_eval.validation_score,
                    )
                )
        elif config.max_promoted_filters_for_pairs >= 2:
            # Record skipped pair combinations honestly as discarded (failed to beat baseline)
            planned += 1
            discarded += 1

        all_arms = [baseline_eval, *isolated_evals, *paired_evals]
        selected_arm = max(all_arms, key=lambda e: (e.validation_score, -len(e.filters)))

        # Stage 2: Optimize stop/exit management on the selected filter arm
        stage2_inputs: list[RankingCandidateInput] = []
        cand_by_id: dict[str, StopExitCandidate] = {}
        for cand in config.stop_exit_candidates:
            planned += 1
            cand_by_id[cand.label] = cand
            # Note: C01–C51 candlestick templates define explicit pattern stops;
            # candlestick signal generators override stop_config to explicit stops cleanly.
            t_m, _ = simulate_subwindow_causally(
                engine=engine,
                strategy_id=config.strategy_id,
                side_mode=config.side_mode,
                timeframe=config.timeframe,
                prefix_bars=train_bars,
                window_start_idx=0,
                filters=selected_arm.filters,
                stop_config=cand.stop_config,
                exit_config=cand.exit_config,
                min_trades_threshold=config.ranking_criteria.min_trades,
                htf_bars=htf_bars,
                funding_events=funding_events,
                candle_config=self.candle_config,
            )
            v_m, v_sb = simulate_subwindow_causally(
                engine=engine,
                strategy_id=config.strategy_id,
                side_mode=config.side_mode,
                timeframe=config.timeframe,
                prefix_bars=cal_bars,
                window_start_idx=val_start_idx,
                filters=selected_arm.filters,
                stop_config=cand.stop_config,
                exit_config=cand.exit_config,
                min_trades_threshold=config.ranking_criteria.min_trades,
                htf_bars=htf_bars,
                funding_events=funding_events,
                candle_config=self.candle_config,
            )
            executed += 1
            stage2_inputs.append(
                RankingCandidateInput(
                    candidate_id=cand.label,
                    strategy_id=config.strategy_id,
                    side_mode=config.side_mode,
                    metrics=v_m,
                    train_metrics=t_m,
                    side_breakdown=v_sb,
                )
            )

        ranked_stage2 = rank_candidates(stage2_inputs, config.ranking_criteria)
        winner_stop_exit = cand_by_id[ranked_stage2[0].candidate_id]

        assert split.holdout_is_untouched, "Holdout test set must remain untouched!"
        return StagedOptimizationReport(
            strategy_id=config.strategy_id,
            side_mode=config.side_mode,
            timeframe=config.timeframe,
            profile_id=profile.id,
            counts=BatchExecutionCounts(
                planned=planned,
                executed=executed,
                failed=failed,
                discarded=discarded,
            ),
            baseline_arm=baseline_eval,
            isolated_filter_arms=tuple(isolated_evals),
            paired_filter_arms=tuple(paired_evals),
            selected_filter_arm=selected_arm,
            stage2_ranked_candidates=ranked_stage2,
            selected_stop_exit=winner_stop_exit,
            holdout_touched_during_optimization=False,
        )

    def evaluate_final_winner_on_holdout(
        self,
        *,
        report: StagedOptimizationReport,
        split: ChronologicalDatasetSplit,
        contract: ContractSpec,
        profile: AccountProfile,
        execution_config: ExecutionConfig | None = None,
        min_trades_threshold: int = 30,
        htf_bars: Sequence[OHLCVBar] | None = None,
        funding_events: Sequence[FundingEvent] = (),
    ) -> LockedHoldoutEvaluation:
        """Unlock the untouched holdout set ONCE and evaluate the final chosen configuration."""
        holdout_bars = split.unlock_holdout_for_final_test()
        cal_bars = split.calibration_bars
        full_bars = cal_bars + holdout_bars
        holdout_start_idx = len(cal_bars)

        engine = SimulatedExecutionEngine(
            contract=contract,
            profile=profile,
            config=execution_config or ExecutionConfig(),
        )
        h_metrics, h_breakdown = simulate_subwindow_causally(
            engine=engine,
            strategy_id=report.strategy_id,
            side_mode=report.side_mode,
            timeframe=report.timeframe,
            prefix_bars=full_bars,
            window_start_idx=holdout_start_idx,
            filters=report.selected_filter_arm.filters,
            stop_config=report.selected_stop_exit.stop_config,
            exit_config=report.selected_stop_exit.exit_config,
            min_trades_threshold=min_trades_threshold,
            htf_bars=htf_bars,
            funding_events=funding_events,
            candle_config=self.candle_config,
        )
        return LockedHoldoutEvaluation(
            strategy_id=report.strategy_id,
            side_mode=report.side_mode,
            selected_filter_arm_id=report.selected_filter_arm.arm_id,
            selected_filters=report.selected_filter_arm.filters,
            selected_stop_exit_label=report.selected_stop_exit.label,
            holdout_metrics=h_metrics,
            holdout_side_breakdown=h_breakdown,
        )
