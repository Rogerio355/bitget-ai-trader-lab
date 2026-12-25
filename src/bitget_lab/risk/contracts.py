"""Contract specifications, tick/lot precision helpers, cost config, and liquidation math."""

from __future__ import annotations

import math
from decimal import ROUND_CEILING, ROUND_DOWN, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from bitget_lab.catalog.models import TradeSide

TickRoundMode = Literal["nearest", "up", "down"]


class ContractSpec(BaseModel):
    """Bitget USDT-M linear futures contract specification."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol: str = Field(min_length=2)
    tick_size: float = Field(gt=0.0)
    lot_size: float = Field(gt=0.0)
    min_qty: float = Field(gt=0.0)
    min_notional_usdt: float = Field(default=5.0, ge=0.0)
    max_leverage: float = Field(default=50.0, ge=1.0)
    maintenance_margin_rate: float = Field(default=0.005, gt=0.0, lt=0.5)
    maker_fee_rate: float = Field(default=0.0002, ge=0.0, lt=0.05)
    taker_fee_rate: float = Field(default=0.0006, ge=0.0, lt=0.05)

    @model_validator(mode="after")
    def validate_contract_bounds(self) -> ContractSpec:
        if self.min_qty < self.lot_size:
            raise ValueError(
                f"Contract {self.symbol}: min_qty ({self.min_qty}) cannot be smaller than "
                f"lot_size ({self.lot_size})."
            )
        if self.maintenance_margin_rate + self.taker_fee_rate >= 0.9:
            raise ValueError("Invalid maintenance_margin_rate + taker_fee_rate combination.")
        return self


class CostModelConfig(BaseModel):
    """Configurable trading friction parameters (fees, adverse slippage, spread, funding buffer)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    maker_fee_rate: float | None = Field(default=None, ge=0.0, lt=0.05)
    taker_fee_rate: float | None = Field(default=None, ge=0.0, lt=0.05)
    slippage_bps: float = Field(default=2.0, ge=0.0, le=500.0)
    spread_bps: float = Field(default=2.0, ge=0.0, le=500.0)
    estimated_funding_bps: float = Field(default=0.0, ge=0.0, le=500.0)
    tp_uses_maker_fee: bool = True

    def effective_maker_fee(self, contract: ContractSpec) -> float:
        return contract.maker_fee_rate if self.maker_fee_rate is None else self.maker_fee_rate

    def effective_taker_fee(self, contract: ContractSpec) -> float:
        return contract.taker_fee_rate if self.taker_fee_rate is None else self.taker_fee_rate

    def one_way_friction_rate(self) -> float:
        """Return adverse price friction rate per execution (`half_spread + slippage`)."""
        return (0.5 * self.spread_bps + self.slippage_bps) / 10_000.0


def round_price_to_tick(
    price: float,
    tick_size: float,
    mode: TickRoundMode = "nearest",
) -> float:
    """Round a positive price to an exact multiple of `tick_size` using Decimal arithmetic."""
    if not math.isfinite(price) or price <= 0.0:
        raise ValueError(f"price must be finite and > 0, got {price!r}.")
    if not math.isfinite(tick_size) or tick_size <= 0.0:
        raise ValueError(f"tick_size must be finite and > 0, got {tick_size!r}.")

    d_price = Decimal(str(price))
    d_tick = Decimal(str(tick_size))
    steps = d_price / d_tick

    if mode == "up":
        rounded_steps = steps.to_integral_value(rounding=ROUND_CEILING)
    elif mode == "down":
        rounded_steps = steps.to_integral_value(rounding=ROUND_FLOOR)
    else:
        rounded_steps = steps.to_integral_value(rounding=ROUND_HALF_UP)

    result = float(rounded_steps * d_tick)
    return max(tick_size, result)


def floor_qty_to_lot(raw_qty: float, lot_size: float) -> float:
    """Floor a quantity down toward zero to an exact multiple of `lot_size`."""
    if not math.isfinite(raw_qty) or raw_qty <= 0.0:
        return 0.0
    if not math.isfinite(lot_size) or lot_size <= 0.0:
        raise ValueError(f"lot_size must be finite and > 0, got {lot_size!r}.")

    d_qty = Decimal(str(raw_qty))
    d_lot = Decimal(str(lot_size))
    steps = (d_qty / d_lot).to_integral_value(rounding=ROUND_DOWN)
    return float(steps * d_lot)


def apply_adverse_execution_price(
    raw_price: float,
    action: Literal["BUY", "SELL"],
    cost_config: CostModelConfig,
    tick_size: float | None = None,
) -> float:
    """Apply adverse half-spread + slippage to a market/stop execution price.

    - BUY orders pay higher (`raw_price * (1 + friction)`).
    - SELL orders receive lower (`raw_price * (1 - friction)`).
    Note: price is NOT rounded back down below adverse friction unless `tick_size`
    rounding in the adverse direction is requested.
    """
    if not math.isfinite(raw_price) or raw_price <= 0.0:
        raise ValueError(f"raw_price must be finite and > 0, got {raw_price!r}.")

    friction = cost_config.one_way_friction_rate()
    if action == "BUY":
        adjusted = raw_price * (1.0 + friction)
        return adjusted if tick_size is None else round_price_to_tick(adjusted, tick_size, "up")

    adjusted = raw_price * max(1e-9, 1.0 - friction)
    return adjusted if tick_size is None else round_price_to_tick(adjusted, tick_size, "down")


def estimate_isolated_liquidation_price(
    side: TradeSide,
    entry_price: float,
    leverage: float,
    contract: ContractSpec,
) -> float:
    """Estimate linear USDT-M isolated-margin liquidation price.

    Liquidation occurs when remaining isolated position equity reaches
    `maintenance_margin_rate + taker_fee_rate` of mark-price notional:
    - LONG:  `entry * (1 - 1/L) / (1 - MMR - f_taker)`
    - SHORT: `entry * (1 + 1/L) / (1 + MMR + f_taker)`
    """
    if not math.isfinite(entry_price) or entry_price <= 0.0:
        raise ValueError(f"entry_price must be finite and > 0, got {entry_price!r}.")
    if not math.isfinite(leverage) or leverage <= 0.0:
        raise ValueError(f"leverage must be finite and > 0, got {leverage!r}.")

    eff_lev = min(leverage, contract.max_leverage)
    maint_plus_fee = contract.maintenance_margin_rate + contract.taker_fee_rate

    if side == "LONG":
        raw_liq = entry_price * (1.0 - 1.0 / eff_lev) / (1.0 - maint_plus_fee)
        return max(contract.tick_size, raw_liq)

    return entry_price * (1.0 + 1.0 / eff_lev) / (1.0 + maint_plus_fee)
