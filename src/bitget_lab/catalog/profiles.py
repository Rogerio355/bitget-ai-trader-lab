"""Configurable multi-profile account settings (realistic vs. research sampling)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ProfilePurpose = Literal["realistic_validation", "research_sampling"]
SizingMode = Literal["risk_and_stop_distance_after_costs"]
SameBarPolicy = Literal["conservative_stop_first", "flag_ambiguous"]

DEFAULT_CONFIG_PATH = (
    Path(__file__).resolve().parents[3] / "configs" / "reference_baseline.json"
)


class AccountProfile(BaseModel):
    """Single configurable account profile for backtest/research simulations."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9_]+$")
    label: str = Field(min_length=1)
    purpose: ProfilePurpose
    is_fictitious_sampling: bool
    capital_usdt: float = Field(gt=0)
    initial_leverage: float = Field(gt=0)
    reference_margin_per_position_usdt: float = Field(gt=0)
    indicative_notional_per_position_usdt: float = Field(gt=0)
    max_simultaneous_positions: int = Field(ge=1)
    max_risk_per_trade_pct: float = Field(gt=0, le=100)
    max_total_open_risk_pct: float = Field(gt=0, le=100)
    sizing_mode: SizingMode = "risk_and_stop_distance_after_costs"
    notes: str = ""

    @model_validator(mode="after")
    def validate_profile_consistency(self) -> AccountProfile:
        if self.reference_margin_per_position_usdt > self.capital_usdt:
            raise ValueError(
                f"Profile '{self.id}': reference_margin_per_position_usdt cannot exceed "
                "capital_usdt."
            )
        if self.max_total_open_risk_pct < self.max_risk_per_trade_pct:
            raise ValueError(
                f"Profile '{self.id}': max_total_open_risk_pct must be >= max_risk_per_trade_pct."
            )
        if self.purpose == "realistic_validation" and self.is_fictitious_sampling:
            raise ValueError(
                f"Profile '{self.id}': realistic_validation profile cannot be marked fictitious."
            )
        if self.purpose == "research_sampling" and not self.is_fictitious_sampling:
            raise ValueError(
                f"Profile '{self.id}': research_sampling profile must set "
                "is_fictitious_sampling=True."
            )
        return self


class ExecutionDefaults(BaseModel):
    """Default causal execution rules shared across profiles."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    signal_on_closed_candle: Literal[True] = True
    no_lookahead: Literal[True] = True
    htf_requires_closed_bar: Literal[True] = True
    same_bar_stop_target_policy: SameBarPolicy = "conservative_stop_first"
    timezone: Literal["UTC"] = "UTC"


class LabConfig(BaseModel):
    """Top-level laboratory configuration supporting multiple account profiles."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    project: Literal["bitget-ai-trader-lab"]
    mode: Literal["research_backtest_only"]
    live_trading_enabled: Literal[False]
    default_profile: str = Field(min_length=1)
    account_profiles: dict[str, AccountProfile]
    timeframes: tuple[str, ...]
    execution_defaults: ExecutionDefaults

    @model_validator(mode="after")
    def validate_profiles(self) -> LabConfig:
        if not self.account_profiles:
            raise ValueError("At least one account profile must be configured.")
        if self.default_profile not in self.account_profiles:
            raise ValueError(
                f"default_profile '{self.default_profile}' not found in account_profiles."
            )
        for key, profile in self.account_profiles.items():
            if key != profile.id:
                raise ValueError(
                    f"Account profile key '{key}' does not match profile.id '{profile.id}'."
                )
        if "reference_baseline" not in self.account_profiles:
            raise ValueError(
                "Configuration must retain the realistic 'reference_baseline' profile."
            )
        baseline = self.account_profiles["reference_baseline"]
        if baseline.purpose != "realistic_validation":
            raise ValueError("'reference_baseline' must have purpose='realistic_validation'.")
        return self

    def get_profile(self, profile_id: str | None = None) -> AccountProfile:
        """Return the requested account profile, defaulting to `default_profile`."""
        target = profile_id or self.default_profile
        if target not in self.account_profiles:
            available = ", ".join(sorted(self.account_profiles))
            raise KeyError(f"Unknown account profile '{target}'. Available: {available}")
        return self.account_profiles[target]

    def list_profile_ids(self) -> tuple[str, ...]:
        """Return configured account profile IDs in deterministic order."""
        return tuple(self.account_profiles.keys())


def load_lab_config(path: Path | None = None) -> LabConfig:
    """Load and validate the multi-profile laboratory configuration JSON."""
    config_path = path or DEFAULT_CONFIG_PATH
    payload = json.loads(config_path.read_text(encoding="utf-8"))
    return LabConfig.model_validate(payload)
