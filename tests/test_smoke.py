"""Etapa 1 smoke tests verifying repository scaffolding and research-only guardrails."""

from __future__ import annotations

import json
from pathlib import Path

import bitget_lab

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_package_metadata_and_live_trading_disabled() -> None:
    assert bitget_lab.__version__ == "0.1.0"
    assert bitget_lab.REPOSITORY_NAME == "bitget-ai-trader-lab"
    assert bitget_lab.LIVE_TRADING_ENABLED is False


def test_canonical_catalog_file_present() -> None:
    catalog_path = REPO_ROOT / "catalog" / "bitget_ai_trader_strategy_catalog_v2.json"
    assert catalog_path.is_file()
    payload = json.loads(catalog_path.read_text(encoding="utf-8"))
    assert payload["repository"] == "bitget-ai-trader-lab"
    assert payload["status"] == "independent_research_specification_only_not_live_trading"
    assert len(payload["strategies"]) == 122


def test_reference_baseline_config_present() -> None:
    config_path = REPO_ROOT / "configs" / "reference_baseline.json"
    assert config_path.is_file()
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    assert cfg["project"] == "bitget-ai-trader-lab"
    assert cfg["live_trading_enabled"] is False
    assert len(cfg["timeframes"]) == 11
