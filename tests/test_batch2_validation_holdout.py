"""Offline deterministic test for Lote 2 single-pass pipeline (Stage A -> Gate -> Stage B)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.research.batch2_validation_holdout import (
    BATCH2_CANDIDATES,
    Batch2ValidationHoldoutSettings,
    run_batch2_validation_and_holdout,
)

DAY = 86_400_000
FOUR_H = 14_400_000
START = 1_704_067_200_000  # 2024-01-01T00:00:00Z
END = START + 240 * DAY


def _px(sym: str, ts: int, mark: bool) -> float:
    i = (ts - START) / FOUR_H
    base = 60_000.0 if sym == "BTCUSDT" else 140.0
    amp = 8_000.0 if sym == "BTCUSDT" else 25.0
    return (
        base + amp * math.sin(i / 60.0) + (0.25 * amp) * math.cos(i / 9.0) + (0.5 if mark else 0.0)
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
    if url.endswith("/history-fund-rate"):
        if int(params["pageNo"]) > 1:
            return {"code": "00000", "msg": "ok", "data": []}
        return {
            "code": "00000",
            "msg": "ok",
            "data": [
                {"fundingTime": str(END - k * 8 * 3_600_000), "fundingRate": "0.00005"}
                for k in range(1, 31)
            ],
        }
    sym = params["symbol"]
    start, end, limit = int(params["startTime"]), int(params["endTime"]), int(params["limit"])
    mark = url.endswith("history-mark-candles")
    stamps = [t for t in range(START, END, FOUR_H) if start <= t <= end][-limit:]
    rows = []
    for t in stamps:
        o = _px(sym, t, mark)
        c = _px(sym, t + FOUR_H, mark)
        pad = 350.0 if sym == "BTCUSDT" else 2.0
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


def test_batch2_validation_and_holdout_offline(tmp_path: Path) -> None:
    assert len(BATCH2_CANDIDATES) == 5
    cache = MarketDataCache(tmp_path / "cache")
    client = BitgetPublicClient(
        http_get=_fake_http, cache=cache, sleep_fn=lambda _s: None, request_interval_seconds=0.0
    )
    settings = Batch2ValidationHoldoutSettings(
        start_ms=START,
        end_ms=END,
        mc_simulations=50,
        wf_train_bars=400,
        wf_oos_bars=150,
        wf_step_bars=150,
        min_trades_calibration=10,
        min_trades_holdout=5,
        output_dir=str(tmp_path / "out"),
        cache_dir=str(tmp_path / "cache"),
    )
    manifest = run_batch2_validation_and_holdout(settings, client=client)
    assert manifest["live_trading_enabled"] is False
    assert manifest["parameters_frozen"] is True
    for sym_info in manifest["stage_b_holdout_unlock_audit"].values():
        assert sym_info["holdout_unlock_count"] == 1

    out = tmp_path / "out"
    for fname in (
        "manifest.json",
        "stage_a_gate.csv",
        "stage_a_walk_forward_summary.csv",
        "stage_a_sensitivity.csv",
        "stage_a_monte_carlo.csv",
        "stage_a_funding_stress.csv",
        "stage_b_holdout_2026_results.csv",
        "stage_b_bankroll_comparison.csv",
    ):
        assert (out / fname).exists()
