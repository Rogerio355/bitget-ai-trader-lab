"""Offline deterministic test for Lote 3 altcoin universe probe."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bitget_lab.data import BitgetPublicClient
from bitget_lab.research.batch3_altcoins_probe import (
    AltcoinProbeSettings,
    run_altcoin_universe_probe,
)

NOW_MS = int(datetime(2026, 12, 25, 12, 0, tzinfo=UTC).timestamp() * 1000)
DAY_MS = 86_400_000


def test_altcoin_universe_probe_excludes_majors_and_ranks_volatility(tmp_path: Path) -> None:
    def _fake_http(url: str, params: dict[str, Any]) -> dict[str, Any]:
        if url.endswith("/contracts"):
            return {
                "code": "00000",
                "msg": "ok",
                "data": [
                    {
                        "symbol": sym,
                        "symbolStatus": "normal",
                        "pricePlace": "4",
                        "priceEndStep": "1",
                        "sizeMultiplier": "1",
                        "minTradeNum": "1",
                        "minTradeUSDT": "5",
                        "maxLever": "50",
                        "makerFeeRate": "0.0002",
                        "takerFeeRate": "0.0006",
                        "keepMarginRate": "0.005",
                    }
                    for sym in ("BTCUSDT", "ALT1USDT", "ALT2USDT", "NEWUSDT")
                ],
            }
        if url.endswith("/tickers"):
            return {
                "code": "00000",
                "msg": "ok",
                "data": [
                    {
                        "symbol": "BTCUSDT",
                        "lastPr": "90000",
                        "usdtVolume": "100000000",
                        "high24h": "95000",
                        "low24h": "85000",
                    },
                    {
                        "symbol": "ALT1USDT",
                        "lastPr": "1.2",
                        "usdtVolume": "45000000",
                        "high24h": "1.35",
                        "low24h": "1.10",
                    },
                    {
                        "symbol": "ALT2USDT",
                        "lastPr": "0.5",
                        "usdtVolume": "20000000",
                        "high24h": "0.54",
                        "low24h": "0.48",
                    },
                    {
                        "symbol": "NEWUSDT",
                        "lastPr": "2.0",
                        "usdtVolume": "30000000",
                        "high24h": "2.4",
                        "low24h": "1.8",
                    },
                ],
            }
        sym = params["symbol"]
        gran = params["granularity"]
        st = int(params["startTime"])
        if gran == "1D":
            rows = []
            pad = 0.12 if sym == "ALT1USDT" else 0.04
            for i in range(30):
                ts = NOW_MS - (30 - i) * DAY_MS
                rows.append([str(ts), "1.0", str(1.0 + pad), str(1.0 - pad), "1.0", "1000", "1000"])
            return {"code": "00000", "msg": "ok", "data": rows}
        # NEWUSDT não tem histórico em 2025 nem início de 2026
        if sym == "NEWUSDT":
            return {"code": "00000", "msg": "ok", "data": []}
        return {
            "code": "00000",
            "msg": "ok",
            "data": [[str(st), "1.0", "1.02", "0.98", "1.01", "500", "500"]],
        }

    client = BitgetPublicClient(
        http_get=_fake_http, sleep_fn=lambda _s: None, request_interval_seconds=0.0
    )
    summary = run_altcoin_universe_probe(
        AltcoinProbeSettings(now_ms=NOW_MS, target_selection_count=10, output_dir=str(tmp_path)),
        client=client,
    )
    assert summary["live_trading_enabled"] is False
    assert "BTCUSDT" not in summary["selected_symbols"]
    assert "NEWUSDT" not in summary["selected_symbols"]
    assert summary["excluded_recent_listings_lt_12m_in_top_k"] == 1
    assert summary["selected_symbols"] == ["ALT1USDT", "ALT2USDT"]
    assert (tmp_path / "altcoins_selected_batch3.csv").exists()
