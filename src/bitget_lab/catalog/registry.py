"""Strategy Registry for loading, indexing, and validating the 122-template catalog."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from bitget_lab.catalog.models import (
    EXPECTED_CANDLE_IDS,
    EXPECTED_INDICATOR_SINGLE_TF_IDS,
    EXPECTED_MTF_IDS,
    BaseConfigurationBreakdown,
    StrategyCatalog,
    StrategyTemplate,
    TimeframeScope,
    TimeframeSpec,
)

DEFAULT_CATALOG_PATH = (
    Path(__file__).resolve().parents[3]
    / "catalog"
    / "bitget_ai_trader_strategy_catalog_v2.json"
)


class BaseConfiguration(BaseModel):
    """One deterministic base configuration before direction/parameter/filter expansion."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    strategy_id: str
    timeframe_scope: TimeframeScope
    ltf: str
    htf: str | None = None


class StrategyRegistry:
    """Validated in-memory registry for the 122 declarative strategy templates."""

    def __init__(self, catalog: StrategyCatalog) -> None:
        self._catalog = catalog
        self._by_id: dict[str, StrategyTemplate] = {
            strategy.id: strategy for strategy in catalog.strategies
        }
        self._timeframes_by_id: dict[str, TimeframeSpec] = {
            tf.id: tf for tf in catalog.timeframes
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> StrategyRegistry:
        """Validate a raw dictionary payload and build a StrategyRegistry."""
        catalog = StrategyCatalog.model_validate(payload)
        return cls(catalog)

    @classmethod
    def from_json_file(cls, path: Path | None = None) -> StrategyRegistry:
        """Load and validate the canonical strategy catalog JSON file."""
        catalog_path = path or DEFAULT_CATALOG_PATH
        payload = json.loads(catalog_path.read_text(encoding="utf-8"))
        return cls.from_dict(payload)

    @property
    def catalog(self) -> StrategyCatalog:
        return self._catalog

    def __len__(self) -> int:
        return len(self._by_id)

    def __contains__(self, strategy_id: str) -> bool:
        return strategy_id in self._by_id

    def all_ids(self) -> tuple[str, ...]:
        """Return all 122 strategy IDs in catalog declaration order."""
        return tuple(self._by_id.keys())

    def all_strategies(self) -> tuple[StrategyTemplate, ...]:
        """Return all 122 strategy templates."""
        return self._catalog.strategies

    def get(self, strategy_id: str) -> StrategyTemplate:
        """Retrieve a strategy template by exact ID (e.g. 'S01', 'S67', 'C24')."""
        if strategy_id not in self._by_id:
            raise KeyError(f"Unknown strategy ID '{strategy_id}'.")
        return self._by_id[strategy_id]

    def list_by_scope(self, scope: TimeframeScope) -> tuple[StrategyTemplate, ...]:
        """Filter strategies by timeframe scope ('Single TF' or 'MTF')."""
        return tuple(s for s in self._catalog.strategies if s.timeframe_scope == scope)

    def list_by_family(self, family: str) -> tuple[StrategyTemplate, ...]:
        """Filter strategies by exact family name."""
        return tuple(s for s in self._catalog.strategies if s.family == family)

    def list_indicator_single_tf(self) -> tuple[StrategyTemplate, ...]:
        """Return the 66 single-timeframe moving-average/indicator templates (S01–S66)."""
        return tuple(
            s for s in self._catalog.strategies if s.id in EXPECTED_INDICATOR_SINGLE_TF_IDS
        )

    def list_mtf(self) -> tuple[StrategyTemplate, ...]:
        """Return the 5 multi-timeframe templates (S67–S71)."""
        return tuple(s for s in self._catalog.strategies if s.id in EXPECTED_MTF_IDS)

    def list_candlestick(self) -> tuple[StrategyTemplate, ...]:
        """Return the 51 candlestick/price action templates (C01–C51)."""
        return tuple(s for s in self._catalog.strategies if s.id in EXPECTED_CANDLE_IDS)

    def timeframes(self) -> tuple[TimeframeSpec, ...]:
        """Return the 11 ordered timeframes."""
        return self._catalog.timeframes

    def get_timeframe(self, timeframe_id: str) -> TimeframeSpec:
        """Retrieve a timeframe specification by ID (e.g. '1H', '2H')."""
        if timeframe_id not in self._timeframes_by_id:
            raise KeyError(f"Unknown timeframe ID '{timeframe_id}'.")
        return self._timeframes_by_id[timeframe_id]

    def validate_2h_aggregation_rule(self) -> TimeframeSpec:
        """Confirm 2H is aggregated exclusively from closed native 1H candles."""
        tf_1h = self.get_timeframe("1H")
        tf_2h = self.get_timeframe("2H")
        if tf_1h.source != "native" or tf_1h.minutes != 60:
            raise ValueError("1H timeframe must be native (60 minutes) to aggregate 2H.")
        if tf_2h.source != "aggregate_from_1H" or tf_2h.minutes != 120:
            raise ValueError(
                "2H timeframe must be aggregated from closed 1H candles (120 minutes)."
            )
        return tf_2h

    def ordered_mtf_pairs(self) -> tuple[tuple[str, str], ...]:
        """Return all ordered (HTF, LTF) timeframe pairs with HTF.minutes > LTF.minutes.

        With 11 ordered timeframes, there are C(11, 2) = 55 valid ordered pairs.
        """
        tfs = self._catalog.timeframes
        pairs: list[tuple[str, str]] = []
        for idx_ltf, ltf in enumerate(tfs):
            for htf in tfs[idx_ltf + 1 :]:
                if htf.minutes > ltf.minutes:
                    pairs.append((htf.id, ltf.id))
        return tuple(pairs)

    def base_configuration_breakdown(self) -> BaseConfigurationBreakdown:
        """Compute the exact breakdown of the 1,562 base configurations."""
        indicator_single_count = len(self.list_indicator_single_tf())
        candle_count = len(self.list_candlestick())
        single_tf_total = indicator_single_count + candle_count
        mtf_total = len(self.list_mtf())
        tf_count = len(self._catalog.timeframes)
        mtf_pairs_count = len(self.ordered_mtf_pairs())

        single_tf_base_configs = single_tf_total * tf_count
        mtf_base_configs = mtf_total * mtf_pairs_count

        return BaseConfigurationBreakdown(
            single_tf_indicator_templates=indicator_single_count,
            candlestick_templates=candle_count,
            single_tf_templates_total=single_tf_total,
            mtf_templates_total=mtf_total,
            templates_total=single_tf_total + mtf_total,
            timeframes_count=tf_count,
            ordered_mtf_pairs_count=mtf_pairs_count,
            single_tf_base_configs=single_tf_base_configs,
            mtf_base_configs=mtf_base_configs,
            total_base_configs=single_tf_base_configs + mtf_base_configs,
        )

    def iter_base_configurations(self) -> tuple[BaseConfiguration, ...]:
        """Generate all 1,562 deterministic base configurations (1,287 single-TF + 275 MTF)."""
        configs: list[BaseConfiguration] = []
        timeframes = self._catalog.timeframes
        mtf_pairs = self.ordered_mtf_pairs()

        for strategy in self._catalog.strategies:
            if strategy.timeframe_scope == "Single TF":
                for tf in timeframes:
                    configs.append(
                        BaseConfiguration(
                            strategy_id=strategy.id,
                            timeframe_scope="Single TF",
                            ltf=tf.id,
                            htf=None,
                        )
                    )
            else:
                for htf_id, ltf_id in mtf_pairs:
                    configs.append(
                        BaseConfiguration(
                            strategy_id=strategy.id,
                            timeframe_scope="MTF",
                            ltf=ltf_id,
                            htf=htf_id,
                        )
                    )
        return tuple(configs)
