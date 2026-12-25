"""Declarative Pydantic v2 models for the 122-strategy catalog (V2)."""

from __future__ import annotations

from collections import Counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

TimeframeSource = Literal["native", "aggregate_from_1H"]
TimeframeScope = Literal["Single TF", "MTF"]
TradeSide = Literal["LONG", "SHORT"]

EXPECTED_TIMEFRAMES: tuple[tuple[str, int, TimeframeSource], ...] = (
    ("1m", 1, "native"),
    ("3m", 3, "native"),
    ("5m", 5, "native"),
    ("15m", 15, "native"),
    ("30m", 30, "native"),
    ("1H", 60, "native"),
    ("2H", 120, "aggregate_from_1H"),
    ("4H", 240, "native"),
    ("6H", 360, "native"),
    ("12H", 720, "native"),
    ("1D", 1440, "native"),
)

EXPECTED_INDICATOR_SINGLE_TF_IDS: frozenset[str] = frozenset(
    f"S{idx:02d}" for idx in range(1, 67)
)
EXPECTED_MTF_IDS: frozenset[str] = frozenset(f"S{idx:02d}" for idx in range(67, 72))
EXPECTED_CANDLE_IDS: frozenset[str] = frozenset(f"C{idx:02d}" for idx in range(1, 52))
EXPECTED_ALL_IDS: frozenset[str] = (
    EXPECTED_INDICATOR_SINGLE_TF_IDS | EXPECTED_MTF_IDS | EXPECTED_CANDLE_IDS
)

_EMPTY_SIDE_MARKERS = {"", "-", "—", "N/A", "n/a"}


class TimeframeSpec(BaseModel):
    """Specification of a supported candle timeframe."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=2)
    minutes: int = Field(gt=0)
    source: TimeframeSource

    @model_validator(mode="after")
    def validate_aggregation_rules(self) -> TimeframeSpec:
        if self.id == "2H":
            if self.minutes != 120:
                raise ValueError("Timeframe 2H must have minutes=120.")
            if self.source != "aggregate_from_1H":
                raise ValueError(
                    "Timeframe 2H must use source='aggregate_from_1H' from closed 1H candles."
                )
        if self.source == "aggregate_from_1H" and (self.minutes <= 60 or self.minutes % 60 != 0):
            raise ValueError(
                "Timeframes aggregated from 1H must be multiples of 60 minutes greater than 60."
            )
        return self


class AccountAssumptions(BaseModel):
    """Reference account assumptions declared in the specification catalog."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    capital_usdt: float = Field(gt=0)
    leverage: float = Field(gt=0)
    margin_per_position_usdt: float = Field(gt=0)
    approx_notional_per_position_usdt: float = Field(gt=0)
    max_simultaneous_positions: int = Field(ge=1)
    configurable: bool
    warning: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_configurable(self) -> AccountAssumptions:
        if not self.configurable:
            raise ValueError("Account assumptions must remain configurable (never hardcoded).")
        return self


class ExecutionAssumptions(BaseModel):
    """Causal execution assumptions required by the backtest engine."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    signal_on_closed_candle: bool
    market_entry_next_bar_open_or_trigger_stop: bool
    no_lookahead: bool
    same_bar_stop_target_conflict: str = Field(min_length=1)
    fees: str = Field(min_length=1)
    funding: str = Field(min_length=1)
    slippage: str = Field(min_length=1)
    mark_price_for_liquidation: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_causal_execution(self) -> ExecutionAssumptions:
        if not self.signal_on_closed_candle:
            raise ValueError("signal_on_closed_candle must be True to prevent incomplete-bar bias.")
        if not self.no_lookahead:
            raise ValueError("no_lookahead must be True.")
        return self


class StrategyTemplate(BaseModel):
    """Declarative specification for one strategy template in the 122-item catalog."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^(S(0[1-9]|[1-6][0-9]|7[01])|C(0[1-9]|[1-4][0-9]|5[01]))$")
    name: str = Field(min_length=1)
    family: str = Field(min_length=1)
    timeframe_scope: TimeframeScope
    long_entry: str
    short_entry: str
    exit: str = Field(min_length=1)
    parameters: str = Field(min_length=1)
    notes: str = ""

    @property
    def supports_long(self) -> bool:
        return self.long_entry.strip() not in _EMPTY_SIDE_MARKERS

    @property
    def supports_short(self) -> bool:
        return self.short_entry.strip() not in _EMPTY_SIDE_MARKERS

    @property
    def supported_sides(self) -> tuple[TradeSide, ...]:
        sides: list[TradeSide] = []
        if self.supports_long:
            sides.append("LONG")
        if self.supports_short:
            sides.append("SHORT")
        return tuple(sides)

    @property
    def is_candlestick(self) -> bool:
        return self.id.startswith("C")

    @property
    def is_mtf(self) -> bool:
        return self.timeframe_scope == "MTF"

    @model_validator(mode="after")
    def validate_template_semantics(self) -> StrategyTemplate:
        if not self.supports_long and not self.supports_short:
            raise ValueError(f"Strategy {self.id} must define at least LONG or SHORT entry rules.")

        if self.id == "C24":
            self._validate_c24()
        elif self.id == "C25":
            self._validate_c25()

        return self

    def _validate_c24(self) -> None:
        name_lower = self.name.lower()
        if "engolf" in name_lower or "engulf" in name_lower:
            raise ValueError("C24 must NOT be classified or renamed as engulfing/engolfo.")
        if not self.supports_long or self.supports_short:
            raise ValueError(
                "C24 must be a LONG-only candlestick defense-of-low breakout template."
            )
        entry_lower = self.long_entry.lower()
        if "low_b" not in entry_lower or "max(high_a" not in entry_lower:
            raise ValueError(
                "C24 long_entry must preserve low_B defense and max(high_A, high_B) breakout rule."
            )

    def _validate_c25(self) -> None:
        name_lower = self.name.lower()
        if "engolf" in name_lower or "engulf" in name_lower:
            raise ValueError("C25 must NOT be classified or renamed as engulfing/engolfo.")
        if self.supports_long or not self.supports_short:
            raise ValueError("C25 must be the SHORT-only mirror of C24.")
        entry_lower = self.short_entry.lower()
        if "high_b" not in entry_lower or "min(low_a" not in entry_lower:
            raise ValueError(
                "C25 short_entry must preserve high_B defense and min(low_A, low_B) breakdown rule."
            )


class CatalogCounts(BaseModel):
    """Declared template counts in the catalog JSON."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    templates_total: int = Field(ge=1)
    single_timeframe_templates: int = Field(ge=1)
    multi_timeframe_templates: int = Field(ge=1)
    candlestick_price_action_templates: int = Field(ge=1)
    note: str = ""


class RepositoryScope(BaseModel):
    """Strict isolation metadata embedded in the catalog specification."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    mode: Literal["new_independent_repository"]
    must_not_access_or_modify: str = Field(min_length=1)
    code_shared_with_original_project: Literal[False]
    specification_only: bool


class BaseConfigurationBreakdown(BaseModel):
    """Exact base configuration count before direction, parameter, filter, and symbol expansion."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    single_tf_indicator_templates: int
    candlestick_templates: int
    single_tf_templates_total: int
    mtf_templates_total: int
    templates_total: int
    timeframes_count: int
    ordered_mtf_pairs_count: int
    single_tf_base_configs: int
    mtf_base_configs: int
    total_base_configs: int


class StrategyCatalog(BaseModel):
    """Validated root model for the 122-strategy Bitget AI Trader Lab catalog."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    project: str = Field(min_length=1)
    version: str = Field(min_length=1)
    language: str = Field(min_length=1)
    status: Literal["independent_research_specification_only_not_live_trading"]
    timeframes: tuple[TimeframeSpec, ...]
    initial_account_assumptions: AccountAssumptions
    execution_assumptions: ExecutionAssumptions
    strategies: tuple[StrategyTemplate, ...]
    counts: CatalogCounts
    repository: Literal["bitget-ai-trader-lab"]
    repository_scope: RepositoryScope
    document_version: str = Field(min_length=1)
    notes: tuple[str, ...] = ()

    @model_validator(mode="after")
    def validate_catalog_integrity(self) -> StrategyCatalog:
        self._validate_timeframes()
        self._validate_strategies_and_counts()
        return self

    def _validate_timeframes(self) -> None:
        tf_ids = [tf.id for tf in self.timeframes]
        duplicate_tfs = sorted(tf for tf, count in Counter(tf_ids).items() if count > 1)
        if duplicate_tfs:
            raise ValueError(f"Duplicate timeframe IDs found: {duplicate_tfs}")

        actual_specs = tuple((tf.id, tf.minutes, tf.source) for tf in self.timeframes)
        if actual_specs != EXPECTED_TIMEFRAMES:
            raise ValueError(
                "Timeframes must match the exact 11 ordered Bitget Lab intervals "
                "(1m..1D, with 1H native and 2H aggregated from closed 1H candles)."
            )

    def _validate_strategies_and_counts(self) -> None:
        ids = [strategy.id for strategy in self.strategies]
        duplicates = sorted(sid for sid, count in Counter(ids).items() if count > 1)
        if duplicates:
            raise ValueError(f"Duplicate strategy IDs found: {duplicates}")

        actual_id_set = frozenset(ids)
        missing = sorted(EXPECTED_ALL_IDS - actual_id_set)
        unexpected = sorted(actual_id_set - EXPECTED_ALL_IDS)
        if missing or unexpected:
            raise ValueError(
                f"Catalog strategy IDs mismatch. Missing: {missing}; Unexpected: {unexpected}"
            )

        indicator_single_tf = [
            s for s in self.strategies if s.id in EXPECTED_INDICATOR_SINGLE_TF_IDS
        ]
        mtf = [s for s in self.strategies if s.id in EXPECTED_MTF_IDS]
        candles = [s for s in self.strategies if s.id in EXPECTED_CANDLE_IDS]

        invalid_single = [s.id for s in indicator_single_tf if s.timeframe_scope != "Single TF"]
        if invalid_single:
            raise ValueError(
                f"Indicator strategies S01–S66 must have timeframe_scope='Single TF': "
                f"{invalid_single}"
            )

        invalid_mtf = [s.id for s in mtf if s.timeframe_scope != "MTF"]
        if invalid_mtf:
            raise ValueError(
                f"Multi-timeframe strategies S67–S71 must have timeframe_scope='MTF': {invalid_mtf}"
            )

        invalid_candles = [
            s.id
            for s in candles
            if s.timeframe_scope != "Single TF" or s.family != "Candles / Price Action"
        ]
        if invalid_candles:
            raise ValueError(
                "Candle strategies C01–C51 must have timeframe_scope='Single TF' "
                f"and family='Candles / Price Action': {invalid_candles}"
            )

        total_single_tf = len(indicator_single_tf) + len(candles)
        if (
            self.counts.templates_total != len(self.strategies)
            or self.counts.single_timeframe_templates != total_single_tf
            or self.counts.multi_timeframe_templates != len(mtf)
            or self.counts.candlestick_price_action_templates != len(candles)
        ):
            raise ValueError(
                "Declared catalog counts do not match actual templates: "
                f"total={len(self.strategies)}, single_tf={total_single_tf}, "
                f"mtf={len(mtf)}, candles={len(candles)}."
            )
