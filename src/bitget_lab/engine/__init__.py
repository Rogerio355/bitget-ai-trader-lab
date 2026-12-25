"""Simulated execution engine, pending-order state machine, and cost/liquidation modeling."""

from bitget_lab.engine.simulator import OnBarCloseCallback, SimulatedExecutionEngine
from bitget_lab.engine.types import (
    CONSERVATIVE_MARK_PROXY_NOTE,
    EntrySignal,
    ExecutionConfig,
    ExitFillLeg,
    ExitSignal,
    FundingEvent,
    FundingPaymentRecord,
    LiquidationPriceSource,
    OHLCVBar,
    OrderRecord,
    OrderState,
    OrderType,
    PositionRecord,
    PositionState,
    SimulationResult,
    StateTransitionEvent,
)

__all__ = [
    "CONSERVATIVE_MARK_PROXY_NOTE",
    "EntrySignal",
    "ExecutionConfig",
    "ExitFillLeg",
    "ExitSignal",
    "FundingEvent",
    "FundingPaymentRecord",
    "LiquidationPriceSource",
    "OHLCVBar",
    "OnBarCloseCallback",
    "OrderRecord",
    "OrderState",
    "OrderType",
    "PositionRecord",
    "PositionState",
    "SimulatedExecutionEngine",
    "SimulationResult",
    "StateTransitionEvent",
]
