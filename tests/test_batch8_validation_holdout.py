"""Offline unit tests for Lote 8 Stage A validation + Stage B single-use holdout (2H)."""

from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Any

from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.research.batch8_validation_holdout import (
    BATCH8_FINALISTS,
    DATA_SOURCE,
    Batch8ValHoldoutSettings,
    collect_batch8_validation_shard,
    run_batch8_validation_and_holdout,
)

DAY = 86_400_000
START = 1_751_328_000_000  # 2025-07-01T00:00:00Z
END = START + 90 * DAY
STEP = {"1H": 3_600_000, "4H": 14_400_000}


def _px(sym: str, ts: int, mark: bool) -> float:
    i = (ts - START) / 3_600_000
    base = 1.5 if sym == "AAAUSDT" else 2.2
    return base + 0.30 * math.sin(i / 36.0) + 0.08 * math.cos(i / 7.0) + (0.001 if mark else 0.0)


def _fake_http(url: str, params: dict[str, Any]) -> dict[str, Any]:
    if url.endswith("/contracts"):
        return {
            "code": "00000",
            "msg": "ok",
            "data": [
                {
                    "symbol": sym,
                    "pricePlace": "4",
                    "priceEndStep": "1",
                    "sizeMultiplier": "0.1",
                    "minTradeNum": "0.1",
                    "minTradeUSDT": "5",
                    "maxLever": "50",
                    "makerFeeRate": "0.0002",
                    "takerFeeRate": "0.0006",
                    "keepMarginRate": "0.005",
                }
                for sym in ("AAAUSDT", "BBBUSDT")
            ],
        }
    if url.endswith("history-fund-rate"):
        page_no = int(params.get("pageNo", 1))
        page_size = int(params.get("pageSize", 100))
        all_rows = [
            {"symbol": params["symbol"], "fundingTime": str(t), "fundingRate": "0.0001"}
            for t in range(END - 28_800_000, START - 1, -28_800_000)
        ]
        i0 = (page_no - 1) * page_size
        return {"code": "00000", "msg": "ok", "data": all_rows[i0 : i0 + page_size]}

    sym = params["symbol"]
    step = STEP[params["granularity"]]
    st, en, lim = int(params["startTime"]), int(params["endTime"]), int(params["limit"])
    mark = url.endswith("history-mark-candles")
    stamps = [t for t in range(START, END, step) if st <= t <= en][-lim:]
    rows = []
    for t in stamps:
        o = _px(sym, t, mark)
        c = _px(sym, t + step, mark)
        rows.append(
            [
                str(t),
                f"{o:.5f}",
                f"{max(o, c) + 0.02:.5f}",
                f"{min(o, c) - 0.02:.5f}",
                f"{c:.5f}",
                "5000",
                "8000",
            ]
        )
    return {"code": "00000", "msg": "ok", "data": rows}


def test_batch8_finalists_definition() -> None:
    keys = [f"{a.arm_id}|{tf}" for a, tf in BATCH8_FINALISTS]
    assert keys == [
        "S60_SHORT_ATR2R|2H",
        "C11_SHORT_2R|2H",
        "C15_SHORT_2R|2H",
        "S67_SHORT_ATR2R|2H",
    ]


def test_batch8_validation_and_single_use_holdout_offline(tmp_path: Path) -> None:
    univ = tmp_path / "univ.csv"
    univ.write_text("symbol\nAAAUSDT\nBBBUSDT\n", encoding="utf-8")

    cache = MarketDataCache(tmp_path / "cache")
    client = BitgetPublicClient(
        http_get=_fake_http, cache=cache, sleep_fn=lambda _s: None, request_interval_seconds=0.0
    )
    settings = Batch8ValHoldoutSettings(
        start_ms=START,
        end_ms=END,
        universe_csv=univ,
        output_dir=tmp_path / "out",
        cache_dir=tmp_path / "cache",
        mc_simulations=50,
    )
    for idx in range(2):
        collect_batch8_validation_shard(
            shard_index=idx, num_shards=2, settings=settings, client=client
        )

    res = run_batch8_validation_and_holdout(settings=settings, client=client)
    manifest = res["manifest"]
    assert manifest["data_source"] == DATA_SOURCE
    assert manifest["live_trading_enabled"] is False
    assert manifest["tie_breaker"] == "volume_24h"
    assert manifest["holdout_single_use_verified"] is True
    assert manifest["holdout_series_unlocked"] == 2
    assert len(res["stage_b_market_wide"]) == 4
    assert len(res["stage_b_portfolio"]) == 8

    out = tmp_path / "out"
    for fname in (
        "manifest.json",
        "stage_a_walkforward_folds.csv",
        "stage_a_sensitivity.csv",
        "stage_a_walkforward_sensitivity_mc.csv",
        "stage_b_holdout_market_wide.csv",
        "stage_b_holdout_portfolio.csv",
        "holdout_single_use_audit.csv",
    ):
        assert (out / fname).exists()

    with (out / "holdout_single_use_audit.csv").open(encoding="utf-8") as fp:
        audit_rows = list(csv.DictReader(fp))
    assert len(audit_rows) == 2
    assert all(r["timeframe"] == "2H" and int(r["holdout_unlock_count"]) == 1 for r in audit_rows)
