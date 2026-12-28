"""Offline unit tests for Lote 9+10 Stage A + Stage B single-use holdout (ref_20 5-slot)."""

from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Any

from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.research.batch9_10_validation_holdout import (
    BATCH9_10_FINALISTS,
    DATA_SOURCE,
    Batch910ValHoldoutSettings,
    build_batch9_10_portfolio_profiles,
    collect_batch9_10_validation_shard,
    run_batch9_10_validation_and_holdout,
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


def test_batch9_10_finalists_and_profile_slots() -> None:
    keys = [f"{a.arm_id}|{tf}" for a, tf in BATCH9_10_FINALISTS]
    assert keys == [
        "S14_SHORT_ATR2R|2H",
        "S32_SHORT_ATR2R|2H",
        "C13_SHORT_2R|2H",
        "C39_SHORT_2R|2H",
        "C02_SHORT_2R|2H",
    ]
    p20, p50 = build_batch9_10_portfolio_profiles()
    assert p20.id == "reference_20_5x"
    assert p20.capital_usdt == 20.0
    assert p20.max_simultaneous_positions == 5
    assert p20.max_total_open_risk_pct == 10.0
    assert p50.id == "reference_50_5x"
    assert p50.capital_usdt == 50.0
    assert p50.max_simultaneous_positions == 2
    assert p50.max_total_open_risk_pct == 4.0


def test_batch9_10_validation_and_single_use_holdout_offline(tmp_path: Path) -> None:
    univ = tmp_path / "univ.csv"
    univ.write_text("symbol\nAAAUSDT\nBBBUSDT\n", encoding="utf-8")

    cache = MarketDataCache(tmp_path / "cache")
    client = BitgetPublicClient(
        http_get=_fake_http, cache=cache, sleep_fn=lambda _s: None, request_interval_seconds=0.0
    )
    settings = Batch910ValHoldoutSettings(
        start_ms=START,
        end_ms=END,
        universe_csv=univ,
        output_dir=tmp_path / "out",
        cache_dir=tmp_path / "cache",
        mc_simulations=50,
    )
    for idx in range(2):
        collect_batch9_10_validation_shard(
            shard_index=idx, num_shards=2, settings=settings, client=client
        )

    res = run_batch9_10_validation_and_holdout(settings=settings, client=client)
    manifest = res["manifest"]
    assert manifest["data_source"] == DATA_SOURCE
    assert manifest["live_trading_enabled"] is False
    assert manifest["tie_breaker"] == "volume_24h"
    assert manifest["holdout_single_use_verified"] is True
    assert manifest["holdout_series_unlocked"] == 2
    assert len(res["stage_b_market_wide"]) == 5
    assert len(res["stage_b_portfolio"]) == 10

    for row in res["stage_b_portfolio"]:
        assert "rej_no_available_margin" in row
        assert "rej_max_total_risk" in row
        if row["profile_id"] == "reference_20_5x":
            assert row["max_simultaneous_positions_cfg"] == 5
            assert row["max_total_open_risk_pct_cfg"] == 10.0
        else:
            assert row["max_simultaneous_positions_cfg"] == 2
            assert row["max_total_open_risk_pct_cfg"] == 4.0

    with (tmp_path / "out" / "holdout_single_use_audit.csv").open(encoding="utf-8") as fp:
        audit_rows = list(csv.DictReader(fp))
    assert len(audit_rows) == 2
    assert all(r["timeframe"] == "2H" and int(r["holdout_unlock_count"]) == 1 for r in audit_rows)
