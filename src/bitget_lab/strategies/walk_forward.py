"""Moving-window causal Walk-Forward validation engine (zero temporal leakage)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, Field

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.candles import CandlePatternConfig
from bitget_lab.catalog import AccountProfile
from bitget_lab.engine import ExecutionConfig, FundingEvent, OHLCVBar, SimulatedExecutionEngine
from bitget_lab.metrics import (
    BatchExecutionCounts,
    PerformanceMetrics,
    RankingCandidateInput,
    RankingCriteriaConfig,
    rank_candidates,
)
from bitget_lab.risk import ContractSpec, ExitManagementConfig, StopModelConfig
from bitget_lab.strategies.filters import FilterName
from bitget_lab.strategies.signals import SideMode
from bitget_lab.strategies.staged_optimizer import simulate_subwindow_causally


class WalkForwardCandidate(BaseModel):
    """Single candidate parameter set evaluated inside each past walk-forward window."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    label: str = Field(min_length=1)
    filters: tuple[FilterName, ...] = ()
    stop_config: StopModelConfig = Field(default_factory=StopModelConfig)
    exit_config: ExitManagementConfig = Field(default_factory=ExitManagementConfig)


def default_walk_forward_candidates() -> tuple[WalkForwardCandidate, ...]:
    """Default bounded candidate set for walk-forward validation."""
    return (
        WalkForwardCandidate(
            label="base_atr2.0_tp2.0r",
            filters=(),
            stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
            exit_config=ExitManagementConfig(target_r_multiple=2.0),
        ),
        WalkForwardCandidate(
            label="ema200_atr2.0_tp2.0r",
            filters=("trend_ema200",),
            stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
            exit_config=ExitManagementConfig(target_r_multiple=2.0),
        ),
        WalkForwardCandidate(
            label="base_atr1.5_tp1.5r",
            filters=(),
            stop_config=StopModelConfig(mode="atr", atr_multiplier=1.5),
            exit_config=ExitManagementConfig(target_r_multiple=1.5),
        ),
    )


class WalkForwardConfig(BaseModel):
    """Configuration for rolling or anchored causal walk-forward validation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    strategy_id: str = Field(min_length=3)
    side_mode: SideMode = "LONG_AND_SHORT"
    timeframe: str = Field(default="1H", min_length=2)
    train_bars: int = Field(ge=10)
    oos_bars: int = Field(ge=5)
    step_bars: int | None = Field(default=None, ge=1)
    anchored: bool = False
    candidates: tuple[WalkForwardCandidate, ...] = Field(
        default_factory=default_walk_forward_candidates
    )
    ranking_criteria: RankingCriteriaConfig = Field(default_factory=RankingCriteriaConfig)
    execution_config: ExecutionConfig = Field(default_factory=ExecutionConfig)


class WalkForwardWindowResult(BaseModel):
    """In-sample selection and subsequent unseen out-of-sample result for one window."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    window_index: int = Field(ge=0)
    train_start_bar: int = Field(ge=0)
    train_end_bar: int = Field(gt=0)
    oos_start_bar: int = Field(gt=0)
    oos_end_bar: int = Field(gt=0)
    train_start_ts_ms: int
    train_end_ts_ms: int
    oos_start_ts_ms: int
    oos_end_ts_ms: int
    selected_candidate_label: str
    train_composite_score: float
    train_metrics: PerformanceMetrics
    oos_metrics: PerformanceMetrics


class WalkForwardReport(BaseModel):
    """Aggregated out-of-sample report across all chronological walk-forward windows."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    strategy_id: str
    side_mode: SideMode
    timeframe: str
    profile_id: str
    windows: tuple[WalkForwardWindowResult, ...]
    counts: BatchExecutionCounts
    oos_total_trades: int = Field(ge=0)
    oos_combined_net_return_usdt: float
    oos_combined_net_return_pct: float
    oos_positive_windows_ratio: float = Field(ge=0.0, le=1.0)
    parameter_stability_ratio: float = Field(ge=0.0, le=1.0)


class WalkForwardRunner:
    """Executes rolling/anchored walk-forward optimization without temporal leakage."""

    def __init__(self, *, candle_config: CandlePatternConfig | None = None) -> None:
        if LIVE_TRADING_ENABLED:
            raise RuntimeError("Live trading is permanently disabled in bitget-ai-trader-lab.")
        self.candle_config = candle_config or CandlePatternConfig()

    def run(
        self,
        *,
        config: WalkForwardConfig,
        bars: Sequence[OHLCVBar],
        contract: ContractSpec,
        profile: AccountProfile,
        htf_bars: Sequence[OHLCVBar] | None = None,
        funding_events: Sequence[FundingEvent] = (),
    ) -> WalkForwardReport:
        """Step chronologically through windows, optimizing strictly in the past."""
        if LIVE_TRADING_ENABLED or config.execution_config.live_trading_enabled:
            raise RuntimeError("Live trading is permanently disabled in bitget-ai-trader-lab.")
        if not config.candidates:
            raise ValueError("WalkForwardConfig.candidates cannot be empty.")

        n = len(bars)
        min_needed = config.train_bars + config.oos_bars
        if n < min_needed:
            raise ValueError(
                f"Walk-forward requires at least train_bars + oos_bars = {min_needed} bars, "
                f"got {n}."
            )

        for idx in range(1, n):
            if bars[idx].timestamp_ms < bars[idx - 1].close_timestamp_ms:
                raise ValueError(f"Non-monotonic bar timestamps at index {idx}.")

        step = config.step_bars or config.oos_bars
        engine = SimulatedExecutionEngine(
            contract=contract,
            profile=profile,
            config=config.execution_config,
        )

        cand_by_label = {c.label: c for c in config.candidates}
        windows: list[WalkForwardWindowResult] = []
        planned = 0
        executed = 0
        failed = 0
        discarded = 0

        cursor = 0
        win_idx = 0
        while cursor + config.train_bars + config.oos_bars <= n:
            train_start = 0 if config.anchored else cursor
            train_end = cursor + config.train_bars
            oos_start = train_end
            oos_end = oos_start + config.oos_bars

            # Causal boundary check: train ends strictly at or before OOS starts
            if bars[train_end - 1].close_timestamp_ms > bars[oos_start].timestamp_ms:
                raise ValueError("Temporal overlap between walk-forward train and OOS slices.")

            # 1. Optimize strictly on past closed bars `bars[:train_end]` (OOS bars excluded!)
            train_prefix = bars[:train_end]
            train_inputs: list[RankingCandidateInput] = []
            train_metrics_by_label: dict[str, PerformanceMetrics] = {}

            for cand in config.candidates:
                planned += 1
                t_m, t_sb = simulate_subwindow_causally(
                    engine=engine,
                    strategy_id=config.strategy_id,
                    side_mode=config.side_mode,
                    timeframe=config.timeframe,
                    prefix_bars=train_prefix,
                    window_start_idx=train_start,
                    filters=cand.filters,
                    stop_config=cand.stop_config,
                    exit_config=cand.exit_config,
                    min_trades_threshold=config.ranking_criteria.min_trades,
                    htf_bars=htf_bars,
                    funding_events=funding_events,
                    candle_config=self.candle_config,
                )
                executed += 1
                train_metrics_by_label[cand.label] = t_m
                train_inputs.append(
                    RankingCandidateInput(
                        candidate_id=cand.label,
                        strategy_id=config.strategy_id,
                        side_mode=config.side_mode,
                        metrics=t_m,
                        side_breakdown=t_sb,
                    )
                )

            ranked_train = rank_candidates(train_inputs, config.ranking_criteria)
            best_entry = ranked_train[0]
            chosen = cand_by_label[best_entry.candidate_id]

            # 2. Execute ONLY the selected candidate on unseen OOS window [oos_start, oos_end)
            planned += 1
            oos_prefix = bars[:oos_end]
            oos_m, _ = simulate_subwindow_causally(
                engine=engine,
                strategy_id=config.strategy_id,
                side_mode=config.side_mode,
                timeframe=config.timeframe,
                prefix_bars=oos_prefix,
                window_start_idx=oos_start,
                filters=chosen.filters,
                stop_config=chosen.stop_config,
                exit_config=chosen.exit_config,
                min_trades_threshold=max(1, config.ranking_criteria.min_trades // 3),
                htf_bars=htf_bars,
                funding_events=funding_events,
                candle_config=self.candle_config,
            )
            executed += 1

            windows.append(
                WalkForwardWindowResult(
                    window_index=win_idx,
                    train_start_bar=train_start,
                    train_end_bar=train_end,
                    oos_start_bar=oos_start,
                    oos_end_bar=oos_end,
                    train_start_ts_ms=bars[train_start].timestamp_ms,
                    train_end_ts_ms=bars[train_end - 1].close_timestamp_ms,
                    oos_start_ts_ms=bars[oos_start].timestamp_ms,
                    oos_end_ts_ms=bars[oos_end - 1].close_timestamp_ms,
                    selected_candidate_label=chosen.label,
                    train_composite_score=best_entry.composite_score,
                    train_metrics=train_metrics_by_label[chosen.label],
                    oos_metrics=oos_m,
                )
            )
            cursor += step
            win_idx += 1

        total_wins = len(windows)
        oos_trades = sum(w.oos_metrics.trades_total for w in windows)
        oos_net_usdt = sum(w.oos_metrics.net_return_usdt for w in windows)
        oos_net_pct = (
            (oos_net_usdt / profile.capital_usdt) * 100.0 if profile.capital_usdt > 0.0 else 0.0
        )
        pos_win_ratio = (
            sum(1 for w in windows if w.oos_metrics.net_return_usdt > 0.0) / total_wins
            if total_wins > 0
            else 0.0
        )

        selected_labels = [w.selected_candidate_label for w in windows]
        most_common_freq = Counter(selected_labels).most_common(1)[0][1] if selected_labels else 0
        stability_ratio = (most_common_freq / total_wins) if total_wins > 0 else 0.0

        return WalkForwardReport(
            strategy_id=config.strategy_id,
            side_mode=config.side_mode,
            timeframe=config.timeframe,
            profile_id=profile.id,
            windows=tuple(windows),
            counts=BatchExecutionCounts(
                planned=planned,
                executed=executed,
                failed=failed,
                discarded=discarded,
            ),
            oos_total_trades=oos_trades,
            oos_combined_net_return_usdt=oos_net_usdt,
            oos_combined_net_return_pct=oos_net_pct,
            oos_positive_windows_ratio=pos_win_ratio,
            parameter_stability_ratio=stability_ratio,
        )
