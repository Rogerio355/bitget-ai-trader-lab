"""Batch baseline backtest orchestrator with explicit planned/executed/failed/discarded counts."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.candles import CandlePatternConfig
from bitget_lab.catalog import AccountProfile, StrategyRegistry
from bitget_lab.data.quality import TIMEFRAME_MINUTES
from bitget_lab.engine import ExecutionConfig, FundingEvent, OHLCVBar, SimulatedExecutionEngine
from bitget_lab.metrics import (
    BacktestRunRow,
    BatchBacktestReport,
    BatchExecutionCounts,
    RunMetadata,
    compute_parameters_hash,
    compute_performance_metrics,
    export_batch_report,
    resolve_git_commit_sha,
    utc_now_iso,
)
from bitget_lab.risk import ContractSpec, ExitManagementConfig, StopModelConfig
from bitget_lab.strategies.signals import (
    SideMode,
    default_parameters_for_strategy,
    generate_strategy_signals,
)


class BaselineBatchConfig(BaseModel):
    """Configuration for a reproducible batch of baseline strategy backtests."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    strategy_ids: tuple[str, ...]
    side_modes: tuple[SideMode, ...] = ("LONG", "SHORT", "LONG_AND_SHORT")
    timeframe: str = Field(min_length=2)
    htf_timeframe: str | None = None
    data_source: str = Field(default="local_cache_or_synthetic", min_length=1)
    stop_config: StopModelConfig = Field(default_factory=StopModelConfig)
    exit_config: ExitManagementConfig = Field(default_factory=ExitManagementConfig)
    execution_config: ExecutionConfig = Field(default_factory=ExecutionConfig)
    min_trades_threshold: int = Field(default=30, ge=1)
    run_id: str | None = None


class BaselineBatchRunner:
    """Executes deterministic baseline backtests in batches with full accounting and provenance."""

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

    def run_batch(
        self,
        *,
        config: BaselineBatchConfig,
        contract: ContractSpec,
        profile: AccountProfile,
        bars: Sequence[OHLCVBar],
        htf_bars: Sequence[OHLCVBar] | None = None,
        funding_events: Sequence[FundingEvent] = (),
        output_dir: Path | str | None = None,
    ) -> tuple[BatchBacktestReport, tuple[Path, Path] | None]:
        """Run planned baseline configurations and optionally export CSV/JSON reports."""
        if LIVE_TRADING_ENABLED or config.execution_config.live_trading_enabled:
            raise RuntimeError("Live trading is permanently disabled in bitget-ai-trader-lab.")

        planned = 0
        executed = 0
        failed = 0
        discarded = 0
        rows: list[BacktestRunRow] = []

        engine = SimulatedExecutionEngine(
            contract=contract,
            profile=profile,
            config=config.execution_config,
        )

        for strategy_id in config.strategy_ids:
            if strategy_id not in self.registry:
                for side_mode in config.side_modes:
                    planned += 1
                    failed += 1
                    rows.append(
                        BacktestRunRow(
                            strategy_id=strategy_id,
                            strategy_name="UNKNOWN",
                            family="UNKNOWN",
                            timeframe_scope="UNKNOWN",
                            side_mode=side_mode,
                            timeframe=config.timeframe,
                            htf_timeframe=config.htf_timeframe,
                            symbol=contract.symbol,
                            profile_id=profile.id,
                            status="failed",
                            status_reason=f"Strategy ID '{strategy_id}' not found in registry.",
                        )
                    )
                continue

            template = self.registry.get(strategy_id)
            params: dict[str, Any] = {
                **default_parameters_for_strategy(strategy_id),
                "stop_mode": config.stop_config.mode,
                "target_r": config.exit_config.target_r_multiple,
            }

            for side_mode in config.side_modes:
                planned += 1
                discard_reason = self._check_discard_reason(
                    template_supports_long=template.supports_long,
                    template_supports_short=template.supports_short,
                    is_mtf=template.is_mtf,
                    side_mode=side_mode,
                    timeframe=config.timeframe,
                    htf_timeframe=config.htf_timeframe,
                    htf_bars=htf_bars,
                )
                if discard_reason is not None:
                    discarded += 1
                    rows.append(
                        BacktestRunRow(
                            strategy_id=template.id,
                            strategy_name=template.name,
                            family=template.family,
                            timeframe_scope=template.timeframe_scope,
                            side_mode=side_mode,
                            timeframe=config.timeframe,
                            htf_timeframe=config.htf_timeframe if template.is_mtf else None,
                            symbol=contract.symbol,
                            profile_id=profile.id,
                            status="discarded",
                            status_reason=discard_reason,
                            parameters=params,
                            metrics=None,
                        )
                    )
                    continue

                try:
                    entry_sigs, exit_sigs = generate_strategy_signals(
                        strategy_id=template.id,
                        bars=bars,
                        side_mode=side_mode,
                        htf_bars=htf_bars if template.is_mtf else None,
                        stop_config=config.stop_config,
                        exit_config=config.exit_config,
                        candle_config=self.candle_config,
                    )
                    sim = engine.run(
                        bars,
                        entry_signals=entry_sigs,
                        exit_signals=exit_sigs,
                        funding_events=funding_events,
                    )
                    side_filter = None if side_mode == "LONG_AND_SHORT" else side_mode
                    metrics = compute_performance_metrics(
                        sim,
                        timeframe=config.timeframe,
                        bars_count=len(bars),
                        side_filter=side_filter,
                        min_trades_threshold=config.min_trades_threshold,
                    )
                except Exception as exc:
                    failed += 1
                    rows.append(
                        BacktestRunRow(
                            strategy_id=template.id,
                            strategy_name=template.name,
                            family=template.family,
                            timeframe_scope=template.timeframe_scope,
                            side_mode=side_mode,
                            timeframe=config.timeframe,
                            htf_timeframe=config.htf_timeframe if template.is_mtf else None,
                            symbol=contract.symbol,
                            profile_id=profile.id,
                            status="failed",
                            status_reason=str(exc),
                            parameters=params,
                            metrics=None,
                        )
                    )
                    continue

                executed += 1
                rows.append(
                    BacktestRunRow(
                        strategy_id=template.id,
                        strategy_name=template.name,
                        family=template.family,
                        timeframe_scope=template.timeframe_scope,
                        side_mode=side_mode,
                        timeframe=config.timeframe,
                        htf_timeframe=config.htf_timeframe if template.is_mtf else None,
                        symbol=contract.symbol,
                        profile_id=profile.id,
                        status="executed",
                        status_reason="ok",
                        parameters=params,
                        metrics=metrics,
                    )
                )

        params_hash = compute_parameters_hash(
            {
                "config": config.model_dump(mode="json"),
                "profile": profile.model_dump(mode="json"),
                "contract": contract.model_dump(mode="json"),
            }
        )
        run_id = config.run_id or f"{contract.symbol.lower()}_{config.timeframe}_{params_hash[:8]}"
        metadata = RunMetadata(
            run_id=run_id,
            generated_at_utc=utc_now_iso(),
            git_commit_sha=resolve_git_commit_sha(),
            data_source=config.data_source,
            symbol=contract.symbol,
            timeframe=config.timeframe,
            htf_timeframe=config.htf_timeframe,
            start_timestamp_ms=bars[0].timestamp_ms if bars else None,
            end_timestamp_ms=bars[-1].close_timestamp_ms if bars else None,
            bars_count=len(bars),
            profile_id=profile.id,
            profile_is_fictitious_sampling=profile.is_fictitious_sampling,
            parameters_hash=params_hash,
        )
        counts = BatchExecutionCounts(
            planned=planned,
            executed=executed,
            failed=failed,
            discarded=discarded,
        )
        report = BatchBacktestReport(metadata=metadata, counts=counts, rows=tuple(rows))

        exported: tuple[Path, Path] | None = None
        if output_dir is not None:
            exported = export_batch_report(report, output_dir=output_dir)

        return report, exported

    def _check_discard_reason(
        self,
        *,
        template_supports_long: bool,
        template_supports_short: bool,
        is_mtf: bool,
        side_mode: SideMode,
        timeframe: str,
        htf_timeframe: str | None,
        htf_bars: Sequence[OHLCVBar] | None,
    ) -> str | None:
        if side_mode == "LONG" and not template_supports_long:
            return "Template does not define LONG entry rules."
        if side_mode == "SHORT" and not template_supports_short:
            return "Template does not define SHORT entry rules."
        if side_mode == "LONG_AND_SHORT" and not (
            template_supports_long and template_supports_short
        ):
            return "Template is single-direction; combined LONG_AND_SHORT is redundant."
        if is_mtf:
            if not htf_bars or not htf_timeframe:
                return "MTF template requires closed htf_bars and htf_timeframe."
            if (
                htf_timeframe not in TIMEFRAME_MINUTES
                or timeframe not in TIMEFRAME_MINUTES
                or TIMEFRAME_MINUTES[htf_timeframe] <= TIMEFRAME_MINUTES[timeframe]
            ):
                return (
                    f"Invalid MTF pair: htf_timeframe ({htf_timeframe}) must be strictly "
                    f"greater than timeframe ({timeframe})."
                )
        return None
