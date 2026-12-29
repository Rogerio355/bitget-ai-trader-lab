"""Testes unitários offline dos 4 scanners independentes do Lote 13 e painel unificado."""

from __future__ import annotations

from pathlib import Path

from bitget_lab.paper.lote13_scanner import LOTE13_SCANNER_SPECS
from bitget_lab.paper.unified_dashboard import DEFAULT_SCANNER_SPECS


def test_lote13_scanner_specs_staggered_and_isolated() -> None:
    assert set(LOTE13_SCANNER_SPECS.keys()) == {
        "C43_LS_2R",
        "C34_LONG_3_5R",
        "C51_SHORT_3_5R",
        "C35_SHORT_HYBRID",
    }
    assert LOTE13_SCANNER_SPECS["C43_LS_2R"].timeframe == "2H"
    assert LOTE13_SCANNER_SPECS["C43_LS_2R"].side_mode == "LONG_AND_SHORT"
    assert LOTE13_SCANNER_SPECS["C43_LS_2R"].cron_utc == "35 */2 * * *"
    assert LOTE13_SCANNER_SPECS["C43_LS_2R"].branch == "paper-state/c43-ls-2h"

    assert LOTE13_SCANNER_SPECS["C34_LONG_3_5R"].timeframe == "30m"
    assert LOTE13_SCANNER_SPECS["C34_LONG_3_5R"].side_mode == "LONG"
    assert LOTE13_SCANNER_SPECS["C34_LONG_3_5R"].filter_mode == "4H_EMA200_CAUSAL"
    assert LOTE13_SCANNER_SPECS["C34_LONG_3_5R"].cron_utc == "02,32 * * * *"

    assert LOTE13_SCANNER_SPECS["C51_SHORT_3_5R"].timeframe == "30m"
    assert LOTE13_SCANNER_SPECS["C51_SHORT_3_5R"].side_mode == "SHORT"
    assert LOTE13_SCANNER_SPECS["C51_SHORT_3_5R"].cron_utc == "07,37 * * * *"

    assert LOTE13_SCANNER_SPECS["C35_SHORT_HYBRID"].timeframe == "30m"
    assert LOTE13_SCANNER_SPECS["C35_SHORT_HYBRID"].side_mode == "SHORT"
    assert LOTE13_SCANNER_SPECS["C35_SHORT_HYBRID"].filter_mode == "LOCAL_EMA100_CAUSAL"
    assert LOTE13_SCANNER_SPECS["C35_SHORT_HYBRID"].exit_mode.mode_id == "hybrid_p50_2_0r_be_trail"
    assert LOTE13_SCANNER_SPECS["C35_SHORT_HYBRID"].cron_utc == "12,42 * * * *"


def test_unified_dashboard_registers_all_10_branches() -> None:
    branches = [s.branch for s in DEFAULT_SCANNER_SPECS]
    assert len(branches) >= 10
    assert len(set(branches)) == len(branches)
    for expected in (
        "paper-state/c43-short-2h",
        "paper-state/c09-short-2h",
        "paper-state/s43-short-2h",
        "paper-state/combined-1c-1o-2h",
        "paper-state/s60-short-2h",
        "paper-state/s32-short-2h",
        "paper-state/c43-ls-2h",
        "paper-state/c34-long-30m",
        "paper-state/c51-short-30m",
        "paper-state/c35-short-30m",
    ):
        assert expected in branches


def test_workflow_files_exist_for_all_4_new_scanners() -> None:
    root = Path(".github/workflows")
    for wf in (
        "paper_c43_ls_2h_scanner.yml",
        "paper_c34_long_30m_scanner.yml",
        "paper_c51_short_30m_scanner.yml",
        "paper_c35_short_30m_scanner.yml",
    ):
        assert (root / wf).exists()
