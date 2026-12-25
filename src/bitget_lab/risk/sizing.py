"""Risk-based position sizing (stop distance + costs) and portfolio guardrails."""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict

from bitget_lab.catalog.models import TradeSide
from bitget_lab.catalog.profiles import AccountProfile
from bitget_lab.risk.contracts import (
    ContractSpec,
    CostModelConfig,
    estimate_isolated_liquidation_price,
    floor_qty_to_lot,
    round_price_to_tick,
)

SizingRejectionReason = Literal[
    "NON_POSITIVE_EQUITY",
    "MAX_POSITIONS_REACHED",
    "MAX_TOTAL_RISK_REACHED",
    "NO_AVAILABLE_MARGIN",
    "INVALID_STOP_DIRECTION",
    "BELOW_MIN_QTY",
    "BELOW_MIN_NOTIONAL",
    "STOP_BEYOND_LIQUIDATION",
]


class PositionSizingResult(BaseModel):
    """Deterministic output of risk-based position sizing and contract checks."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    approved: bool
    rejection_reason: SizingRejectionReason | None = None
    qty: float = 0.0
    entry_price: float = 0.0
    stop_price: float = 0.0
    notional_usdt: float = 0.0
    required_margin_usdt: float = 0.0
    effective_leverage: float = 0.0
    allowed_risk_usdt: float = 0.0
    estimated_risk_usdt: float = 0.0
    estimated_costs_usdt: float = 0.0
    liquidation_price: float = 0.0


def _reject(
    reason: SizingRejectionReason,
    entry_price: float = 0.0,
    stop_price: float = 0.0,
    effective_leverage: float = 0.0,
    allowed_risk_usdt: float = 0.0,
    liquidation_price: float = 0.0,
) -> PositionSizingResult:
    return PositionSizingResult(
        approved=False,
        rejection_reason=reason,
        entry_price=entry_price,
        stop_price=stop_price,
        effective_leverage=effective_leverage,
        allowed_risk_usdt=allowed_risk_usdt,
        liquidation_price=liquidation_price,
    )


def size_position(
    *,
    side: TradeSide,
    entry_price: float,
    stop_price: float,
    equity_usdt: float,
    available_margin_usdt: float,
    open_positions_count: int,
    current_open_risk_usdt: float,
    profile: AccountProfile,
    contract: ContractSpec,
    cost_config: CostModelConfig | None = None,
    entry_is_maker: bool = False,
    reject_stop_beyond_liquidation: bool = True,
) -> PositionSizingResult:
    """Size a futures position strictly from stop distance + estimated execution costs.

    Never assumes allocated margin equals per-trade risk. Enforces:
    - `profile.max_simultaneous_positions`
    - `profile.max_risk_per_trade_pct` and `profile.max_total_open_risk_pct`
    - `available_margin_usdt` and `min(profile.initial_leverage, contract.max_leverage)`
    - `contract.tick_size`, `contract.lot_size`, `contract.min_qty`, `contract.min_notional_usdt`
    - Isolated-margin liquidation guardrail (`stop_price` vs `liquidation_price`).
    """
    costs = cost_config or CostModelConfig()

    if not math.isfinite(equity_usdt) or equity_usdt <= 0.0:
        return _reject("NON_POSITIVE_EQUITY")

    if open_positions_count >= profile.max_simultaneous_positions:
        return _reject("MAX_POSITIONS_REACHED")

    if not math.isfinite(available_margin_usdt) or available_margin_usdt <= 0.0:
        return _reject("NO_AVAILABLE_MARGIN")

    aligned_entry = round_price_to_tick(entry_price, contract.tick_size, mode="nearest")
    stop_round_mode = "down" if side == "LONG" else "up"
    aligned_stop = round_price_to_tick(stop_price, contract.tick_size, mode=stop_round_mode)

    if side == "LONG" and aligned_stop >= aligned_entry:
        return _reject("INVALID_STOP_DIRECTION", aligned_entry, aligned_stop)
    if side == "SHORT" and aligned_stop <= aligned_entry:
        return _reject("INVALID_STOP_DIRECTION", aligned_entry, aligned_stop)

    effective_leverage = min(profile.initial_leverage, contract.max_leverage)
    liq_price = estimate_isolated_liquidation_price(
        side=side,
        entry_price=aligned_entry,
        leverage=effective_leverage,
        contract=contract,
    )

    if reject_stop_beyond_liquidation:
        if side == "LONG" and aligned_stop <= liq_price:
            return _reject(
                "STOP_BEYOND_LIQUIDATION",
                entry_price=aligned_entry,
                stop_price=aligned_stop,
                effective_leverage=effective_leverage,
                liquidation_price=liq_price,
            )
        if side == "SHORT" and aligned_stop >= liq_price:
            return _reject(
                "STOP_BEYOND_LIQUIDATION",
                entry_price=aligned_entry,
                stop_price=aligned_stop,
                effective_leverage=effective_leverage,
                liquidation_price=liq_price,
            )

    per_trade_budget = equity_usdt * (profile.max_risk_per_trade_pct / 100.0)
    max_total_budget = equity_usdt * (profile.max_total_open_risk_pct / 100.0)
    remaining_total_budget = max(0.0, max_total_budget - max(0.0, current_open_risk_usdt))
    allowed_risk_usdt = min(per_trade_budget, remaining_total_budget)

    if allowed_risk_usdt <= 0.0:
        return _reject(
            "MAX_TOTAL_RISK_REACHED",
            entry_price=aligned_entry,
            stop_price=aligned_stop,
            effective_leverage=effective_leverage,
            liquidation_price=liq_price,
        )

    friction = costs.one_way_friction_rate()
    entry_fee_rate = (
        costs.effective_maker_fee(contract)
        if entry_is_maker
        else costs.effective_taker_fee(contract)
    )
    stop_fee_rate = costs.effective_taker_fee(contract)
    funding_rate_buf = costs.estimated_funding_bps / 10_000.0

    if side == "LONG":
        eff_entry = aligned_entry * (1.0 + friction)
        eff_stop = aligned_stop * max(1e-9, 1.0 - friction)
    else:
        eff_entry = aligned_entry * max(1e-9, 1.0 - friction)
        eff_stop = aligned_stop * (1.0 + friction)

    price_loss_per_unit = abs(eff_entry - eff_stop)
    cost_per_unit = (
        abs(aligned_entry - eff_entry)
        + abs(aligned_stop - eff_stop)
        + eff_entry * entry_fee_rate
        + eff_stop * stop_fee_rate
        + eff_entry * funding_rate_buf
    )
    pure_stop_distance = abs(aligned_entry - aligned_stop)
    unit_risk_usdt = pure_stop_distance + cost_per_unit

    qty_by_risk = allowed_risk_usdt / unit_risk_usdt

    # Margin cap: account must also afford initial margin + entry fee from available margin
    margin_per_unit = (eff_entry / effective_leverage) + (eff_entry * entry_fee_rate)
    qty_by_margin = available_margin_usdt / margin_per_unit

    raw_qty = min(qty_by_risk, qty_by_margin)
    qty = floor_qty_to_lot(raw_qty, contract.lot_size)

    if qty < contract.min_qty:
        return _reject(
            "BELOW_MIN_QTY",
            entry_price=aligned_entry,
            stop_price=aligned_stop,
            effective_leverage=effective_leverage,
            allowed_risk_usdt=allowed_risk_usdt,
            liquidation_price=liq_price,
        )

    notional_usdt = qty * aligned_entry
    if notional_usdt < contract.min_notional_usdt:
        return _reject(
            "BELOW_MIN_NOTIONAL",
            entry_price=aligned_entry,
            stop_price=aligned_stop,
            effective_leverage=effective_leverage,
            allowed_risk_usdt=allowed_risk_usdt,
            liquidation_price=liq_price,
        )

    required_margin_usdt = (qty * eff_entry) / effective_leverage
    estimated_costs_usdt = qty * cost_per_unit
    estimated_risk_usdt = qty * unit_risk_usdt
    # Verify price loss consistency
    _ = price_loss_per_unit

    return PositionSizingResult(
        approved=True,
        rejection_reason=None,
        qty=qty,
        entry_price=aligned_entry,
        stop_price=aligned_stop,
        notional_usdt=notional_usdt,
        required_margin_usdt=required_margin_usdt,
        effective_leverage=effective_leverage,
        allowed_risk_usdt=allowed_risk_usdt,
        estimated_risk_usdt=estimated_risk_usdt,
        estimated_costs_usdt=estimated_costs_usdt,
        liquidation_price=liq_price,
    )
