"""Testes unitários do 14º scanner read-only: C05_LONG_HYBRID | 4H (Lote 18)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.data import BitgetPublicClient
from bitget_lab.paper.c05_long_4h_scanner import (
    C05_LONG_HYBRID_SPEC,
    run_paper_c05_long_4h_cycle,
)
from bitget_lab.paper.c43_scanner import (
    build_paper_observation_profiles,
    load_or_init_scanner_state,
)
from bitget_lab.paper.unified_dashboard import DEFAULT_SCANNER_SPECS

ONE_HOUR = 3_600_000
FOUR_HOURS = 4 * ONE_HOUR
NOW_MS = 1_798_300_000_000
LAST_4H_CLOSE = (NOW_MS // FOUR_HOURS) * FOUR_HOURS


def _make_fake_http(hours_back: int) -> Any:
    start_ms = LAST_4H_CLOSE - hours_back * ONE_HOUR

    def _fake(url: str, params: dict[str, Any]) -> dict[str, Any]:
        if url.endswith("/contracts"):
            return {
                "code": "00000",
                "msg": "ok",
                "data": [
                    {
                        "symbol": "BTCUSDT",
                        "baseCoin": "BTC",
                        "symbolStatus": "normal",
                        "pricePlace": "1",
                        "priceEndStep": "1",
                        "sizeMultiplier": "0.00001",
                        "minTradeNum": "0.00001",
                        "minTradeUSDT": "5",
                        "maxLever": "125",
                        "makerFeeRate": "0.0002",
                        "takerFeeRate": "0.0006",
                    }
                ],
            }
        if url.endswith("/tickers"):
            return {
                "code": "00000",
                "msg": "ok",
                "data": [
                    {
                        "symbol": "BTCUSDT",
                        "usdtVolume": "1500000000",
                        "lastPr": "65000.0",
                        "markPrice": "65002.0",
                    }
                ],
            }
        if url.endswith("history-fund-rate"):
            return {"code": "00000", "msg": "ok", "data": []}

        step = FOUR_HOURS if params["granularity"] == "4H" else ONE_HOUR
        st = int(params["startTime"])
        en = int(params["endTime"])
        lim = int(params["limit"])
        stamps = [t for t in range(start_ms, LAST_4H_CLOSE, step) if st <= t <= en][-lim:]
        rows = []
        for t in stamps:
            i = (t - start_ms) / ONE_HOUR
            base = 65000.0 + 10.0 * i + 200.0 * math.sin(i / 24.0)
            o = base - 5.0
            c = base + 5.0
            rows.append(
                [
                    str(t),
                    f"{o:.1f}",
                    f"{c + 30.0:.1f}",
                    f"{o - 40.0:.1f}",
                    f"{c:.1f}",
                    "1000",
                    "65000000",
                ]
            )
        return {"code": "00000", "msg": "ok", "data": rows}

    return _fake


def test_c05_spec_workflow_and_unified_dashboard_14() -> None:
    assert LIVE_TRADING_ENABLED is False
    spec = C05_LONG_HYBRID_SPEC
    assert spec.scanner_id == "C05_LONG_HYBRID"
    assert spec.strategy_id == "C05"
    assert spec.timeframe == "4H"
    assert spec.hours_per_bar == 4
    assert spec.side_mode == "LONG"
    assert spec.exit_mode.mode_id == "hybrid_p50_2_0r_be_trail"
    assert spec.filter_mode == "4H_EMA200_CAUSAL"
    assert spec.cron_utc == "22 */4 * * *"
    assert spec.branch == "paper-state/c05-long-4h"
    assert spec.lookback_1h_hours == 1200
    assert spec.lookback_1h_hours >= 200 * 4
    assert spec.convergence_check == "ema200"

    wf_txt = Path(".github/workflows/paper_c05_long_4h_scanner.yml").read_text(encoding="utf-8")
    assert "22 */4 * * *" in wf_txt
    assert "paper-state/c05-long-4h" in wf_txt

    # Cron não colide com os minutos de nenhum dos outros scanners registrados
    existing_crons = [s.cron_utc for s in DEFAULT_SCANNER_SPECS if s.branch != spec.branch]
    assert len(existing_crons) >= 13
    existing_mins = {c.split()[0] for c in existing_crons}
    assert spec.cron_utc.split()[0] not in existing_mins

    assert len(DEFAULT_SCANNER_SPECS) == 16
    assert "paper-state/c05-long-4h" in {s.branch for s in DEFAULT_SCANNER_SPECS}


def test_c05_offline_cycle_sha256_and_idempotency(tmp_path: Path) -> None:
    client = BitgetPublicClient(
        http_get=_make_fake_http(C05_LONG_HYBRID_SPEC.lookback_1h_hours + 24 * 5),
        sleep_fn=lambda _s: None,
        request_interval_seconds=0.0,
    )
    sdir = tmp_path / "state"
    rdir = tmp_path / "reports"
    s1 = run_paper_c05_long_4h_cycle(
        state_dir=sdir,
        reports_dir=rdir,
        now_utc_ms=NOW_MS,
        client=client,
    )
    assert s1["live_trading_enabled"] is False
    assert s1["strategy"] == "C05_LONG_HYBRID"
    assert s1["strategy_id"] == "C05"
    assert s1["side_mode"] == "LONG"
    assert s1["exit_mode"] == "hybrid_p50_2_0r_be_trail"
    assert s1["timeframe"] == "4H"
    assert s1["macro_filter"] == "4H_EMA200_CAUSAL"
    assert s1["tie_breaker"] == "volume_24h"
    assert s1["cycles_completed"] == 1
    assert s1["symbols_scanned_with_closed_bar"] == 1
    assert s1["nan_convergence_skipped"] == 0
    assert (sdir / "scanner_state.sha256").exists()
    assert "C05_LONG_HYBRID" in (rdir / "DASHBOARD.md").read_text(encoding="utf-8")

    s2 = run_paper_c05_long_4h_cycle(
        state_dir=sdir,
        reports_dir=rdir,
        now_utc_ms=NOW_MS,
        client=client,
    )
    assert s2["already_processed_bar"] is True
    assert s2["cycles_completed"] == 1

    profiles = build_paper_observation_profiles()
    with pytest.raises(ValueError, match="State strategy mismatch"):
        load_or_init_scanner_state(sdir, profiles, strategy_id="C34_LONG_3_5R")
