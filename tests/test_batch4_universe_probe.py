"""Offline deterministic test for Lote 4 full-universe funnel probe."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bitget_lab.data import BitgetPublicClient
from bitget_lab.research.batch4_universe_probe import (
    UniverseProbeSettings,
    run_full_universe_probe,
)

NOW_MS = int(datetime(2026, 12, 26, 11, 0, tzinfo=UTC).timestamp() * 1000)


def test_full_universe_probe_funnel_accounting(tmp_path: Path) -> None:
    contracts = [
        {
            "symbol": "AAAUSDT",
            "baseCoin": "AAA",
            "symbolStatus": "normal",
            "minTradeUSDT": "5",
            "minTradeNum": "1",
            "sizeMultiplier": "1",
        },
        {
            "symbol": "1000AAAUSDT",
            "baseCoin": "1000AAA",
            "symbolStatus": "normal",
            "minTradeUSDT": "5",
            "minTradeNum": "1",
            "sizeMultiplier": "1",
        },
        {
            "symbol": "USDCUSDT",
            "baseCoin": "USDC",
            "symbolStatus": "normal",
            "minTradeUSDT": "5",
            "minTradeNum": "1",
            "sizeMultiplier": "1",
        },
        {
            "symbol": "LOWVOLUSDT",
            "baseCoin": "LOWVOL",
            "symbolStatus": "normal",
            "minTradeUSDT": "5",
            "minTradeNum": "1",
            "sizeMultiplier": "1",
        },
        {
            "symbol": "BIGMINUSDT",
            "baseCoin": "BIGMIN",
            "symbolStatus": "normal",
            "minTradeUSDT": "10",
            "minTradeNum": "1",
            "sizeMultiplier": "1",
        },
        {
            "symbol": "NEW12MUSDT",
            "baseCoin": "NEW12M",
            "symbolStatus": "normal",
            "minTradeUSDT": "5",
            "minTradeNum": "1",
            "sizeMultiplier": "1",
        },
        {
            "symbol": "DEADUSDT",
            "baseCoin": "DEAD",
            "symbolStatus": "offline",
            "minTradeUSDT": "5",
            "minTradeNum": "1",
            "sizeMultiplier": "1",
        },
    ]
    tickers = [
        {"symbol": "AAAUSDT", "lastPr": "1.0", "usdtVolume": "15000000"},
        {"symbol": "1000AAAUSDT", "lastPr": "1.0", "usdtVolume": "5000000"},
        {"symbol": "USDCUSDT", "lastPr": "1.0", "usdtVolume": "50000000"},
        {"symbol": "LOWVOLUSDT", "lastPr": "1.0", "usdtVolume": "200000"},
        {"symbol": "BIGMINUSDT", "lastPr": "2.0", "usdtVolume": "10000000"},
        {"symbol": "NEW12MUSDT", "lastPr": "1.0", "usdtVolume": "8000000"},
    ]

    def _fake_http(url: str, params: dict[str, Any]) -> dict[str, Any]:
        if url.endswith("/contracts"):
            return {"code": "00000", "msg": "ok", "data": contracts}
        if url.endswith("/tickers"):
            return {"code": "00000", "msg": "ok", "data": tickers}
        sym = params["symbol"]
        st = int(params["startTime"])
        if sym == "NEW12MUSDT" and st < int(datetime(2026, 1, 1, tzinfo=UTC).timestamp() * 1000):
            return {"code": "00000", "msg": "ok", "data": []}
        return {
            "code": "00000",
            "msg": "ok",
            "data": [[str(st), "1", "1.1", "0.9", "1", "10", "10"]],
        }

    client = BitgetPublicClient(
        http_get=_fake_http, sleep_fn=lambda _s: None, request_interval_seconds=0.0
    )
    funnel = run_full_universe_probe(
        UniverseProbeSettings(now_ms=NOW_MS, output_dir=str(tmp_path)), client=client
    )
    assert funnel["live_trading_enabled"] is False
    assert funnel["step_0_total_contracts_api"] == 7
    assert funnel["dropped_inactive_or_delisting"] == 1
    assert funnel["step_1_active_contracts"] == 6
    assert funnel["step_2_clean_crypto_perpetuals"] == 4  # excluiu 1000AAA e USDC
    assert funnel["step_3_volume_24h_ge_1M"] == 3  # excluiu LOWVOL
    assert funnel["step_4_operable_min_notional_le_5"] == 2  # excluiu BIGMIN
    assert funnel["step_5_eligible_ge_12m"] == 2  # AAA e NEW12M
    assert funnel["step_5_eligible_ge_18m"] == 1  # apenas AAA
    assert (tmp_path / "eligible_universe_18m.csv").exists()
    assert (tmp_path / "universe_funnel.json").exists()
