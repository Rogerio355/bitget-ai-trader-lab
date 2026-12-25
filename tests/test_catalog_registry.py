"""Unit tests for the declarative 122-strategy catalog models and StrategyRegistry."""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest
from pydantic import ValidationError

from bitget_lab.catalog import (
    DEFAULT_CATALOG_PATH,
    StrategyRegistry,
)


def _load_raw_catalog() -> dict[str, Any]:
    return json.loads(DEFAULT_CATALOG_PATH.read_text(encoding="utf-8"))


def test_canonical_catalog_loads_and_validates_122_unique_templates() -> None:
    registry = StrategyRegistry.from_json_file()

    assert len(registry) == 122
    assert len(set(registry.all_ids())) == 122
    assert len(registry.list_indicator_single_tf()) == 66
    assert len(registry.list_mtf()) == 5
    assert len(registry.list_candlestick()) == 51
    assert len(registry.list_by_scope("Single TF")) == 117
    assert len(registry.list_by_scope("MTF")) == 5

    assert "S01" in registry
    assert "S66" in registry
    assert "S67" in registry
    assert "S71" in registry
    assert "C01" in registry
    assert "C24" in registry
    assert "C25" in registry
    assert "C51" in registry


def test_c24_and_c25_faithful_preservation_without_engulfing_reclassification() -> None:
    registry = StrategyRegistry.from_json_file()

    c24 = registry.get("C24")
    assert c24.timeframe_scope == "Single TF"
    assert c24.family == "Candles / Price Action"
    assert c24.supports_long is True
    assert c24.supports_short is False
    assert c24.supported_sides == ("LONG",)
    assert "engolf" not in c24.name.lower()
    assert "engulf" not in c24.name.lower()
    assert "low_B" in c24.long_entry
    assert "max(high_A, high_B)" in c24.long_entry

    c25 = registry.get("C25")
    assert c25.timeframe_scope == "Single TF"
    assert c25.family == "Candles / Price Action"
    assert c25.supports_long is False
    assert c25.supports_short is True
    assert c25.supported_sides == ("SHORT",)
    assert "engolf" not in c25.name.lower()
    assert "engulf" not in c25.name.lower()
    assert "high_B" in c25.short_entry
    assert "min(low_A,low_B)" in c25.short_entry


def test_2h_timeframe_aggregation_rule_from_closed_1h() -> None:
    registry = StrategyRegistry.from_json_file()

    tf_1h = registry.get_timeframe("1H")
    tf_2h = registry.validate_2h_aggregation_rule()

    assert tf_1h.minutes == 60
    assert tf_1h.source == "native"
    assert tf_2h.id == "2H"
    assert tf_2h.minutes == 120
    assert tf_2h.source == "aggregate_from_1H"
    assert len(registry.timeframes()) == 11


def test_exact_1562_base_configurations_breakdown_and_enumeration() -> None:
    registry = StrategyRegistry.from_json_file()

    breakdown = registry.base_configuration_breakdown()
    assert breakdown.single_tf_indicator_templates == 66
    assert breakdown.candlestick_templates == 51
    assert breakdown.single_tf_templates_total == 117
    assert breakdown.mtf_templates_total == 5
    assert breakdown.templates_total == 122
    assert breakdown.timeframes_count == 11
    assert breakdown.ordered_mtf_pairs_count == 55
    assert breakdown.single_tf_base_configs == 1287
    assert breakdown.mtf_base_configs == 275
    assert breakdown.total_base_configs == 1562

    mtf_pairs = registry.ordered_mtf_pairs()
    assert len(mtf_pairs) == 55
    for htf_id, ltf_id in mtf_pairs:
        assert registry.get_timeframe(htf_id).minutes > registry.get_timeframe(ltf_id).minutes

    base_configs = registry.iter_base_configurations()
    assert len(base_configs) == 1562
    assert len(set(base_configs)) == 1562


def test_unknown_strategy_or_timeframe_raises_key_error() -> None:
    registry = StrategyRegistry.from_json_file()

    with pytest.raises(KeyError, match="Unknown strategy ID"):
        registry.get("S99")

    with pytest.raises(KeyError, match="Unknown timeframe ID"):
        registry.get_timeframe("3H")


def test_rejects_duplicate_strategy_ids() -> None:
    payload = _load_raw_catalog()
    payload["strategies"].append(copy.deepcopy(payload["strategies"][0]))

    with pytest.raises(ValidationError, match="Duplicate strategy IDs"):
        StrategyRegistry.from_dict(payload)


def test_rejects_missing_strategy_id() -> None:
    payload = _load_raw_catalog()
    payload["strategies"] = [s for s in payload["strategies"] if s["id"] != "C51"]

    with pytest.raises(ValidationError, match="Missing: \\['C51'\\]"):
        StrategyRegistry.from_dict(payload)


def test_rejects_c24_reclassified_as_engulfing() -> None:
    payload = _load_raw_catalog()
    for strategy in payload["strategies"]:
        if strategy["id"] == "C24":
            strategy["name"] = "Bullish Engulfing modificado"
            break

    with pytest.raises(ValidationError, match="C24 must NOT be classified or renamed"):
        StrategyRegistry.from_dict(payload)


def test_rejects_2h_not_aggregated_from_1h() -> None:
    payload = _load_raw_catalog()
    for tf in payload["timeframes"]:
        if tf["id"] == "2H":
            tf["source"] = "native"
            break

    with pytest.raises(ValidationError, match="aggregate_from_1H"):
        StrategyRegistry.from_dict(payload)


def test_rejects_invalid_strategy_id_pattern() -> None:
    payload = _load_raw_catalog()
    payload["strategies"][0]["id"] = "X01"

    with pytest.raises(ValidationError):
        StrategyRegistry.from_dict(payload)


def test_rejects_mismatched_declared_counts() -> None:
    payload = _load_raw_catalog()
    payload["counts"]["templates_total"] = 120

    with pytest.raises(ValidationError, match="Declared catalog counts do not match"):
        StrategyRegistry.from_dict(payload)


def test_rejects_non_causal_lookahead_assumption() -> None:
    payload = _load_raw_catalog()
    payload["execution_assumptions"]["no_lookahead"] = False

    with pytest.raises(ValidationError, match="no_lookahead must be True"):
        StrategyRegistry.from_dict(payload)
