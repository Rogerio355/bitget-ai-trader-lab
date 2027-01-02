"""Offline unit tests for 8H shadow scanners: C01_LONG_8H and S54_LONG_8H."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from bitget_lab.data import BitgetPublicClient
from bitget_lab.paper.c43_scanner import (
    FOUR_HOURS_MS,
    ONE_HOUR_MS,
    build_paper_observation_profiles,
    load_or_init_scanner_state,
)
from bitget_lab.paper.htf_8h_shadow_scanner import (
    CAP_MARGIN_FRACTION,
    CAP_MARGIN_RULE_ID,
    HTF_8H_SHADOW_SPECS,
    run_paper_8h_shadow_cycle,
)
from bitget_lab.paper.unified_dashboard import (
    DEFAULT_SCANNER_SPECS,
    build_unified_snapshot,
    write_unified_reports,
)
from bitget_lab.risk import CostModelConfig

EIGHT_HOURS_MS = 8 * ONE_HOUR_MS
NOW_MS = 1_798_368_000_000 + 15 * 60_000
LAST_8H_CLOSE = (NOW_MS // EIGHT_HOURS_MS) * EIGHT_HOURS_MS


def _make_fake_http(
    *,
    hours_back: int = 1600,
    include_forming_bar: bool = True,
    stale_last_close_ms: int | None = None,
    recorded_candle_calls: list[dict[str, Any]] | None = None,
    keltner_breakout_last_bar: bool = False,
    hammer_last_bar: bool = False,
    future_shock: bool = False,
    min_trade_usdt: str = "5",
) -> Any:
    start_ms = LAST_8H_CLOSE - hours_back * ONE_HOUR_MS
    max_close_ms = stale_last_close_ms if stale_last_close_ms is not None else LAST_8H_CLOSE

    def _fake(url: str, params: dict[str, Any]) -> dict[str, Any]:
        if url.endswith("/contracts"):
            return {
                "code": "00000",
                "msg": "ok",
                "data": [
                    {
                        "symbol": "TESTUSDT",
                        "baseCoin": "TEST",
                        "symbolStatus": "normal",
                        "pricePlace": "2",
                        "priceEndStep": "1",
                        "sizeMultiplier": "0.01",
                        "minTradeNum": "0.01",
                        "minTradeUSDT": min_trade_usdt,
                        "maxLever": "20",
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
                        "symbol": "TESTUSDT",
                        "usdtVolume": "25000000",
                        "lastPr": "120.00",
                        "markPrice": "120.02",
                    }
                ],
            }
        if url.endswith("history-fund-rate"):
            return {"code": "00000", "msg": "ok", "data": []}

        step = FOUR_HOURS_MS if params["granularity"] == "4H" else ONE_HOUR_MS
        st = int(params["startTime"])
        en = int(params["endTime"])
        lim = int(params["limit"])
        if recorded_candle_calls is not None:
            recorded_candle_calls.append(
                {
                    "url": url,
                    "granularity": params["granularity"],
                    "startTime": st,
                    "endTime": en,
                }
            )
        end_bound = max_close_ms + (step if include_forming_bar else 0)
        stamps = [t for t in range(start_ms, end_bound, step) if st <= t <= en][-lim:]
        rows = []
        last_8h_open = LAST_8H_CLOSE - EIGHT_HOURS_MS
        for t in stamps:
            if t >= max_close_ms:
                px = 999.0 if future_shock else 130.0
                rows.append(
                    [
                        str(t),
                        f"{px:.2f}",
                        f"{px + 1:.2f}",
                        f"{px - 1:.2f}",
                        f"{px:.2f}",
                        "100",
                        "12000",
                    ]
                )
                continue
            i = (t - start_ms) / ONE_HOUR_MS
            base = 80.0 + 0.005 * i + 0.6 * math.sin(i / 6.0)
            o = base - 0.15
            c = base + 0.15
            h = c + 0.85
            lo = o - 0.85
            if keltner_breakout_last_bar and step == ONE_HOUR_MS and t >= last_8h_open:
                # Forte rompimento altista na última barra 8H fechada acima do canal de Keltner
                o = base
                c = base + 12.0
                h = c + 0.5
                lo = o - 0.3
            elif hammer_last_bar and step == ONE_HOUR_MS:
                # Pequeno recuo nos últimos candles com martelo claro na última barra 8H fechada
                if last_8h_open - 40 * ONE_HOUR_MS <= t < last_8h_open:
                    o = base - 1.5
                    c = base - 1.7
                    h = o + 0.2
                    lo = c - 0.2
                elif t == last_8h_open:
                    o = base - 2.0
                    c = base - 1.9
                    h = base - 1.85
                    lo = base - 8.0
                elif t > last_8h_open:
                    o = base - 1.9
                    c = base - 1.85
                    h = base - 1.80
                    lo = base - 2.0
            rows.append(
                [
                    str(t),
                    f"{o:.2f}",
                    f"{h:.2f}",
                    f"{lo:.2f}",
                    f"{c:.2f}",
                    "1000",
                    "100000",
                ]
            )
        return {"code": "00000", "msg": "ok", "data": rows}

    return _fake


def test_htf_8h_specs_and_unified_registry_no_cron_collision() -> None:
    assert set(HTF_8H_SHADOW_SPECS.keys()) == {"C01_LONG_8H", "S54_LONG_8H"}
    assert len(DEFAULT_SCANNER_SPECS) == 19
    branches = [s.branch for s in DEFAULT_SCANNER_SPECS]
    assert len(branches) == len(set(branches))

    all_minutes: set[str] = {"45", "47"}  # unified dashboard (45) + funding/OI collector (47)
    for spec in DEFAULT_SCANNER_SPECS:
        mins = spec.cron_utc.split()[0].split(",")
        for m in mins:
            assert m not in all_minutes, f"Cron minute collision: {m} on {spec.branch}"
            all_minutes.add(m)

    for sid, spec in HTF_8H_SHADOW_SPECS.items():
        assert spec.timeframe == "8H"
        assert spec.hours_per_bar == 8
        assert spec.side_mode == "LONG"
        assert spec.filter_mode == "4H_EMA200_CAUSAL"
        assert spec.margin_cap_rule == CAP_MARGIN_RULE_ID
        assert spec.max_margin_fraction_of_cash == CAP_MARGIN_FRACTION
        assert spec.branch in branches, f"{sid} branch missing from DEFAULT_SCANNER_SPECS"
        # Lookback + hours_per_bar não cai na borda de 200 barras do BitgetPublicClient
        assert (spec.lookback_1h_hours + spec.hours_per_bar) % 200 != 0
        assert spec.macro_4h_bars >= 260 and spec.macro_4h_bars % 200 != 0


@pytest.mark.parametrize("scanner_id", ["C01_LONG_8H", "S54_LONG_8H"])
def test_htf_8h_buffer_plus_one_bar_causality_and_idempotency(
    tmp_path: Path, scanner_id: str
) -> None:
    spec = HTF_8H_SHADOW_SPECS[scanner_id]
    calls_base: list[dict[str, Any]] = []
    client_base = BitgetPublicClient(
        http_get=_make_fake_http(
            include_forming_bar=True,
            recorded_candle_calls=calls_base,
            future_shock=False,
        ),
        sleep_fn=lambda _s: None,
        request_interval_seconds=0.0,
    )
    client_shock = BitgetPublicClient(
        http_get=_make_fake_http(
            include_forming_bar=True,
            future_shock=True,
        ),
        sleep_fn=lambda _s: None,
        request_interval_seconds=0.0,
    )
    sdir_a = tmp_path / f"{scanner_id}_a_state"
    rdir_a = tmp_path / f"{scanner_id}_a_rep"
    sdir_b = tmp_path / f"{scanner_id}_b_state"
    rdir_b = tmp_path / f"{scanner_id}_b_rep"

    st_a = run_paper_8h_shadow_cycle(
        spec=spec, state_dir=sdir_a, reports_dir=rdir_a, now_utc_ms=NOW_MS, client=client_base
    )
    st_b = run_paper_8h_shadow_cycle(
        spec=spec, state_dir=sdir_b, reports_dir=rdir_b, now_utc_ms=NOW_MS, client=client_shock
    )

    # Trava de segurança e campos obrigatórios
    assert st_a["live_trading_enabled"] is False
    assert st_a["strategy"] == scanner_id
    assert st_a["timeframe"] == "8H"
    assert st_a["macro_filter"] == "4H_EMA200_CAUSAL"
    assert st_a["margin_cap_rule"] == CAP_MARGIN_RULE_ID
    assert st_a["cycles_completed"] == 1
    assert st_a["symbols_scanned_with_closed_bar"] == 1
    assert st_a["symbols_scanned_with_closed_2h"] == 1
    assert st_a["forming_bars_discarded"] >= 3  # 1H mkt + 1H mark + 4H

    # Buffer +1 barra em end_ms (PR #52)
    h1_calls = [c for c in calls_base if c["granularity"] == "1H"]
    h4_calls = [c for c in calls_base if c["granularity"] == "4H"]
    assert h1_calls and h4_calls
    expected_h1_start = LAST_8H_CLOSE - (spec.lookback_1h_hours + spec.hours_per_bar) * ONE_HOUR_MS
    assert max(c["endTime"] for c in h1_calls) == LAST_8H_CLOSE + ONE_HOUR_MS - 1
    assert min(c["startTime"] for c in h1_calls) == expected_h1_start
    assert max(c["endTime"] for c in h4_calls) == LAST_8H_CLOSE + FOUR_HOURS_MS - 1

    # Causalidade: perturbação futura na barra em formação não altera SHA-256 nem sinais
    assert st_a["signals_detected_count"] == st_b["signals_detected_count"]
    assert st_a["state_sha256"] == st_b["state_sha256"]
    assert (sdir_a / "scanner_state.sha256").exists()

    # Idempotência no mesmo candle 8H fechado
    st_dup = run_paper_8h_shadow_cycle(
        spec=spec, state_dir=sdir_a, reports_dir=rdir_a, now_utc_ms=NOW_MS, client=client_base
    )
    assert st_dup["already_processed_bar"] is True
    assert st_dup["cycles_completed"] == 1

    # Guarda contra colisão de estratégia no mesmo state_dir
    with pytest.raises(ValueError, match="State strategy mismatch"):
        load_or_init_scanner_state(
            sdir_a, build_paper_observation_profiles(), strategy_id="OTHER_STRATEGY"
        )


def test_htf_8h_stale_bar_not_counted_as_scanned(tmp_path: Path) -> None:
    spec = HTF_8H_SHADOW_SPECS["C01_LONG_8H"]
    client = BitgetPublicClient(
        http_get=_make_fake_http(stale_last_close_ms=LAST_8H_CLOSE - EIGHT_HOURS_MS),
        sleep_fn=lambda _s: None,
        request_interval_seconds=0.0,
    )
    st = run_paper_8h_shadow_cycle(
        spec=spec,
        state_dir=tmp_path / "state",
        reports_dir=tmp_path / "reports",
        now_utc_ms=NOW_MS,
        client=client,
    )
    assert st["symbols_scanned_with_closed_bar"] == 0
    assert st["symbols_scanned_with_closed_2h"] == 0
    assert st["signals_detected_count"] == 0


def test_s54_8h_signal_cap50_and_unified_dashboard_compat(tmp_path: Path) -> None:
    snap_root = tmp_path / "snaps"
    for scanner_id, spec in HTF_8H_SHADOW_SPECS.items():
        slug = spec.branch.split("/")[-1]
        base = snap_root / slug
        client = BitgetPublicClient(
            http_get=_make_fake_http(
                keltner_breakout_last_bar=(scanner_id == "S54_LONG_8H"),
                hammer_last_bar=(scanner_id == "C01_LONG_8H"),
            ),
            sleep_fn=lambda _s: None,
            request_interval_seconds=0.0,
        )
        st = run_paper_8h_shadow_cycle(
            spec=spec,
            state_dir=base / spec.state_dir,
            reports_dir=base / spec.reports_dir,
            now_utc_ms=NOW_MS,
            client=client,
            cost_model=CostModelConfig(slippage_bps=3.0, spread_bps=2.0),
        )
        assert st["timeframe"] == "8H"
        assert (base / spec.reports_dir / "DASHBOARD.md").exists()
        if scanner_id == "S54_LONG_8H":
            assert st["signals_detected_count"] == 1
            state_obj = json.loads(
                (base / spec.state_dir / "scanner_state.json").read_text(encoding="utf-8")
            )
            for pid, cap in (("reference_50_5x", 50.0), ("reference_20_5x", 20.0)):
                ops = state_obj["profiles"][pid]["open_positions"]
                assert len(ops) == 1, f"Expected 1 open position for {pid}"
                op = ops[0]
                assert op["margin_cap_rule"] == CAP_MARGIN_RULE_ID
                assert op["margin_usdt"] + op["entry_fee"] <= cap * CAP_MARGIN_FRACTION + 1e-4

    target_branches = {"paper-state/c01-long-8h", "paper-state/s54-long-8h"}
    specs = tuple(s for s in DEFAULT_SCANNER_SPECS if s.branch in target_branches)
    payload = build_unified_snapshot(
        snapshots_root=snap_root, specs=specs, generated_utc="2027-01-02T10:30:00Z"
    )
    assert payload["live_trading_enabled"] is False
    assert payload["scanners_count"] == 2
    assert {s["strategy"] for s in payload["scanners"]} == {"C01_LONG_8H", "S54_LONG_8H"}
    assert all(s["timeframe"] == "8H" for s in payload["scanners"])
    assert all(s["sha256_verified"] is True for s in payload["scanners"])

    out_dir = tmp_path / "unified_out"
    write_unified_reports(payload, out_dir)
    md = (out_dir / "COMPARATIVO_GLOBAL.md").read_text(encoding="utf-8")
    assert "`C01_LONG_8H` | `8H`" in md
    assert "`S54_LONG_8H` | `8H`" in md
    assert md.count("`OK`") == 2
