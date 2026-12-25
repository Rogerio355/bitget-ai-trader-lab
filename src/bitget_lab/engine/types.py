"""Types and explicit state-machine enums for the causal simulated execution engine."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog.models import TradeSide
from bitget_lab.risk.contracts import CostModelConfig
from bitget_lab.risk.stops_targets import ExitManagementConfig, StopModelConfig

OrderType = Literal["MARKET_NEXT_OPEN", "STOP_ENTRY"]
LiquidationPriceSource = Literal["mark_price", "conservative_ohlc_proxy"]

CONSERVATIVE_MARK_PROXY_NOTE = (
    "Mark price unavailable on bar; used conservative OHLC extreme (low for LONG, high for SHORT)."
)


class OrderState(StrEnum):
    """Explicit lifecycle states for a simulated entry order."""

    ARMED = "ARMED"
    FILLED = "FILLED"
    CANCELLED_INVALIDATED = "CANCELLED_INVALIDATED"
    CANCELLED_RISK = "CANCELLED_RISK"
    EXPIRED = "EXPIRED"


class PositionState(StrEnum):
    """Explicit lifecycle states for a simulated futures position."""

    OPEN = "OPEN"
    PARTIALLY_CLOSED = "PARTIALLY_CLOSED"
    CLOSED_STOP = "CLOSED_STOP"
    CLOSED_TRAILING_STOP = "CLOSED_TRAILING_STOP"
    CLOSED_TARGET = "CLOSED_TARGET"
    CLOSED_SIGNAL = "CLOSED_SIGNAL"
    CLOSED_TIME_STOP = "CLOSED_TIME_STOP"
    CLOSED_LIQUIDATION = "CLOSED_LIQUIDATION"


class ExecutionConfig(BaseModel):
    """Configuration and safety guardrails for `SimulatedExecutionEngine`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    live_trading_enabled: bool = False
    cost_model: CostModelConfig = Field(default_factory=CostModelConfig)
    reject_stop_beyond_liquidation: bool = True
    same_bar_conflict_policy: Literal["conservative_stop_first"] = "conservative_stop_first"

    @model_validator(mode="after")
    def enforce_research_only_lockout(self) -> ExecutionConfig:
        if LIVE_TRADING_ENABLED or self.live_trading_enabled:
            raise ValueError(
                "Live trading is permanently disabled in bitget-ai-trader-lab "
                "(LIVE_TRADING_ENABLED must remain False)."
            )
        return self


@dataclass(frozen=True)
class OHLCVBar:
    """Single closed historical OHLCV candle with optional mark-price extremes."""

    timestamp_ms: int
    close_timestamp_ms: int
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    mark_open: float | None = None
    mark_high: float | None = None
    mark_low: float | None = None
    mark_close: float | None = None

    def __post_init__(self) -> None:
        if self.close_timestamp_ms <= self.timestamp_ms:
            raise ValueError(
                f"close_timestamp_ms ({self.close_timestamp_ms}) must be > "
                f"timestamp_ms ({self.timestamp_ms})."
            )
        for name, val in (
            ("open", self.open),
            ("high", self.high),
            ("low", self.low),
            ("close", self.close),
            ("volume", self.volume),
        ):
            if not math.isfinite(val):
                raise ValueError(f"Non-finite {name}={val!r} at timestamp {self.timestamp_ms}.")
        if self.low <= 0.0 or self.high < self.low:
            raise ValueError(f"Invalid high/low range ({self.low}, {self.high}).")
        if self.high < max(self.open, self.close) or self.low > min(self.open, self.close):
            raise ValueError("OHLC open/close falls outside [low, high] envelope.")


@dataclass(frozen=True)
class FundingEvent:
    """Historical funding rate settlement event at an exact UTC timestamp."""

    timestamp_ms: int
    rate: float
    mark_price: float | None = None

    def __post_init__(self) -> None:
        if not math.isfinite(self.rate):
            raise ValueError(f"Funding rate must be finite, got {self.rate!r}.")
        if self.mark_price is not None and (
            not math.isfinite(self.mark_price) or self.mark_price <= 0.0
        ):
            raise ValueError(f"Invalid funding mark_price={self.mark_price!r}.")


@dataclass(frozen=True)
class EntrySignal:
    """Causal entry signal emitted strictly after `signal_bar_index` closes."""

    strategy_id: str
    signal_bar_index: int
    side: TradeSide
    order_type: OrderType = "MARKET_NEXT_OPEN"
    trigger_price: float | None = None
    invalidation_price: float | None = None
    expiry_bars: int = 3
    stop_config: StopModelConfig = field(default_factory=StopModelConfig)
    exit_config: ExitManagementConfig = field(default_factory=ExitManagementConfig)
    structural_stop_level: float | None = None
    explicit_stop_price: float | None = None

    def __post_init__(self) -> None:
        if self.signal_bar_index < 0:
            raise ValueError("signal_bar_index must be >= 0.")
        if self.expiry_bars < 1:
            raise ValueError("expiry_bars must be >= 1.")
        if self.order_type == "STOP_ENTRY":
            if self.trigger_price is None or not math.isfinite(self.trigger_price):
                raise ValueError("STOP_ENTRY signal requires a finite trigger_price.")
            if self.trigger_price <= 0.0:
                raise ValueError("STOP_ENTRY trigger_price must be > 0.")


@dataclass(frozen=True)
class ExitSignal:
    """Causal strategy exit signal emitted after `signal_bar_index` closes."""

    strategy_id: str
    signal_bar_index: int
    side: TradeSide | None = None

    def __post_init__(self) -> None:
        if self.signal_bar_index < 0:
            raise ValueError("signal_bar_index must be >= 0.")


@dataclass(frozen=True)
class StateTransitionEvent:
    """Audit event recording a deterministic order or position state change."""

    bar_index: int
    timestamp_ms: int
    from_state: str
    to_state: str
    reason: str
    ambiguous_bar: bool = False
    gap_fill: bool = False


@dataclass
class OrderRecord:
    """Stateful record for an armed entry order and its complete transition history."""

    order_id: int
    strategy_id: str
    side: TradeSide
    order_type: OrderType
    armed_at_bar: int
    armed_timestamp_ms: int
    trigger_price: float | None
    invalidation_price: float | None
    expiry_bars: int
    stop_config: StopModelConfig
    exit_config: ExitManagementConfig
    structural_stop_level: float | None
    explicit_stop_price: float | None
    state: OrderState = OrderState.ARMED
    fill_bar: int | None = None
    fill_timestamp_ms: int | None = None
    raw_fill_price: float | None = None
    fill_price: float | None = None
    filled_via_gap: bool = False
    ambiguous_bar: bool = False
    rejection_reason: str | None = None
    transitions: list[StateTransitionEvent] = field(default_factory=list)


@dataclass(frozen=True)
class ExitFillLeg:
    """Execution details for a partial or final position close leg."""

    bar_index: int
    timestamp_ms: int
    qty: float
    raw_price: float
    exec_price: float
    fee_usdt: float
    gross_pnl_usdt: float
    net_leg_pnl_usdt: float
    reason: str
    via_gap: bool = False
    ambiguous_bar: bool = False


@dataclass(frozen=True)
class FundingPaymentRecord:
    """Single funding debit (<0) or credit (>0) applied to an open position."""

    timestamp_ms: int
    rate: float
    qty_open: float
    reference_price: float
    cashflow_usdt: float


@dataclass
class PositionRecord:
    """Complete record of an opened simulated futures position."""

    position_id: int
    order_id: int
    strategy_id: str
    symbol: str
    side: TradeSide
    entry_order_type: OrderType
    state: PositionState
    entry_bar: int
    entry_timestamp_ms: int
    raw_entry_price: float
    entry_price: float
    initial_qty: float
    open_qty: float
    effective_leverage: float
    allocated_margin_usdt: float
    initial_stop_price: float
    current_stop_price: float
    target_price: float | None
    partial_target_price: float | None
    exit_config: ExitManagementConfig
    liquidation_price: float
    initial_risk_usdt: float
    entry_fee_usdt: float
    slippage_spread_cost_usdt: float
    trailing_activated: bool = False
    partial_executed: bool = False
    liquidation_source_used: LiquidationPriceSource | None = None
    liquidation_note: str = ""
    exit_fees_usdt: float = 0.0
    funding_pnl_usdt: float = 0.0
    gross_pnl_usdt: float = 0.0
    net_pnl_usdt: float = 0.0
    mae_usdt: float = 0.0
    mfe_usdt: float = 0.0
    exit_bar: int | None = None
    exit_timestamp_ms: int | None = None
    ambiguous_exit_bar: bool = False
    filled_via_gap: bool = False
    exited_via_gap: bool = False
    exit_legs: list[ExitFillLeg] = field(default_factory=list)
    funding_payments: list[FundingPaymentRecord] = field(default_factory=list)
    transitions: list[StateTransitionEvent] = field(default_factory=list)

    @property
    def is_open(self) -> bool:
        return self.state in (PositionState.OPEN, PositionState.PARTIALLY_CLOSED)


@dataclass(frozen=True)
class SimulationResult:
    """Complete deterministic output of a simulated backtest run."""

    symbol: str
    profile_id: str
    initial_capital_usdt: float
    final_realized_cash_usdt: float
    final_equity_usdt: float
    orders: tuple[OrderRecord, ...]
    positions: tuple[PositionRecord, ...]
    equity_curve: tuple[float, ...]
    ambiguous_bars_count: int
