"""Offline unit tests for Lote 7: 12 untested LONG templates, MTF S71, and portfolio scanner."""

from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Any

from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.research.batch7_long_templates import (
    BATCH7_STRATEGIES,
    DATA_SOURCE,
    Batch7Settings,
    run_batch7_aggregate_and_portfolio,
    run_batch7_shard,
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


def test_batch7_arm_composition_long_only() -> None:
    assert len(BATCH7_STRATEGIES) == 12
    ids = [a.strategy_id for a in BATCH7_STRATEGIES]
    assert ids == [
        "S29",
        "S20",
        "S17",
        "S28",
        "S71",
        "S45",
        "C40",
        "C28",
        "C30",
        "C20",
        "C22",
        "C05",
    ]
    assert all(a.side_mode == "LONG" for a in BATCH7_STRATEGIES)


def test_batch7_shards_and_portfolio_scanner_offline(tmp_path: Path) -> None:
    cache = MarketDataCache(tmp_path / "cache")
    client = BitgetPublicClient(
        http_get=_fake_http, cache=cache, sleep_fn=lambda _s: None, request_interval_seconds=0.0
    )
    settings = Batch7Settings(
        start_ms=START,
        end_ms=END,
        symbols=("AAAUSDT", "BBBUSDT"),
        timeframes=("1H", "2H"),
        output_dir=str(tmp_path / "out"),
        cache_dir=str(tmp_path / "cache"),
    )
    for idx in range(2):
        run_batch7_shard(shard_index=idx, num_shards=2, settings=settings, client=client)

    manifest = run_batch7_aggregate_and_portfolio(num_shards=2, settings=settings, client=client)
    assert manifest["data_source"] == DATA_SOURCE
    assert manifest["live_trading_enabled"] is False
    assert manifest["holdout_final_unlocked"] is False
    assert manifest["holdout_all_untouched"] is True
    assert manifest["tie_breaker"] == "volume_24h"
    assert manifest["long_arms_count"] == 12
    assert manifest["short_arms_count"] == 0
    assert manifest["control_arms"] == []
    assert manifest["accounting_ok"] is True
    assert manifest["accounting_totals"] == {
        "planned": 2 * 2 * 12,
        "executed": 2 * 2 * 12,
        "failed": 0,
        "discarded": 0,
    }

    out = tmp_path / "out"
    for fname in (
        "manifest.json",
        "data_quality_report.csv",
        "chronological_split.csv",
        "accounting.csv",
        "per_symbol_results.csv",
        "market_wide_summary.csv",
        "market_wide_side_breakdown.csv",
        "portfolio_scanner_simulation.csv",
    ):
        assert (out / fname).exists()

    with (out / "market_wide_summary.csv").open(encoding="utf-8") as fp:
        ms_rows = list(csv.DictReader(fp))
    assert len(ms_rows) == 12 * 2
    assert all("expectancy_r" in r and "aggregate_profit_factor" in r for r in ms_rows)

    with (out / "portfolio_scanner_simulation.csv").open(encoding="utf-8") as fp:
        pf_rows = list(csv.DictReader(fp))
    assert len(pf_rows) == 12 * 2 * 2
    assert all(r["tie_breaker"] == "volume_24h" for r in pf_rows)
