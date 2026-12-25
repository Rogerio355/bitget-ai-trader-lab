"""Stop-loss, R-multiple target, partial exit, trailing ATR, and time-stop models."""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from bitget_lab.catalog.models import TradeSide
from bitget_lab.risk.contracts import round_price_to_tick

StopMode = Literal["atr", "structural", "explicit"]


class StopModelConfig(BaseModel):
    """Configurable initial stop-loss placement rules."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    mode: StopMode = "atr"
    atr_multiplier: float = Field(default=2.0, gt=0.0, le=20.0)
    structural_buffer_atr: float = Field(default=0.10, ge=0.0, le=5.0)


class ExitManagementConfig(BaseModel):
    """Configurable trade exit rules (fixed R target, partial exit, trailing ATR, time/signal)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    target_r_multiple: float | None = Field(default=2.0, gt=0.0, le=50.0)
    partial_exit_r_multiple: float | None = Field(default=None, gt=0.0, le=50.0)
    partial_exit_fraction: float = Field(default=0.5, gt=0.0, lt=1.0)
    move_stop_to_breakeven_on_partial: bool = True
    trailing_atr_multiplier: float | None = Field(default=None, gt=0.0, le=20.0)
    time_stop_bars: int | None = Field(default=None, ge=1)
    allow_signal_exit: bool = True

    @model_validator(mode="after")
    def validate_partial_vs_target(self) -> ExitManagementConfig:
        if (
            self.partial_exit_r_multiple is not None
            and self.target_r_multiple is not None
            and self.partial_exit_r_multiple >= self.target_r_multiple
        ):
            raise ValueError(
                f"partial_exit_r_multiple ({self.partial_exit_r_multiple}) must be strictly "
                f"less than target_r_multiple ({self.target_r_multiple})."
            )
        return self


def compute_initial_stop_price(
    side: TradeSide,
    entry_price: float,
    tick_size: float,
    stop_config: StopModelConfig,
    atr_value: float | None = None,
    structural_level: float | None = None,
    explicit_stop_price: float | None = None,
) -> float:
    """Compute tick-aligned initial stop-loss price according to `stop_config.mode`."""
    if not math.isfinite(entry_price) or entry_price <= 0.0:
        raise ValueError(f"entry_price must be finite and > 0, got {entry_price!r}.")

    if stop_config.mode == "explicit":
        if explicit_stop_price is None or not math.isfinite(explicit_stop_price):
            raise ValueError("explicit_stop_price is required when stop_config.mode='explicit'.")
        raw_stop = explicit_stop_price
    elif stop_config.mode == "atr":
        if atr_value is None or not math.isfinite(atr_value) or atr_value <= 0.0:
            raise ValueError("Positive finite atr_value is required when stop_config.mode='atr'.")
        offset = stop_config.atr_multiplier * atr_value
        raw_stop = (entry_price - offset) if side == "LONG" else (entry_price + offset)
    else:
        if structural_level is None or not math.isfinite(structural_level):
            raise ValueError(
                "structural_level is required when stop_config.mode='structural'."
            )
        atr_buf = 0.0
        if atr_value is not None and math.isfinite(atr_value) and atr_value > 0.0:
            atr_buf = stop_config.structural_buffer_atr * atr_value
        raw_stop = (
            (structural_level - atr_buf) if side == "LONG" else (structural_level + atr_buf)
        )

    raw_stop = max(tick_size, raw_stop)
    round_mode = "down" if side == "LONG" else "up"
    aligned = round_price_to_tick(raw_stop, tick_size, mode=round_mode)

    if side == "LONG" and aligned >= entry_price:
        raise ValueError(
            f"LONG stop_price ({aligned}) must be strictly below entry ({entry_price})."
        )
    if side == "SHORT" and aligned <= entry_price:
        raise ValueError(
            f"SHORT stop_price ({aligned}) must be strictly above entry ({entry_price})."
        )
    return aligned


def compute_r_target_price(
    side: TradeSide,
    entry_price: float,
    initial_stop_price: float,
    r_multiple: float,
    tick_size: float,
) -> float:
    """Compute fixed R-multiple target price from initial 1R price risk distance."""
    if r_multiple <= 0.0 or not math.isfinite(r_multiple):
        raise ValueError(f"r_multiple must be finite and > 0, got {r_multiple!r}.")
    risk_distance = abs(entry_price - initial_stop_price)
    if risk_distance <= 0.0:
        raise ValueError("Initial risk distance between entry and stop must be > 0.")

    raw_target = (
        entry_price + r_multiple * risk_distance
        if side == "LONG"
        else entry_price - r_multiple * risk_distance
    )
    raw_target = max(tick_size, raw_target)
    round_mode = "up" if side == "LONG" else "down"
    return round_price_to_tick(raw_target, tick_size, mode=round_mode)


def update_trailing_stop_price(
    side: TradeSide,
    current_stop_price: float,
    reference_close: float,
    atr_value: float,
    trailing_atr_multiplier: float,
    tick_size: float,
) -> float:
    """Ratchet trailing ATR stop causally without ever widening risk.

    - LONG: `max(current_stop_price, round_down(reference_close - mult * atr))`
    - SHORT: `min(current_stop_price, round_up(reference_close + mult * atr))`
    """
    if not (math.isfinite(reference_close) and math.isfinite(atr_value) and atr_value > 0.0):
        return current_stop_price
    if trailing_atr_multiplier <= 0.0 or not math.isfinite(trailing_atr_multiplier):
        raise ValueError("trailing_atr_multiplier must be finite and > 0.")

    offset = trailing_atr_multiplier * atr_value
    if side == "LONG":
        raw_candidate = max(tick_size, reference_close - offset)
        candidate = round_price_to_tick(raw_candidate, tick_size, mode="down")
        return max(current_stop_price, candidate)

    raw_candidate = max(tick_size, reference_close + offset)
    candidate = round_price_to_tick(raw_candidate, tick_size, mode="up")
    return min(current_stop_price, candidate)
