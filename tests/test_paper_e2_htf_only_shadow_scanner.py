"""Testes unitários do 15º scanner shadow read-only: E2_HTF_ONLY (4H+6H)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.data import BitgetPublicClient
from bitget_lab.paper.c43_scanner import (
    build_paper_observation_profiles,
    load_or_init_scanner_state,
)
from bitget_lab.paper.e2_htf_only_shadow_scanner import (
    E2_BRANCH,
    E2_COMPONENTS,
    E2_CRON_UTC,
    E2_LOOKBACK_1H_HOURS,
    E2_SCANNER_ID,
    run_e2_htf_only_shadow_cycle,
)
from bitget_lab.paper.unified_dashboard import DEFAULT_SCANNER_SPECS

ONE_HOUR = 3_600_000
FOUR_HOURS = 4 * ONE_HOUR
# Alinha ao fechamento 00:00Z / 12:00Z para acionar simultaneamente 2H, 4H e 6H
NOW_MS = 1_798_329_600_000  # 2026-12-27T00:00:00Z (múltiplo de 12H)
LAST_2H_CLOSE = (NOW_MS // (2 * ONE_HOUR)) * (2 * ONE_HOUR)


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
        # Emula borda real da Bitget: omite o último candle fechado se end_ms <= last_close_ms
        stamps = [
            t for t in range(start_ms, LAST_2H_CLOSE + step, step)
            if (st - step) <= t <= en and (en >= LAST_2H_CLOSE or t + step < LAST_2H_CLOSE)
        ][-lim:]
        rows = []
        for t in stamps:
            i = (t - start_ms) / ONE_HOUR
            base = 65000.0 + 10.0 * i + 200.0 * math.sin(i / 24.0)
            o = base - 5.0
            c = base + 5.0
            rows.append(
                [
                    str(t),
                    f"{o:.1f}",
                    f"{c + 30.0:.1f}",
                    f"{o - 40.0:.1f}",
                    f"{c:.1f}",
                    "1000",
                    "65000000",
                ]
            )
        return {"code": "00000", "msg": "ok", "data": rows}

    return _fake


def test_e2_shadow_spec_cron_isolation_and_dashboard_15() -> None:
    assert LIVE_TRADING_ENABLED is False
    assert E2_SCANNER_ID == "E2_HTF_ONLY_SHADOW"
    assert E2_CRON_UTC == "33 */2 * * *"
    assert E2_BRANCH == "paper-state/e2-htf-only-shadow"
    assert E2_LOOKBACK_1H_HOURS == 1800
    assert E2_LOOKBACK_1H_HOURS >= 200 * 6
    assert {c.component_id for c in E2_COMPONENTS} == {
        "C05_LONG_HYBRID",
        "S32_LS_HYBRID",
        "S14_LS_2R",
    }

    wf_txt = Path(".github/workflows/paper_e2_htf_only_shadow_scanner.yml").read_text(
        encoding="utf-8"
    )
    assert E2_CRON_UTC in wf_txt
    assert E2_BRANCH in wf_txt

    existing_crons = [s.cron_utc for s in DEFAULT_SCANNER_SPECS if s.branch != E2_BRANCH]
    assert len(existing_crons) == 14
    assert E2_CRON_UTC.split()[0] not in {c.split()[0] for c in existing_crons}

    assert len(DEFAULT_SCANNER_SPECS) == 15
    assert E2_BRANCH in {s.branch for s in DEFAULT_SCANNER_SPECS}


def test_e2_shadow_offline_cycle_attribution_sha256_and_idempotency(tmp_path: Path) -> None:
    client = BitgetPublicClient(
        http_get=_make_fake_http(E2_LOOKBACK_1H_HOURS + 24 * 5),
        sleep_fn=lambda _s: None,
        request_interval_seconds=0.0,
    )
    sdir = tmp_path / "state"
    rdir = tmp_path / "reports"
    s1 = run_e2_htf_only_shadow_cycle(
        state_dir=sdir,
        reports_dir=rdir,
        now_utc_ms=NOW_MS,
        client=client,
    )
    assert s1["live_trading_enabled"] is False
    assert s1["strategy"] == E2_SCANNER_ID
    assert s1["macro_filter"] == "4H_EMA200_CAUSAL"
    assert s1["tie_breaker"] == "volume_24h"
    assert s1["cycles_completed"] == 1
    assert s1["symbols_scanned_with_closed_bar"] == 1
    assert s1["nan_convergence_skipped"] == 0
    assert set(s1["attribution"].keys()) == {
        "reference_50_5x",
        "reference_20_5x",
        "reference_50_5x_1pct",
    }
    assert set(s1["attribution"]["reference_50_5x"]["by_strategy"].keys()) == {
        "C05_LONG_HYBRID",
        "S32_LS_HYBRID",
        "S14_LS_2R",
    }
    assert set(s1["attribution"]["reference_50_5x"]["by_side"].keys()) == {"LONG", "SHORT"}
    assert (sdir / "scanner_state.sha256").exists()
    md = (rdir / "DASHBOARD.md").read_text(encoding="utf-8")
    assert E2_SCANNER_ID in md
    assert "Atribuição por Estratégia" in md
    assert "Separação `LONG` vs `SHORT`" in md

    s2 = run_e2_htf_only_shadow_cycle(
        state_dir=sdir,
        reports_dir=rdir,
        now_utc_ms=NOW_MS,
        client=client,
    )
    assert s2["already_processed_bar"] is True
    assert s2["cycles_completed"] == 1

    profiles = build_paper_observation_profiles()
    with pytest.raises(ValueError, match="State strategy mismatch"):
        load_or_init_scanner_state(sdir, profiles, strategy_id="C05_LONG_HYBRID")
