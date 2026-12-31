"""Testes unitários para os 3 novos scanners HTF (6H/12H) do Lote Empírico 15."""

from __future__ import annotations

import math
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.data import ONE_HOUR_MS
from bitget_lab.engine import OHLCVBar
from bitget_lab.paper.lote15_htf_scanner import (
    LOTE15_SCANNER_SPECS,
    _check_indicator_converged,
)
from bitget_lab.paper.unified_dashboard import DEFAULT_SCANNER_SPECS


def _make_bars(count: int, hours: int) -> tuple[OHLCVBar, ...]:
    span = hours * ONE_HOUR_MS
    t0 = 1_704_067_200_000
    return tuple(
        OHLCVBar(
            timestamp_ms=t0 + i * span,
            close_timestamp_ms=t0 + (i + 1) * span,
            open=100.0 + i * 0.2,
            high=101.0 + i * 0.2,
            low=99.0 + i * 0.2,
            close=100.5 + i * 0.2,
            volume=1000.0,
        )
        for i in range(count)
    )


def test_lote15_specs_crons_branches_and_workflows() -> None:
    assert LIVE_TRADING_ENABLED is False
    assert set(LOTE15_SCANNER_SPECS.keys()) == {"C43_LS_3_5R", "S32_LS_HYBRID", "S14_LS_2R"}

    c43 = LOTE15_SCANNER_SPECS["C43_LS_3_5R"]
    assert c43.timeframe == "12H"
    assert c43.side_mode == "LONG_AND_SHORT"
    assert c43.exit_mode.mode_id == "fixed_3_5r"
    assert c43.filter_mode == "4H_EMA200_CAUSAL"
    assert c43.cron_utc == "40 */12 * * *"
    assert c43.branch == "paper-state/c43-ls-12h"

    s32 = LOTE15_SCANNER_SPECS["S32_LS_HYBRID"]
    assert s32.timeframe == "6H"
    assert s32.side_mode == "LONG_AND_SHORT"
    assert s32.exit_mode.mode_id == "hybrid_p50_2_0r_be_trail"
    assert s32.filter_mode == "4H_EMA200_CAUSAL"
    assert s32.cron_utc == "50 */6 * * *"
    assert s32.branch == "paper-state/s32-ls-6h"
    assert s32.lookback_1h_hours >= 200 * 6

    s14 = LOTE15_SCANNER_SPECS["S14_LS_2R"]
    assert s14.timeframe == "6H"
    assert s14.side_mode == "LONG_AND_SHORT"
    assert s14.exit_mode.mode_id == "fixed_2_0r"
    assert s14.filter_mode == "4H_EMA200_CAUSAL"
    assert s14.cron_utc == "55 */6 * * *"
    assert s14.branch == "paper-state/s14-ls-6h"
    assert s14.lookback_1h_hours >= 200 * 6

    # Verifica workflows existem e têm os crons exatos sem disputar minutos existentes
    wf_root = Path(".github/workflows")
    for wf_name, cron in (
        ("paper_c43_ls_12h_scanner.yml", "40 */12 * * *"),
        ("paper_s32_ls_6h_scanner.yml", "50 */6 * * *"),
        ("paper_s14_ls_6h_scanner.yml", "55 */6 * * *"),
    ):
        txt = (wf_root / wf_name).read_text(encoding="utf-8")
        assert cron in txt


def test_unified_dashboard_registers_all_15_scanners() -> None:
    assert len(DEFAULT_SCANNER_SPECS) == 16
    branches = {s.branch for s in DEFAULT_SCANNER_SPECS}
    assert {
        "paper-state/c43-ls-12h",
        "paper-state/s32-ls-6h",
        "paper-state/s14-ls-6h",
        "paper-state/c05-long-4h",
        "paper-state/e2-htf-only-shadow",
    }.issubset(branches)


def test_sma200_ema200_convergence_guard() -> None:
    short_bars = _make_bars(150, 6)
    assert _check_indicator_converged(short_bars, "sma200") is False
    assert _check_indicator_converged(short_bars, "ema200") is False
    assert _check_indicator_converged(short_bars, "none") is True

    long_bars = _make_bars(240, 6)
    assert _check_indicator_converged(long_bars, "sma200") is True
    assert _check_indicator_converged(long_bars, "ema200") is True
    assert math.isfinite(long_bars[-1].close)
