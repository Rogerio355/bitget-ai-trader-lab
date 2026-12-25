"""Offline test of the first empirical batch pipeline using a mocked public Bitget API."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.research import FirstBatchSettings, run_first_empirical_batch

DAY = 86_400_000
START = 1_735_689_600_000  # 2025-01-01T00:00:00Z
END = START + 60 * DAY
STEP = {"15m": 900_000, "1H": 3_600_000, "4H": 14_400_000}


def _price(ts: int, mark: bool) -> float:
    i = (ts - START) / 3_600_000
    base = 100 + 8 * math.sin(i / 40) + 3 * math.sin(i / 7) + (0.01 if mark else 0.0)
    return base


def _fake_http_get(url: str, params: dict[str, Any]) -> dict[str, Any]:
    if url.endswith("/contracts"):
        row = {
            "symbol": "SOLUSDT",
            "pricePlace": "2",
            "priceEndStep": "1",
            "sizeMultiplier": "0.1",
            "minTradeNum": "0.1",
            "minTradeUSDT": "5",
            "maxLever": "50",
            "makerFeeRate": "0.0002",
            "takerFeeRate": "0.0006",
            "keepMarginRate": "0.005",
        }
        return {"code": "00000", "msg": "ok", "data": [row]}
    if url.endswith("/history-fund-rate"):
        page = int(params["pageNo"])
        if page > 1:
            return {"code": "00000", "msg": "ok", "data": []}
        evs = [
            {"fundingTime": str(START + k * 8 * 3_600_000), "fundingRate": "0.0001"}
            for k in range(int((END - START) / (8 * 3_600_000)) - 1, -1, -1)
        ]
        return {"code": "00000", "msg": "ok", "data": evs[:100]}
    step = STEP[params["granularity"]]
    start, end, limit = int(params["startTime"]), int(params["endTime"]), int(params["limit"])
    mark = url.endswith("history-mark-candles")
    stamps = [t for t in range(START, END, step) if start <= t <= end][-limit:]
    rows = []
    for t in stamps:
        o = _price(t, mark)
        c = _price(t + step, mark)
        rows.append(
            [
                str(t),
                f"{o:.4f}",
                f"{max(o, c) + 0.3:.4f}",
                f"{min(o, c) - 0.3:.4f}",
                f"{c:.4f}",
                "1000",
                "100000",
            ]
        )
    return {"code": "00000", "msg": "ok", "data": rows}


def test_first_batch_pipeline_offline_accounting_and_sealed_holdout(tmp_path: Path) -> None:
    cache = MarketDataCache(tmp_path / "cache")
    client = BitgetPublicClient(http_get=_fake_http_get, cache=cache, sleep_fn=lambda _s: None)
    settings = FirstBatchSettings(
        start_ms=START,
        end_ms=END,
        symbols=("SOLUSDT",),
        timeframes=("1H", "4H"),
        mtf_pairs=(("1H", "4H"),),
        max_workers=1,
        top_n=3,
        output_dir=str(tmp_path / "out"),
        cache_dir=str(tmp_path / "cache"),
    )
    manifest = run_first_empirical_batch(settings, client=client)
    assert manifest["live_trading_enabled"] is False
    assert manifest["holdout_unlocked"] is False
    assert manifest["accounting_ok_planned_eq_exec_fail_disc"] is True
    # 2 TF x (117 single + 5 mtf only for 1H) x 3 sides = (117*3)*2 + 5*3
    assert manifest["accounting_totals"]["planned"] == 117 * 3 * 2 + 5 * 3
    out = tmp_path / "out"
    for name in (
        "data_quality_report.csv",
        "chronological_split.csv",
        "phase_a_ranking.csv",
        "phase_b_reference_baseline.csv",
        "manifest.json",
    ):
        assert (out / name).exists()
    split = (out / "chronological_split.csv").read_text(encoding="utf-8")
    assert "True" in split
    assert json.loads((out / "manifest.json").read_text())["data_source"] == (
        "bitget_public_v2_real"
    )
