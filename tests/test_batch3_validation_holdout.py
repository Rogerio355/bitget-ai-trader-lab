"""Offline deterministic test for Lote 3 single-pass pipeline (Stage A -> Gate -> Stage B)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.research.batch3_validation_holdout import (
    BATCH3_CANDIDATES,
    Batch3FrozenCandidate,
    Batch3ValidationHoldoutSettings,
    run_batch3_validation_and_holdout,
)

DAY = 86_400_000
START = 1_735_689_600_000  # 2025-01-01T00:00:00Z
END = START + 120 * DAY
STEP = {"1H": 3_600_000, "4H": 14_400_000}


def _px(ts: int, mark: bool) -> float:
    i = (ts - START) / 3_600_000
    return 1.5 - 0.0002 * i + 0.25 * math.sin(i / 48.0) + (0.001 if mark else 0.0)


def _fake_http(url: str, params: dict[str, Any]) -> dict[str, Any]:
    if url.endswith("/contracts"):
        return {
            "code": "00000",
            "msg": "ok",
            "data": [
                {
                    "symbol": "STRKUSDT",
                    "pricePlace": "4",
                    "priceEndStep": "1",
                    "sizeMultiplier": "0.1",
                    "minTradeNum": "0.1",
                    "minTradeUSDT": "5",
                    "maxLever": "75",
                    "makerFeeRate": "0.0002",
                    "takerFeeRate": "0.0006",
                    "keepMarginRate": "0.005",
                }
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
    step = STEP[params["granularity"]]
    st, en, lim = int(params["startTime"]), int(params["endTime"]), int(params["limit"])
    mark = url.endswith("history-mark-candles")
    stamps = [t for t in range(START, END, step) if st <= t <= en][-lim:]
    rows = []
    for t in stamps:
        o = _px(t, mark)
        c = _px(t + step, mark)
        rows.append(
            [
                str(t),
                f"{o:.5f}",
                f"{max(o, c) + 0.02:.5f}",
                f"{min(o, c) - 0.02:.5f}",
                f"{c:.5f}",
                "5000",
                "6000",
            ]
        )
    return {"code": "00000", "msg": "ok", "data": rows}


def test_batch3_validation_and_holdout_offline(tmp_path: Path) -> None:
    assert len(BATCH3_CANDIDATES) == 6
    cache = MarketDataCache(tmp_path / "cache")
    client = BitgetPublicClient(
        http_get=_fake_http, cache=cache, sleep_fn=lambda _s: None, request_interval_seconds=0.0
    )
    test_cands = (
        Batch3FrozenCandidate(
            "STRKUSDT|2H|S36|LONG_AND_SHORT|4H_EMA200|STRUCTURAL_2.0R",
            "STRKUSDT",
            "2H",
            "S36",
            "LONG_AND_SHORT",
            "structural",
        ),
        Batch3FrozenCandidate(
            "STRKUSDT|1H|C43|SHORT|4H_EMA200", "STRKUSDT", "1H", "C43", "SHORT", "native_atr"
        ),
    )
    settings = Batch3ValidationHoldoutSettings(
        start_ms=START,
        end_ms=END,
        mc_simulations=50,
        min_trades_calibration=5,
        min_trades_holdout=5,
        wf_windows_target=3,
        output_dir=str(tmp_path / "out"),
        cache_dir=str(tmp_path / "cache"),
    )
    manifest = run_batch3_validation_and_holdout(settings, candidates=test_cands, client=client)
    assert manifest["live_trading_enabled"] is False
    assert manifest["parameters_frozen"] is True
    for info in manifest["stage_b_holdout_unlock_audit"].values():
        assert info["holdout_unlock_count"] == 1

    out = tmp_path / "out"
    for fname in (
        "manifest.json",
        "stage_a_gate.csv",
        "stage_a_walk_forward_summary.csv",
        "stage_a_sensitivity.csv",
        "stage_a_monte_carlo.csv",
        "stage_b_holdout_2026_results.csv",
    ):
        assert (out / fname).exists()
