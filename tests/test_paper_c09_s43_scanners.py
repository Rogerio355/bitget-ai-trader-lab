"""Offline unit tests for independent C09_SHORT_2R and S43_SHORT_ATR2R 2H paper scanners."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from bitget_lab.data import BitgetPublicClient
from bitget_lab.paper.c43_scanner import (
    PAPER_2H_ARMS_BY_ID,
    Paper2HScannerSettings,
    build_paper_observation_profiles,
    load_or_init_scanner_state,
    resolve_paper_arm,
    save_scanner_state,
)
from bitget_lab.paper.c43_scanner import (
    run_paper_2h_scanner_cycle as run_cycle,
)

ONE_HOUR = 3_600_000
TWO_HOURS = 2 * ONE_HOUR
FOUR_HOURS = 4 * ONE_HOUR
NOW_MS = 1_798_300_000_000  # arbitrary aligned timestamp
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
            # Include a forming candle beyond LAST_2H_CLOSE if queried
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


def test_resolve_paper_arm_and_guards() -> None:
    assert set(PAPER_2H_ARMS_BY_ID.keys()) == {"C43_SHORT_2R", "C09_SHORT_2R", "S43_SHORT_ATR2R"}
    assert resolve_paper_arm("C09_SHORT_2R").strategy_id == "C09"
    assert resolve_paper_arm("S43_SHORT_ATR2R").strategy_id == "S43"
    with pytest.raises(ValueError, match="Unsupported paper 2H arm_id"):
        resolve_paper_arm("C08_LONG_2R")


def test_state_rejects_strategy_mismatch(tmp_path: Path) -> None:
    profiles = build_paper_observation_profiles()
    st_dir = tmp_path / "state"
    state = load_or_init_scanner_state(st_dir, profiles, strategy_id="C09_SHORT_2R")
    save_scanner_state(st_dir, state)
    with pytest.raises(ValueError, match="State strategy mismatch"):
        load_or_init_scanner_state(st_dir, profiles, strategy_id="S43_SHORT_ATR2R")


@pytest.mark.parametrize(
    ("arm_id", "lookback_h", "expected_min_scanned"),
    [
        ("C09_SHORT_2R", 96, 1),
        ("S43_SHORT_ATR2R", 600, 1),
    ],
)
def test_c09_and_s43_scanners_offline_cycle_and_idempotency(
    tmp_path: Path,
    arm_id: str,
    lookback_h: int,
    expected_min_scanned: int,
) -> None:
    client = BitgetPublicClient(
        http_get=_make_fake_http(lookback_h + 24 * 45),
        sleep_fn=lambda _s: None,
        request_interval_seconds=0.0,
    )
    settings = Paper2HScannerSettings(
        state_dir=tmp_path / "state" / arm_id,
        reports_dir=tmp_path / "reports" / arm_id,
        arm_id=arm_id,
        lookback_1h_hours=lookback_h,
    )
    s1 = run_cycle(settings=settings, now_utc_ms=NOW_MS, client=client)
    assert s1["live_trading_enabled"] is False
    assert s1["strategy"] == arm_id
    assert s1["timeframe"] == "2H"
    assert s1["tie_breaker"] == "volume_24h"
    assert s1["already_processed_bar"] is False
    assert s1["cycles_completed"] == 1
    assert s1["symbols_scanned_with_closed_2h"] >= expected_min_scanned
    assert set(s1["profiles_summary"].keys()) == {
        "reference_50_5x",
        "reference_20_5x",
        "reference_50_5x_1pct",
    }

    # Dashboard & SHA-256 sidecar integrity
    dash = (settings.reports_dir / "DASHBOARD.md").read_text(encoding="utf-8")
    assert arm_id in dash
    assert "LIVE_TRADING_ENABLED = False" in dash
    status_disk = json.loads((settings.reports_dir / "latest_status.json").read_text())
    assert status_disk["strategy"] == arm_id
    assert (settings.state_dir / "scanner_state.sha256").exists()

    # Re-running the same closed 2H bar must be strictly idempotent
    s2 = run_cycle(settings=settings, now_utc_ms=NOW_MS + 60_000, client=client)
    assert s2["already_processed_bar"] is True
    assert s2["cycles_completed"] == 1
    assert s2["state_sha256"] == s1["state_sha256"]
