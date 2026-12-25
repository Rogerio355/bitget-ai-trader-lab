"""Offline deterministic test for Lote 1 robustness validation (holdout stays sealed)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.research import RobustnessSettings, run_robustness_validation

DAY = 86_400_000
START = 1_735_689_600_000  # 2025-01-01T00:00:00Z
END = START + 90 * DAY
STEP = {"1H": 3_600_000, "4H": 14_400_000}


def _px(sym: str, ts: int, mark: bool) -> float:
    i = (ts - START) / 3_600_000
    base = 90_000.0 if sym == "BTCUSDT" else 150.0
    amp = 4_000.0 if sym == "BTCUSDT" else 12.0
    return (
        base + amp * math.sin(i / 48.0) + (0.25 * amp) * math.cos(i / 11.0) + (0.5 if mark else 0.0)
    )


def _fake_http(url: str, params: dict[str, Any]) -> dict[str, Any]:
    if url.endswith("/contracts"):
        return {
            "code": "00000",
            "msg": "ok",
            "data": [
                {
                    "symbol": "BTCUSDT",
                    "pricePlace": "1",
                    "priceEndStep": "1",
                    "sizeMultiplier": "0.0001",
                    "minTradeNum": "0.0001",
                    "minTradeUSDT": "5",
                    "maxLever": "200",
                    "makerFeeRate": "0.0002",
                    "takerFeeRate": "0.0006",
                    "keepMarginRate": "0.005",
                },
                {
                    "symbol": "ETHUSDT",
                    "pricePlace": "2",
                    "priceEndStep": "1",
                    "sizeMultiplier": "0.01",
                    "minTradeNum": "0.01",
                    "minTradeUSDT": "5",
                    "maxLever": "150",
                    "makerFeeRate": "0.0002",
                    "takerFeeRate": "0.0006",
                    "keepMarginRate": "0.005",
                },
                {
                    "symbol": "SOLUSDT",
                    "pricePlace": "3",
                    "priceEndStep": "1",
                    "sizeMultiplier": "0.1",
                    "minTradeNum": "0.1",
                    "minTradeUSDT": "5",
                    "maxLever": "100",
                    "makerFeeRate": "0.0002",
                    "takerFeeRate": "0.0006",
                    "keepMarginRate": "0.005",
                },
            ],
        }
    if url.endswith("/history-fund-rate"):
        if int(params["pageNo"]) > 1:
            return {"code": "00000", "msg": "ok", "data": []}
        evs = [
            {"fundingTime": str(END - k * 8 * 3_600_000), "fundingRate": "0.0001"}
            for k in range(1, 31)
        ]
        return {"code": "00000", "msg": "ok", "data": evs}
    sym = params["symbol"]
    step = STEP[params["granularity"]]
    start, end, limit = int(params["startTime"]), int(params["endTime"]), int(params["limit"])
    mark = url.endswith("history-mark-candles")
    stamps = [t for t in range(START, END, step) if start <= t <= end][-limit:]
    rows = []
    for t in stamps:
        o = _px(sym, t, mark)
        c = _px(sym, t + step, mark)
        pad = 300.0 if sym == "BTCUSDT" else 1.5
        rows.append(
            [
                str(t),
                f"{o:.4f}",
                f"{max(o, c) + pad:.4f}",
                f"{min(o, c) - pad:.4f}",
                f"{c:.4f}",
                "500",
                "100000",
            ]
        )
    return {"code": "00000", "msg": "ok", "data": rows}


def test_robustness_validation_offline_keeps_holdout_sealed(tmp_path: Path) -> None:
    cache = MarketDataCache(tmp_path / "cache")
    client = BitgetPublicClient(
        http_get=_fake_http, cache=cache, sleep_fn=lambda _s: None, request_interval_seconds=0.0
    )
    settings = RobustnessSettings(
        start_ms=START,
        end_ms=END,
        probe_now_ms=END,
        probe_days=30,
        mc_simulations=50,
        mc_seed=42,
        wf_train_bars=200,
        wf_oos_bars=80,
        wf_step_bars=80,
        output_dir=str(tmp_path / "out"),
        cache_dir=str(tmp_path / "cache"),
    )
    manifest = run_robustness_validation(settings, client=client)
    assert manifest["live_trading_enabled"] is False
    assert manifest["btc_4h_split"]["holdout_is_untouched"] is True
    assert manifest["btc_4h_split"]["holdout_unlock_count"] == 0
    assert manifest["sol_1h_split"]["holdout_is_untouched"] is True
    assert manifest["sol_1h_split"]["holdout_unlock_count"] == 0
    assert all(p["events_90d"] == 30 for p in manifest["funding_probe_summary"])

    out = tmp_path / "out"
    for fname in (
        "manifest.json",
        "funding_window_probe.csv",
        "side_breakdown.csv",
        "walk_forward_summary.csv",
        "walk_forward_windows.csv",
        "sensitivity_analysis.csv",
        "monte_carlo_drawdown.csv",
        "funding_stress.csv",
        "c24_isolated_filters.csv",
    ):
        assert (out / fname).exists()
