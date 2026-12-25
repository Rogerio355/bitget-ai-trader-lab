"""Risk-based position sizing, contract specifications, stops/targets, and liquidation math."""

from bitget_lab.risk.contracts import (
    ContractSpec,
    CostModelConfig,
    TickRoundMode,
    apply_adverse_execution_price,
    estimate_isolated_liquidation_price,
    floor_qty_to_lot,
    round_price_to_tick,
)
from bitget_lab.risk.sizing import (
    PositionSizingResult,
    SizingRejectionReason,
    size_position,
)
from bitget_lab.risk.stops_targets import (
    ExitManagementConfig,
    StopMode,
    StopModelConfig,
    compute_initial_stop_price,
    compute_r_target_price,
    update_trailing_stop_price,
)

__all__ = [
    "ContractSpec",
    "CostModelConfig",
    "ExitManagementConfig",
    "PositionSizingResult",
    "SizingRejectionReason",
    "StopMode",
    "StopModelConfig",
    "TickRoundMode",
    "apply_adverse_execution_price",
    "compute_initial_stop_price",
    "compute_r_target_price",
    "estimate_isolated_liquidation_price",
    "floor_qty_to_lot",
    "round_price_to_tick",
    "size_position",
    "update_trailing_stop_price",
]
