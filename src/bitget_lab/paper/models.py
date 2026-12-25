"""Pydantic models for read-only paper trading sessions, events, snapshots, and reconciliation."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.engine.types import ExecutionConfig
from bitget_lab.risk.stops_targets import ExitManagementConfig, StopModelConfig
from bitget_lab.strategies.filters import FilterName
from bitget_lab.strategies.signals import SideMode

PaperEventType = Literal[
    "BAR_INGESTED",
    "FORMING_BAR_DISCARDED",
    "ORDER_ARMED",
    "ORDER_FILLED",
    "ORDER_CANCELLED",
    "ORDER_EXPIRED",
    "POSITION_OPENED",
    "POSITION_PARTIAL",
    "POSITION_CLOSED",
    "FUNDING_APPLIED",
    "RECONCILIATION_RECORDED",
]

ReconciliationKind = Literal["ENTRY_FILL", "EXIT_FILL", "FUNDING"]


class PaperTradingConfig(BaseModel):
    """Configuration for a strictly read-only incremental paper trading session."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    session_id: str = Field(min_length=1)
    strategy_id: str = Field(min_length=3)
    side_mode: SideMode = "LONG_AND_SHORT"
    symbol: str = Field(min_length=2)
    timeframe: str = Field(default="1H", min_length=2)
    htf_timeframe: str | None = None
    profile_id: str = Field(default="reference_baseline", min_length=1)
    filters: tuple[FilterName, ...] = ()
    stop_config: StopModelConfig = Field(default_factory=StopModelConfig)
    exit_config: ExitManagementConfig = Field(default_factory=ExitManagementConfig)
    execution_config: ExecutionConfig = Field(default_factory=ExecutionConfig)
    live_trading_enabled: bool = False
    max_history_bars: int = Field(default=1000, ge=20)

    @model_validator(mode="after")
    def enforce_zero_live_trading(self) -> PaperTradingConfig:
        if (
            LIVE_TRADING_ENABLED
            or self.live_trading_enabled
            or self.execution_config.live_trading_enabled
        ):
            raise ValueError(
                "Paper trading is strictly read-only: live order submission is permanently "
                "disabled (LIVE_TRADING_ENABLED must remain False)."
            )
        return self


class ObservedMarketSnapshot(BaseModel):
    """Publicly observed market prices and funding rate for reconciliation against simulation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    timestamp_ms: int = Field(ge=0)
    observed_last_price: float = Field(gt=0.0)
    observed_mark_price: float | None = Field(default=None, gt=0.0)
    observed_funding_rate: float | None = None


class PaperEvent(BaseModel):
    """Structured audit log entry emitted during incremental paper evaluation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    event_id: int = Field(ge=1)
    timestamp_ms: int = Field(ge=0)
    bar_index: int = Field(ge=-1)
    event_type: PaperEventType
    details: str = Field(min_length=1)
    simulated_price: float | None = None
    observed_price: float | None = None


class DivergenceRecord(BaseModel):
    """Comparison of one simulated execution/funding event against public market observations."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    timestamp_ms: int = Field(ge=0)
    bar_index: int = Field(ge=0)
    event_kind: ReconciliationKind
    strategy_id: str
    side: str
    simulated_price: float = Field(gt=0.0)
    observed_last_price: float = Field(gt=0.0)
    observed_mark_price: float | None = None
    last_price_diff_bps: float
    mark_price_diff_bps: float | None = None
    simulated_funding_cashflow_usdt: float | None = None
    observed_funding_rate: float | None = None


class ReconciliationReport(BaseModel):
    """Summary of simulated vs. observed public price and funding divergences."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    session_id: str
    strategy_id: str
    symbol: str
    timeframe: str
    profile_id: str
    live_trading_enabled: Literal[False] = False
    closed_bars_processed: int = Field(ge=0)
    forming_bars_discarded: int = Field(ge=0)
    orders_total: int = Field(ge=0)
    armed_orders_count: int = Field(ge=0)
    positions_total: int = Field(ge=0)
    open_positions_count: int = Field(ge=0)
    final_realized_cash_usdt: float
    final_equity_usdt: float
    records_count: int = Field(ge=0)
    mean_abs_last_diff_bps: float = Field(ge=0.0)
    max_abs_last_diff_bps: float = Field(ge=0.0)
    mean_abs_mark_diff_bps: float | None = None
    funding_events_reconciled: int = Field(ge=0)
    divergences: tuple[DivergenceRecord, ...]


class PaperSessionSnapshot(BaseModel):
    """Deterministic disk snapshot enabling exact restart/resume of a paper session."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal["1.0"] = "1.0"
    saved_at_utc: str = Field(min_length=1)
    config: PaperTradingConfig
    last_processed_close_ts_ms: int | None = None
    forming_bars_discarded_total: int = Field(ge=0)
    closed_bars: tuple[dict[str, Any], ...] = ()
    htf_closed_bars: tuple[dict[str, Any], ...] = ()
    funding_events: tuple[dict[str, Any], ...] = ()
    observations: tuple[ObservedMarketSnapshot, ...] = ()
    events: tuple[PaperEvent, ...] = ()
