"""Offline test for Lote Empírico 3: Phase A per symbol + 2H aggregation + Phase B stop models."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.research.batch3_altcoins import (
    Batch3Settings,
    run_batch3_aggregate_phase_b,
    run_batch3_symbol_phase_a,
)

DAY = 86_400_000
START = 1_735_689_600_000  # 2025-01-01T00:00:00Z
END = START + 90 * DAY
STEP = {"15m": 900_000, "30m": 1_800_000, "1H": 3_600_000, "4H": 14_400_000}


def _px(ts: int, mark: bool) -> float:
    i = (ts - START) / 3_600_000
    return 1.2 + 0.30 * math.sin(i / 40.0) + 0.08 * math.cos(i / 6.0) + (0.001 if mark else 0.0)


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
                f"{max(o, c) + 0.015:.5f}",
                f"{min(o, c) - 0.015:.5f}",
                f"{c:.5f}",
                "5000",
                "6000",
            ]
        )
    return {"code": "00000", "msg": "ok", "data": rows}


def test_batch3_symbol_phase_a_and_aggregate_phase_b_offline(tmp_path: Path) -> None:
    cache = MarketDataCache(tmp_path / "cache")
    client = BitgetPublicClient(
        http_get=_fake_http, cache=cache, sleep_fn=lambda _s: None, request_interval_seconds=0.0
    )
    settings = Batch3Settings(
        start_ms=START,
        end_ms=END,
        symbols=("STRKUSDT",),
        timeframes=("1H", "2H"),
        mtf_pairs=(("1H", "4H"),),
        min_trades_calibration=5,
        top_n_phase_b=2,
        max_workers=1,
        output_dir=str(tmp_path / "out"),
        cache_dir=str(tmp_path / "cache"),
    )
    sym_res = run_batch3_symbol_phase_a(symbol="STRKUSDT", settings=settings, client=client)
    assert any(q["kind"] == "market_2h_from_1h" for q in sym_res["quality_rows"])
    assert all(s["holdout_is_untouched"] is True for s in sym_res["split_rows"])

    manifest = run_batch3_aggregate_phase_b(settings=settings, client=client)
    assert manifest["live_trading_enabled"] is False
    assert manifest["holdout_2026_unlocked"] is False
    assert manifest["accounting_ok"] is True

    out = tmp_path / "out"
    for fname in (
        "manifest.json",
        "data_quality_report.csv",
        "chronological_split.csv",
        "phase_a_accounting.csv",
        "phase_a_ranking.csv",
        "phase_b_stop_comparison.csv",
        "phase_b_stop_model_summary.csv",
    ):
        assert (out / fname).exists()
