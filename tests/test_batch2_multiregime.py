"""Offline tests for Lote Empírico 2: macro regime 4H causal filter and retention probe."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from bitget_lab.data import BitgetPublicClient
from bitget_lab.engine.types import EntrySignal, OHLCVBar
from bitget_lab.research.batch2_multiregime import (
    apply_macro_regime_filter,
    probe_bitget_api_retention,
)

ONE_H = 3_600_000
FOUR_H = 14_400_000
START = 1_704_067_200_000  # 2024-01-01T00:00:00Z


def test_macro_regime_4h_filter_is_strictly_causal() -> None:
    # 220 barras 4H em tendência de alta clara -> close > EMA200
    htf_bars = [
        OHLCVBar(
            timestamp_ms=START + i * FOUR_H,
            close_timestamp_ms=START + (i + 1) * FOUR_H,
            open=100.0 + i * 0.5,
            high=101.0 + i * 0.5,
            low=99.0 + i * 0.5,
            close=100.5 + i * 0.5,
            volume=1000.0,
        )
        for i in range(220)
    ]
    # LTF alinhado ao fechamento da barra 210
    ltf_bars = [
        OHLCVBar(
            timestamp_ms=htf_bars[210].close_timestamp_ms - ONE_H,
            close_timestamp_ms=htf_bars[210].close_timestamp_ms,
            open=205.0,
            high=206.0,
            low=204.0,
            close=205.5,
            volume=500.0,
        )
    ]
    long_sig = EntrySignal(strategy_id="S01", side="LONG", signal_bar_index=0, order_type="MARKET")
    short_sig = EntrySignal(
        strategy_id="S01", side="SHORT", signal_bar_index=0, order_type="MARKET"
    )

    kept = apply_macro_regime_filter([long_sig, short_sig], ltf_bars, htf_bars, ema_period=200)
    assert [s.side for s in kept] == ["LONG"]

    # Perturbar barras 4H FUTURAS (após índice 210) não pode alterar a decisão em 210
    htf_perturbed = list(htf_bars)
    for k in range(211, 220):
        b = htf_perturbed[k]
        htf_perturbed[k] = OHLCVBar(
            b.timestamp_ms, b.close_timestamp_ms, 1.0, 2.0, 0.5, 1.0, b.volume
        )
    kept_perturbed = apply_macro_regime_filter(
        [long_sig, short_sig], ltf_bars, htf_perturbed, ema_period=200
    )
    assert [s.side for s in kept_perturbed] == ["LONG"]


def test_probe_bitget_api_retention_offline(tmp_path: Path) -> None:
    def _fake_http(url: str, params: dict[str, Any]) -> dict[str, Any]:
        if url.endswith("/history-fund-rate"):
            if int(params["pageNo"]) > 1:
                return {"code": "00000", "msg": "ok", "data": []}
            return {
                "code": "00000",
                "msg": "ok",
                "data": [{"fundingTime": str(START + 86_400_000), "fundingRate": "0.0001"}],
            }
        st = int(params["startTime"])
        return {
            "code": "00000",
            "msg": "ok",
            "data": [[str(st), "100", "101", "99", "100.5", "10", "1000"]],
        }

    client = BitgetPublicClient(
        http_get=_fake_http, sleep_fn=lambda _s: None, request_interval_seconds=0.0
    )
    end_ms = START + 365 * 86_400_000
    summary = probe_bitget_api_retention(
        start_ms=START,
        end_ms=end_ms,
        symbols=("BTCUSDT",),
        timeframes=("1H", "4H"),
        output_dir=tmp_path / "probe",
        client=client,
    )
    assert summary["live_trading_enabled"] is False
    assert summary["total_http_chunks_market_and_mark"] == (
        math.ceil((365 * 24) / 200) * 2 + math.ceil((365 * 6) / 200) * 2
    )
    assert (tmp_path / "probe" / "api_retention_probe.csv").exists()
    assert (tmp_path / "probe" / "probe_summary.json").exists()
