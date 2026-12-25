"""Offline deterministic test for single-use 20% holdout final evaluation."""

from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Any

from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.research import (
    FROZEN_CANDIDATES,
    HoldoutFinalSettings,
    run_holdout_final_evaluation,
)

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


def test_holdout_final_single_use_and_exact_5_candidates(tmp_path: Path) -> None:
    assert len(FROZEN_CANDIDATES) == 5
    cache = MarketDataCache(tmp_path / "cache")
    client = BitgetPublicClient(
        http_get=_fake_http, cache=cache, sleep_fn=lambda _s: None, request_interval_seconds=0.0
    )
    settings = HoldoutFinalSettings(
        start_ms=START,
        end_ms=END,
        output_dir=str(tmp_path / "out"),
        cache_dir=str(tmp_path / "cache"),
    )
    manifest = run_holdout_final_evaluation(settings, client=client)
    assert manifest["live_trading_enabled"] is False
    assert manifest["parameters_frozen"] is True
    assert manifest["splits_and_unlock_audit"]["BTCUSDT_4H"]["holdout_unlock_count"] == 1
    assert manifest["splits_and_unlock_audit"]["SOLUSDT_1H"]["holdout_unlock_count"] == 1
    assert len(manifest["candidates_evaluated"]) == 5

    out = tmp_path / "out"
    with (out / "holdout_results.csv").open(encoding="utf-8") as fp:
        rows = list(csv.DictReader(fp))
    assert len(rows) == 10  # 5 candidatos x 2 perfis
    with (out / "holdout_side_breakdown.csv").open(encoding="utf-8") as fp:
        side_rows = list(csv.DictReader(fp))
    assert len(side_rows) == 12  # 2 candidatos (S59, S04) x 2 perfis x 3 escopos
