"""Offline unit tests for S32_SHORT_ATR2R | 2H scanner and unified global dashboard."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from bitget_lab.data import BitgetPublicClient
from bitget_lab.paper.c43_scanner import (
    build_paper_observation_profiles,
    load_or_init_scanner_state,
    save_scanner_state,
)
from bitget_lab.paper.s32_scanner import (
    S32_DEFAULT_LOOKBACK_1H_HOURS,
    S32_MIN_2H_BARS,
    S32_STRATEGY_ID,
    PaperS32ScannerSettings,
    run_paper_s32_scanner_cycle,
)
from bitget_lab.paper.unified_dashboard import (
    DEFAULT_SCANNER_SPECS,
    build_unified_snapshot,
    write_unified_reports,
)

ONE_HOUR = 3_600_000
TWO_HOURS = 2 * ONE_HOUR
FOUR_HOURS = 4 * ONE_HOUR
NOW_MS = 1_798_300_000_000
LAST_2H_CLOSE = (NOW_MS // TWO_HOURS) * TWO_HOURS


def _make_fake_http(hours_back: int) -> Any:
    start_ms = LAST_2H_CLOSE - hours_back * ONE_HOUR

    def _fake(url: str, params: dict[str, Any]) -> dict[str, Any]:
        if url.endswith("/contracts"):
            return {
                "code": "00000",
                "msg": "ok",
                "data": [
                    {
                        "symbol": "BTCUSDT",
                        "baseCoin": "BTC",
                        "symbolStatus": "normal",
                        "pricePlace": "1",
                        "priceEndStep": "1",
                        "sizeMultiplier": "0.00001",
                        "minTradeNum": "0.00001",
                        "minTradeUSDT": "5",
                        "maxLever": "125",
                        "makerFeeRate": "0.0002",
                        "takerFeeRate": "0.0006",
                    }
                ],
            }
        if url.endswith("/tickers"):
            return {
                "code": "00000",
                "msg": "ok",
                "data": [
                    {
                        "symbol": "BTCUSDT",
                        "usdtVolume": "1500000000",
                        "lastPr": "65000.0",
                        "markPrice": "65002.0",
                    }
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
            base = 65000.0 - 15.0 * i + 500.0 * math.sin(i / 20.0)
            o = base + 10.0
            c = base - 10.0
            rows.append(
                [
                    str(t),
                    f"{o:.1f}",
                    f"{o + 40.0:.1f}",
                    f"{c - 40.0:.1f}",
                    f"{c:.1f}",
                    "1000",
                    "65000000",
                ]
            )
        return {"code": "00000", "msg": "ok", "data": rows}

    return _fake


def test_s32_scanner_guards_and_lookback() -> None:
    assert S32_DEFAULT_LOOKBACK_1H_HOURS == 600
    assert S32_MIN_2H_BARS == 201
    with pytest.raises(ValueError, match="too small for Triple SMA"):
        run_paper_s32_scanner_cycle(
            settings=PaperS32ScannerSettings(lookback_1h_hours=200), now_utc_ms=NOW_MS
        )
    with pytest.raises(ValueError, match="Expected arm_id"):
        run_paper_s32_scanner_cycle(
            settings=PaperS32ScannerSettings(arm_id="C43_SHORT_2R"), now_utc_ms=NOW_MS
        )


def test_s32_scanner_offline_cycle_sha256_and_idempotency(tmp_path: Path) -> None:
    client = BitgetPublicClient(
        http_get=_make_fake_http(S32_DEFAULT_LOOKBACK_1H_HOURS + 24 * 45),
        sleep_fn=lambda _s: None,
        request_interval_seconds=0.0,
    )
    settings = PaperS32ScannerSettings(
        state_dir=tmp_path / "state",
        reports_dir=tmp_path / "reports",
    )
    s1 = run_paper_s32_scanner_cycle(settings=settings, now_utc_ms=NOW_MS, client=client)
    assert s1["live_trading_enabled"] is False
    assert s1["strategy"] == S32_STRATEGY_ID
    assert s1["timeframe"] == "2H"
    assert s1["macro_filter"] == "4H_EMA200_CAUSAL"
    assert s1["tie_breaker"] == "volume_24h"
    assert s1["lookback_1h_hours"] == 600
    assert s1["cycles_completed"] == 1
    assert s1["symbols_scanned_with_closed_2h"] == 1
    assert (settings.state_dir / "scanner_state.sha256").exists()
    assert S32_STRATEGY_ID in (settings.reports_dir / "DASHBOARD.md").read_text(encoding="utf-8")

    s2 = run_paper_s32_scanner_cycle(settings=settings, now_utc_ms=NOW_MS, client=client)
    assert s2["already_processed_bar"] is True
    assert s2["cycles_completed"] == 1

    profiles = build_paper_observation_profiles()
    with pytest.raises(ValueError, match="State strategy mismatch"):
        load_or_init_scanner_state(settings.state_dir, profiles, strategy_id="S60_SHORT_ATR2R")


def test_unified_dashboard_aggregates_all_scanners_and_pf_er(tmp_path: Path) -> None:
    root = tmp_path / "snaps"
    for idx, spec in enumerate(DEFAULT_SCANNER_SPECS):
        slug = spec.branch.split("/")[-1]
        rdir = root / slug / spec.reports_rel
        sdir = root / slug / spec.state_rel
        rdir.mkdir(parents=True)
        sdir.mkdir(parents=True)
        strat = f"STRAT_{idx}"
        state_obj = {
            "profiles": {
                "reference_50_5x": {
                    "cash_usdt": 52.0 if idx == 0 else 50.0,
                    "open_positions": [],
                    "closed_trades_count": 2 if idx == 0 else 0,
                    "winning_trades_count": 1 if idx == 0 else 0,
                    "max_drawdown_pct": 1.5 if idx == 0 else 0.0,
                    "total_real_funding_usdt": 0.12 if idx == 0 else 0.0,
                    "liquidations_count": 0,
                },
                "reference_20_5x": {
                    "cash_usdt": 20.0,
                    "open_positions": [],
                    "closed_trades_count": 0,
                    "winning_trades_count": 0,
                    "max_drawdown_pct": 0.0,
                    "total_real_funding_usdt": 0.0,
                    "liquidations_count": 0,
                },
                "reference_50_5x_1pct": {
                    "cash_usdt": 50.0,
                    "open_positions": [],
                    "closed_trades_count": 0,
                    "winning_trades_count": 0,
                    "max_drawdown_pct": 0.0,
                    "total_real_funding_usdt": 0.0,
                    "liquidations_count": 0,
                },
            }
        }
        digest = save_scanner_state(sdir, state_obj)
        (rdir / "latest_status.json").write_text(
            json.dumps(
                {
                    "strategy": strat,
                    "last_closed_2h_close_utc": "2026-12-28T08:00:00Z",
                    "updated_utc": "2026-12-28T08:31:00Z",
                    "cycles_completed": 3,
                    "symbols_scanned_with_closed_2h": 110,
                    "signals_detected_count": 0,
                    "forming_bars_discarded": 0,
                    "state_sha256": digest,
                }
            ),
            encoding="utf-8",
        )
        if idx == 0:
            (rdir / "trades_history.csv").write_text(
                "profile_id,net_pnl_usdt,risk_usdt\n"
                "reference_50_5x,3.0,1.0\n"
                "reference_50_5x,-1.0,1.0\n",
                encoding="utf-8",
            )

    payload = build_unified_snapshot(snapshots_root=root, generated_utc="2026-12-28T09:00:00Z")
    assert payload["live_trading_enabled"] is False
    assert payload["scanners_count"] == len(DEFAULT_SCANNER_SPECS) == 21
    branches = {s["branch"] for s in payload["scanners"]}
    assert "paper-state/c43-ls-cap50-2h" in branches
    assert "paper-state/c01-long-8h" in branches
    assert "paper-state/s54-long-8h" in branches
    assert "paper-state/port-all-4-plus-c01" in branches
    assert "paper-state/port-all-6-notional-1-5x" in branches
    p0 = payload["scanners"][0]["profiles"]["reference_50_5x"]
    assert p0["profit_factor"] == 3.0
    assert p0["expectancy_r"] == 1.0
    assert payload["scanners"][0]["sha256_verified"] is True

    out = tmp_path / "out"
    write_unified_reports(payload, out)
    md = (out / "COMPARATIVO_GLOBAL.md").read_text(encoding="utf-8")
    assert "LIVE_TRADING_ENABLED = False" in md
    assert "STRAT_0" in md and "STRAT_5" in md
    assert "3.0000" in md and "+1.0000" in md
    assert (out / "comparativo_global.json").exists()
