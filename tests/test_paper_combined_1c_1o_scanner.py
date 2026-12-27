"""Offline unit tests for the 4th independent combined 1C+1O read-only paper scanner."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from bitget_lab.data import BitgetPublicClient
from bitget_lab.engine import EntrySignal
from bitget_lab.paper.combined_1c_1o_scanner import (
    ARM_PRIORITY_C43,
    COMBINED_STRATEGY_ID,
    FAMILY_CAPS,
    PaperCombined1C1OSettings,
    run_paper_combined_1c_1o_cycle,
)

ONE_HOUR = 3_600_000
TWO_HOURS = 2 * ONE_HOUR
FOUR_HOURS = 4 * ONE_HOUR
NOW_MS = 1_798_300_000_000
LAST_2H_CLOSE = (NOW_MS // TWO_HOURS) * TWO_HOURS


def _make_fake_http(symbols: tuple[str, ...], hours_back: int) -> Any:
    start_ms = LAST_2H_CLOSE - hours_back * ONE_HOUR

    def _fake(url: str, params: dict[str, Any]) -> dict[str, Any]:
        if url.endswith("/contracts"):
            return {
                "code": "00000",
                "msg": "ok",
                "data": [
                    {
                        "symbol": sym,
                        "baseCoin": sym.removesuffix("USDT"),
                        "symbolStatus": "normal",
                        "pricePlace": "2",
                        "priceEndStep": "1",
                        "sizeMultiplier": "0.1",
                        "minTradeNum": "0.1",
                        "minTradeUSDT": "5",
                        "maxLever": "50",
                        "makerFeeRate": "0.0002",
                        "takerFeeRate": "0.0006",
                    }
                    for sym in symbols
                ],
            }
        if url.endswith("/tickers"):
            return {
                "code": "00000",
                "msg": "ok",
                "data": [
                    {
                        "symbol": sym,
                        "usdtVolume": str(50_000_000 - idx * 5_000_000),
                        "lastPr": "10.0",
                        "markPrice": "10.01",
                    }
                    for idx, sym in enumerate(symbols)
                ],
            }
        if url.endswith("history-fund-rate"):
            return {"code": "00000", "msg": "ok", "data": []}

        step = FOUR_HOURS if params["granularity"] == "4H" else ONE_HOUR
        st = int(params["startTime"])
        en = int(params["endTime"])
        lim = int(params["limit"])
        stamps = [t for t in range(start_ms, LAST_2H_CLOSE, step) if st <= t <= en][-lim:]
        rows = []
        for t in stamps:
            i = (t - start_ms) / ONE_HOUR
            base = 10.0 + 0.15 * math.sin(i / 24.0)
            o = base + 0.01
            c = base - 0.01
            rows.append(
                [
                    str(t),
                    f"{o:.2f}",
                    f"{o + 0.03:.2f}",
                    f"{c - 0.03:.2f}",
                    f"{c:.2f}",
                    "50000",
                    "500000",
                ]
            )
        return {"code": "00000", "msg": "ok", "data": rows}

    return _fake


def test_combined_constants() -> None:
    assert FAMILY_CAPS == {"CANDLES": 1, "OSCILLATOR": 1}
    assert ARM_PRIORITY_C43["C43_SHORT_2R"] < ARM_PRIORITY_C43["C09_SHORT_2R"]
    assert ARM_PRIORITY_C43["C09_SHORT_2R"] < ARM_PRIORITY_C43["S43_SHORT_ATR2R"]


def test_combined_enforces_1c_1o_cap_and_idempotency(tmp_path: Path, monkeypatch: Any) -> None:
    """Força 2 sinais Candles + 1 sinal Oscilador e prova cap 1C+1O + prio_C43 + idempotência."""
    from bitget_lab.paper import combined_1c_1o_scanner as mod

    def _stub_signals(arm: Any, bars: Any, _macro: Any) -> tuple[list[EntrySignal], list[Any]]:
        idx = len(bars) - 1
        sig = EntrySignal(
            signal_bar_index=idx,
            side="SHORT",
            strategy_id=arm.strategy_id,
            order_type="MARKET",
        )
        return [sig], []

    monkeypatch.setattr(mod, "_generate_filtered_signals", _stub_signals)

    client = BitgetPublicClient(
        http_get=_make_fake_http(("AAAUSDT", "BBBUSDT"), 600 + 24 * 45),
        sleep_fn=lambda _s: None,
        request_interval_seconds=0.0,
    )
    settings = PaperCombined1C1OSettings(
        state_dir=tmp_path / "state",
        reports_dir=tmp_path / "reports",
        lookback_1h_hours=600,
    )
    s1 = run_paper_combined_1c_1o_cycle(settings=settings, now_utc_ms=NOW_MS, client=client)
    assert s1["live_trading_enabled"] is False
    assert s1["strategy"] == COMBINED_STRATEGY_ID
    assert s1["already_processed_bar"] is False
    assert s1["cycles_completed"] == 1
    assert s1["signals_detected_count"] == 6  # 2 coins × 3 arms

    # Verifica que abriu exatamente 1 CANDLES (C43 por prio_C43) + 1 OSCILLATOR (S43)
    state_disk = json.loads((settings.state_dir / "scanner_state.json").read_text())
    for pid in ("reference_50_5x", "reference_20_5x", "reference_50_5x_1pct"):
        ops = state_disk["profiles"][pid]["open_positions"]
        assert len(ops) == 2
        fams = [op["family"] for op in ops]
        assert sorted(fams) == ["CANDLES", "OSCILLATOR"]
        candle_op = next(op for op in ops if op["family"] == "CANDLES")
        osc_op = next(op for op in ops if op["family"] == "OSCILLATOR")
        assert candle_op["arm_id"] == "C43_SHORT_2R"
        assert osc_op["arm_id"] == "S43_SHORT_ATR2R"
        assert state_disk["profiles"][pid]["rejections"].get("FAMILY_CAP_REACHED", 0) >= 1

    dash = (settings.reports_dir / "DASHBOARD.md").read_text(encoding="utf-8")
    assert COMBINED_STRATEGY_ID in dash
    assert "1/1 + 1/1" in dash
    assert (settings.state_dir / "scanner_state.sha256").exists()

    # Idempotência no mesmo candle 2H fechado
    s2 = run_paper_combined_1c_1o_cycle(
        settings=settings, now_utc_ms=NOW_MS + 60_000, client=client
    )
    assert s2["already_processed_bar"] is True
    assert s2["cycles_completed"] == 1
    assert s2["state_sha256"] == s1["state_sha256"]
