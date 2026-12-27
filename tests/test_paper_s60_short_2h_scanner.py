"""Offline unit tests for independent S60_SHORT_ATR2R | 2H (Ichimoku) paper scanner."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from bitget_lab.data import BitgetPublicClient
from bitget_lab.paper.c43_scanner import (
    build_paper_observation_profiles,
    load_or_init_scanner_state,
)
from bitget_lab.paper.s60_scanner import (
    S60_DEFAULT_LOOKBACK_1H_HOURS,
    S60_STRATEGY_ID,
    PaperS60ScannerSettings,
    run_paper_s60_scanner_cycle,
)

ONE_HOUR = 3_600_000
TWO_HOURS = 2 * ONE_HOUR
FOUR_HOURS = 4 * ONE_HOUR
NOW_MS = 1_798_300_000_000
LAST_2H_CLOSE = (NOW_MS // TWO_HOURS) * TWO_HOURS


def _make_fake_http(hours_back: int) -> Any:
    start_ms = LAST_2H_CLOSE - hours_back * ONE_HOUR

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
        stamps = [t for t in range(start_ms, LAST_2H_CLOSE, step) if st <= t <= en][-lim:]
        rows = []
        for t in stamps:
            i = (t - start_ms) / ONE_HOUR
            base = 65000.0 - 15.0 * i + 500.0 * math.sin(i / 20.0)
            o = base + 10.0
            c = base - 10.0
            rows.append(
                [
                    str(t),
                    f"{o:.1f}",
                    f"{o + 40.0:.1f}",
                    f"{c - 40.0:.1f}",
                    f"{c:.1f}",
                    "1000",
                    "65000000",
                ]
            )
        return {"code": "00000", "msg": "ok", "data": rows}

    return _fake


def test_s60_scanner_guards_and_lookback() -> None:
    assert S60_DEFAULT_LOOKBACK_1H_HOURS == 600
    bad = PaperS60ScannerSettings(lookback_1h_hours=96)
    with pytest.raises(ValueError, match="too small for Ichimoku"):
        run_paper_s60_scanner_cycle(settings=bad, now_utc_ms=NOW_MS)
    wrong = PaperS60ScannerSettings(arm_id="C43_SHORT_2R")
    with pytest.raises(ValueError, match="Expected arm_id"):
        run_paper_s60_scanner_cycle(settings=wrong, now_utc_ms=NOW_MS)


def test_s60_scanner_offline_cycle_sha256_and_idempotency(tmp_path: Path) -> None:
    client = BitgetPublicClient(
        http_get=_make_fake_http(S60_DEFAULT_LOOKBACK_1H_HOURS + 24 * 45),
        sleep_fn=lambda _s: None,
        request_interval_seconds=0.0,
    )
    settings = PaperS60ScannerSettings(
        state_dir=tmp_path / "state",
        reports_dir=tmp_path / "reports",
    )
    s1 = run_paper_s60_scanner_cycle(settings=settings, now_utc_ms=NOW_MS, client=client)
    assert s1["live_trading_enabled"] is False
    assert s1["strategy"] == S60_STRATEGY_ID
    assert s1["timeframe"] == "2H"
    assert s1["macro_filter"] == "4H_EMA200_CAUSAL"
    assert s1["tie_breaker"] == "volume_24h"
    assert s1["lookback_1h_hours"] == 600
    assert s1["already_processed_bar"] is False
    assert s1["cycles_completed"] == 1
    assert s1["symbols_scanned_with_closed_2h"] == 1
    assert set(s1["profiles_summary"].keys()) == {
        "reference_50_5x",
        "reference_20_5x",
        "reference_50_5x_1pct",
    }

    # Dashboard & SHA-256 sidecar
    dash = (settings.reports_dir / "DASHBOARD.md").read_text(encoding="utf-8")
    assert S60_STRATEGY_ID in dash
    assert "LIVE_TRADING_ENABLED = False" in dash
    assert (settings.state_dir / "scanner_state.sha256").exists()
    status_disk = json.loads((settings.reports_dir / "latest_status.json").read_text())
    assert status_disk["strategy"] == S60_STRATEGY_ID

    # Idempotência no mesmo candle 2H
    s2 = run_paper_s60_scanner_cycle(settings=settings, now_utc_ms=NOW_MS, client=client)
    assert s2["already_processed_bar"] is True
    assert s2["cycles_completed"] == 1

    # Guarda de mismatch de estratégia no estado
    profiles = build_paper_observation_profiles()
    with pytest.raises(ValueError, match="State strategy mismatch"):
        load_or_init_scanner_state(settings.state_dir, profiles, strategy_id="C43_SHORT_2R")
