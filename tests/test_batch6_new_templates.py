"""Offline unit tests for Lote 6: 12 new templates + C43_LONG_2R, MTF S69, and portfolio sim."""

from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Any

from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.research.batch6_new_templates import (
    BATCH6_STRATEGIES,
    Batch6Settings,
    run_batch6_aggregate_and_portfolio,
    run_batch6_shard,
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


def test_batch6_arm_composition_and_isolation() -> None:
    assert len(BATCH6_STRATEGIES) == 13
    ids = [a.arm_id for a in BATCH6_STRATEGIES]
    assert len(ids) == len(set(ids))
    assert "C43_LONG_2R" in ids
    assert "S69_LONG_ATR2R" in ids
    assert sum(1 for a in BATCH6_STRATEGIES if a.side_mode == "LONG") == 7
    assert sum(1 for a in BATCH6_STRATEGIES if a.side_mode == "SHORT") == 6
    # All arms strictly directional (no LONG_AND_SHORT blending)
    assert all(a.side_mode in ("LONG", "SHORT") for a in BATCH6_STRATEGIES)


def test_batch6_shards_and_portfolio_scanner_offline(tmp_path: Path) -> None:
    cache = MarketDataCache(tmp_path / "cache")
    client = BitgetPublicClient(
        http_get=_fake_http, cache=cache, sleep_fn=lambda _s: None, request_interval_seconds=0.0
    )
    settings = Batch6Settings(
        start_ms=START,
        end_ms=END,
        symbols=("AAAUSDT", "BBBUSDT"),
        timeframes=("1H", "2H"),
        output_dir=str(tmp_path / "out"),
        cache_dir=str(tmp_path / "cache"),
    )
    for idx in range(2):
        run_batch6_shard(shard_index=idx, num_shards=2, settings=settings, client=client)

    manifest = run_batch6_aggregate_and_portfolio(num_shards=2, settings=settings, client=client)
    assert manifest["live_trading_enabled"] is False
    assert manifest["holdout_final_unlocked"] is False
    assert manifest["holdout_all_untouched"] is True
    assert manifest["tie_breaker"] == "volume_24h"
    assert manifest["long_arms_count"] == 7
    assert manifest["short_arms_count"] == 6
    assert manifest["accounting_ok"] is True
    assert manifest["accounting_totals"] == {
        "planned": 2 * 2 * 13,
        "executed": 2 * 2 * 13,
        "failed": 0,
        "discarded": 0,
    }

    out = tmp_path / "out"
    for fname in (
        "manifest.json",
        "data_quality_report.csv",
        "data_quality_report.json",
        "chronological_split.csv",
        "accounting.csv",
        "per_symbol_results.csv",
        "market_wide_summary.csv",
        "market_wide_summary.json",
        "market_wide_side_breakdown.csv",
        "portfolio_scanner_simulation.csv",
        "portfolio_scanner_simulation.json",
    ):
        assert (out / fname).exists()

    with (out / "market_wide_summary.csv").open(encoding="utf-8") as fp:
        ms_rows = list(csv.DictReader(fp))
    assert len(ms_rows) == 13 * 2
    assert all("expectancy_r" in r and "aggregate_profit_factor" in r for r in ms_rows)

    with (out / "portfolio_scanner_simulation.csv").open(encoding="utf-8") as fp:
        pf_rows = list(csv.DictReader(fp))
    assert len(pf_rows) == 13 * 2 * 2
    assert all(r["tie_breaker"] == "volume_24h" for r in pf_rows)
