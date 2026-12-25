"""Unit tests for multi-profile account configuration (realistic vs. research sampling)."""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest
from pydantic import ValidationError

from bitget_lab.catalog import DEFAULT_CONFIG_PATH, LabConfig, load_lab_config


def _load_raw_config() -> dict[str, Any]:
    return json.loads(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))


def test_loads_both_reference_baseline_and_research_unconstrained_profiles() -> None:
    cfg = load_lab_config()

    assert cfg.project == "bitget-ai-trader-lab"
    assert cfg.live_trading_enabled is False
    assert cfg.default_profile == "reference_baseline"
    assert cfg.list_profile_ids() == ("reference_baseline", "research_unconstrained")

    baseline = cfg.get_profile()
    assert baseline.id == "reference_baseline"
    assert baseline.purpose == "realistic_validation"
    assert baseline.is_fictitious_sampling is False
    assert baseline.capital_usdt == pytest.approx(20.0)
    assert baseline.reference_margin_per_position_usdt == pytest.approx(2.0)
    assert baseline.initial_leverage == pytest.approx(10.0)
    assert baseline.max_simultaneous_positions == 2

    research = cfg.get_profile("research_unconstrained")
    assert research.id == "research_unconstrained"
    assert research.purpose == "research_sampling"
    assert research.is_fictitious_sampling is True
    assert research.capital_usdt == pytest.approx(10000.0)
    assert research.max_simultaneous_positions > baseline.max_simultaneous_positions


def test_supports_custom_additional_profile_without_hardcoding() -> None:
    payload = _load_raw_config()
    payload["account_profiles"]["micro_stress_test"] = {
        "id": "micro_stress_test",
        "label": "Stress Test 50 USDT",
        "purpose": "realistic_validation",
        "is_fictitious_sampling": False,
        "capital_usdt": 50.0,
        "initial_leverage": 5.0,
        "reference_margin_per_position_usdt": 5.0,
        "indicative_notional_per_position_usdt": 25.0,
        "max_simultaneous_positions": 3,
        "max_risk_per_trade_pct": 1.5,
        "max_total_open_risk_pct": 4.5,
        "sizing_mode": "risk_and_stop_distance_after_costs",
        "notes": "Perfil adicional configurável sem hardcode.",
    }

    cfg = LabConfig.model_validate(payload)
    custom = cfg.get_profile("micro_stress_test")
    assert custom.capital_usdt == pytest.approx(50.0)
    assert custom.max_simultaneous_positions == 3


def test_unknown_profile_raises_key_error() -> None:
    cfg = load_lab_config()
    with pytest.raises(KeyError, match="Unknown account profile"):
        cfg.get_profile("nonexistent_profile")


def test_rejects_live_trading_enabled() -> None:
    payload = _load_raw_config()
    payload["live_trading_enabled"] = True

    with pytest.raises(ValidationError):
        LabConfig.model_validate(payload)


def test_rejects_missing_reference_baseline_profile() -> None:
    payload = _load_raw_config()
    payload["default_profile"] = "research_unconstrained"
    del payload["account_profiles"]["reference_baseline"]

    with pytest.raises(ValidationError, match="reference_baseline"):
        LabConfig.model_validate(payload)


def test_rejects_mismatched_profile_key_and_id() -> None:
    payload = _load_raw_config()
    bad_profile = copy.deepcopy(payload["account_profiles"]["research_unconstrained"])
    bad_profile["id"] = "wrong_id"
    payload["account_profiles"]["research_unconstrained"] = bad_profile

    with pytest.raises(ValidationError, match="does not match profile.id"):
        LabConfig.model_validate(payload)


def test_rejects_margin_exceeding_capital() -> None:
    payload = _load_raw_config()
    payload["account_profiles"]["reference_baseline"]["reference_margin_per_position_usdt"] = 25.0

    with pytest.raises(ValidationError, match="cannot exceed capital_usdt"):
        LabConfig.model_validate(payload)


def test_rejects_research_sampling_profile_not_marked_fictitious() -> None:
    payload = _load_raw_config()
    payload["account_profiles"]["research_unconstrained"]["is_fictitious_sampling"] = False

    with pytest.raises(ValidationError, match="is_fictitious_sampling=True"):
        LabConfig.model_validate(payload)
