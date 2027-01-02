"""Offline tests for portfolio shadow scanners (PORT_ALL_4_PLUS_C01 & PORT_ALL_6_NOTIONAL_1_5X)."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from bitget_lab.data import BitgetPublicClient
from bitget_lab.engine import EntrySignal
from bitget_lab.paper.c43_scanner import (
    FOUR_HOURS_MS,
    ONE_HOUR_MS,
    TWO_HOURS_MS,
    build_paper_observation_profiles,
    load_or_init_scanner_state,
)
from bitget_lab.paper.portfolio_shadow_scanner import (
    CAP_MARGIN_RULE_ID,
    NOTIONAL_CAP_RULE_ID,
    PORTFOLIO_SHADOW_SPECS,
    run_paper_portfolio_shadow_cycle,
)
from bitget_lab.paper.unified_dashboard import (
    DEFAULT_SCANNER_SPECS,
    build_unified_snapshot,
    write_unified_reports,
)
from bitget_lab.risk import CostModelConfig, ExitManagementConfig, StopModelConfig

EIGHT_HOURS_MS = 8 * ONE_HOUR_MS
# Alinhado a fechamento 24H (divisível por 2H, 4H, 6H e 8H)
LAST_CLOSE_MS = (1_798_416_000_000 // (24 * ONE_HOUR_MS)) * (24 * ONE_HOUR_MS)
NOW_MS = LAST_CLOSE_MS + 15 * 60_000


def _make_multi_sym_http(
    symbols: list[tuple[str, str]],
    *,
    hours_back: int = 1900,
    include_forming_bar: bool = True,
    stale_last_close_ms: int | None = None,
    recorded_candle_calls: list[dict[str, Any]] | None = None,
    future_shock: bool = False,
    tight_volatility: bool = False,
) -> Any:
    """symbols: list of (symbol, usdtVolume)."""
    start_ms = LAST_CLOSE_MS - hours_back * ONE_HOUR_MS
    max_close_ms = stale_last_close_ms if stale_last_close_ms is not None else LAST_CLOSE_MS

    def _fake(url: str, params: dict[str, Any]) -> dict[str, Any]:
        if url.endswith("/contracts"):
            return {
                "code": "00000",
                "msg": "ok",
                "data": [
                    {
                        "symbol": sym,
                        "baseCoin": sym.replace("USDT", ""),
                        "symbolStatus": "normal",
                        "pricePlace": "2",
                        "priceEndStep": "1",
                        "sizeMultiplier": "0.01",
                        "minTradeNum": "0.01",
                        "minTradeUSDT": "5",
                        "maxLever": "20",
                        "makerFeeRate": "0.0002",
                        "takerFeeRate": "0.0006",
                    }
                    for sym, _ in symbols
                ],
            }
        if url.endswith("/tickers"):
            return {
                "code": "00000",
                "msg": "ok",
                "data": [
                    {
                        "symbol": sym,
                        "usdtVolume": vol,
                        "lastPr": "100.00",
                        "markPrice": "100.02",
                    }
                    for sym, vol in symbols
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
                    "granularity": params["granularity"],
                    "startTime": st,
                    "endTime": en,
                }
            )
        end_bound = max_close_ms + (step if include_forming_bar else 0)
        stamps = [t for t in range(start_ms, end_bound, step) if st <= t <= en][-lim:]
        rows = []
        amp = 0.08 if tight_volatility else 0.6
        wick = 0.05 if tight_volatility else 0.5
        for t in stamps:
            if t >= max_close_ms:
                px = 999.0 if future_shock else 110.0
                rows.append(
                    [
                        str(t),
                        f"{px:.2f}",
                        f"{px + 1:.2f}",
                        f"{px - 1:.2f}",
                        f"{px:.2f}",
                        "100",
                        "10000",
                    ]
                )
                continue
            i = (t - start_ms) / ONE_HOUR_MS
            base = 90.0 + 0.005 * i + amp * math.sin(i / 6.0)
            o = base - 0.03
            c = base + 0.03
            rows.append(
                [
                    str(t),
                    f"{o:.2f}",
                    f"{c + wick:.2f}",
                    f"{o - wick:.2f}",
                    f"{c:.2f}",
                    "1000",
                    "100000",
                ]
            )
        return {"code": "00000", "msg": "ok", "data": rows}

    return _fake


def test_portfolio_shadow_specs_and_21_scanners_no_cron_collision() -> None:
    assert set(PORTFOLIO_SHADOW_SPECS.keys()) == {
        "PORT_ALL_4_PLUS_C01",
        "PORT_ALL_6_NOTIONAL_1_5X",
    }
    p4 = PORTFOLIO_SHADOW_SPECS["PORT_ALL_4_PLUS_C01"]
    p6 = PORTFOLIO_SHADOW_SPECS["PORT_ALL_6_NOTIONAL_1_5X"]
    assert len(p4.components) == 5
    assert len(p6.components) == 6
    assert p4.notional_cap_rule is None and p4.max_notional_equity_mult is None
    assert p6.notional_cap_rule == NOTIONAL_CAP_RULE_ID and p6.max_notional_equity_mult == 1.5
    assert p4.margin_cap_rule == CAP_MARGIN_RULE_ID
    assert p6.margin_cap_rule == CAP_MARGIN_RULE_ID
    assert (p4.lookback_1h_hours + 8) % 200 != 0
    assert p4.macro_4h_bars >= 260 and p4.macro_4h_bars % 200 != 0

    assert len(DEFAULT_SCANNER_SPECS) == 21
    branches = [s.branch for s in DEFAULT_SCANNER_SPECS]
    assert len(branches) == len(set(branches))

    all_minutes: set[str] = {"45", "47"}  # dashboard (45) + funding/OI collector (47)
    for spec in DEFAULT_SCANNER_SPECS:
        for m in spec.cron_utc.split()[0].split(","):
            assert m not in all_minutes, f"Cron collision: minute {m} on {spec.branch}"
            all_minutes.add(m)


@pytest.mark.parametrize("scanner_id", ["PORT_ALL_4_PLUS_C01", "PORT_ALL_6_NOTIONAL_1_5X"])
def test_portfolio_buffer_causality_stale_and_idempotency(
    tmp_path: Path, scanner_id: str
) -> None:
    spec = PORTFOLIO_SHADOW_SPECS[scanner_id]
    calls: list[dict[str, Any]] = []
    client_base = BitgetPublicClient(
        http_get=_make_multi_sym_http(
            [("AAAUSDT", "10000000")],
            include_forming_bar=True,
            recorded_candle_calls=calls,
            future_shock=False,
        ),
        sleep_fn=lambda _s: None,
        request_interval_seconds=0.0,
    )
    client_shock = BitgetPublicClient(
        http_get=_make_multi_sym_http(
            [("AAAUSDT", "10000000")],
            include_forming_bar=True,
            future_shock=True,
        ),
        sleep_fn=lambda _s: None,
        request_interval_seconds=0.0,
    )

    sdir_a, rdir_a = tmp_path / "a_state", tmp_path / "a_rep"
    sdir_b, rdir_b = tmp_path / "b_state", tmp_path / "b_rep"

    st_a = run_paper_portfolio_shadow_cycle(
        spec=spec, state_dir=sdir_a, reports_dir=rdir_a, now_utc_ms=NOW_MS, client=client_base
    )
    st_b = run_paper_portfolio_shadow_cycle(
        spec=spec, state_dir=sdir_b, reports_dir=rdir_b, now_utc_ms=NOW_MS, client=client_shock
    )

    assert st_a["live_trading_enabled"] is False
    assert st_a["strategy"] == scanner_id
    assert st_a["direction_rule"] == "FREE_SIDE"
    assert st_a["tie_breaker"] == "VOLUME_24H"
    assert st_a["symbols_scanned_with_closed_bar"] == 1
    assert st_a["forming_bars_discarded"] >= 3
    assert st_a["state_sha256"] == st_b["state_sha256"]
    assert st_a["signals_detected_count"] == st_b["signals_detected_count"]
    assert (sdir_a / "scanner_state.sha256").exists()

    h1_calls = [c for c in calls if c["granularity"] == "1H"]
    h4_calls = [c for c in calls if c["granularity"] == "4H"]
    expected_h1_start = LAST_CLOSE_MS - (spec.lookback_1h_hours + 8) * ONE_HOUR_MS
    assert max(c["endTime"] for c in h1_calls) == LAST_CLOSE_MS + ONE_HOUR_MS - 1
    assert min(c["startTime"] for c in h1_calls) == expected_h1_start
    assert max(c["endTime"] for c in h4_calls) == LAST_CLOSE_MS + FOUR_HOURS_MS - 1

    # Idempotência
    st_dup = run_paper_portfolio_shadow_cycle(
        spec=spec, state_dir=sdir_a, reports_dir=rdir_a, now_utc_ms=NOW_MS, client=client_base
    )
    assert st_dup["already_processed_bar"] is True
    assert st_dup["cycles_completed"] == 1

    # Barra atrasada não é contabilizada
    client_stale = BitgetPublicClient(
        http_get=_make_multi_sym_http(
            [("AAAUSDT", "10000000")],
            stale_last_close_ms=LAST_CLOSE_MS - TWO_HOURS_MS,
        ),
        sleep_fn=lambda _s: None,
        request_interval_seconds=0.0,
    )
    st_stale = run_paper_portfolio_shadow_cycle(
        spec=spec,
        state_dir=tmp_path / "stale_s",
        reports_dir=tmp_path / "stale_r",
        now_utc_ms=NOW_MS,
        client=client_stale,
    )
    assert st_stale["symbols_scanned_with_closed_bar"] == 0

    with pytest.raises(ValueError, match="State strategy mismatch"):
        load_or_init_scanner_state(
            sdir_a, build_paper_observation_profiles(), strategy_id="OTHER_PORTFOLIO"
        )


def test_portfolio_2_slots_free_side_volume24h_notional_cap_and_unified_compat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Força 3 sinais LONG simultâneos em C43 (2H) competindo por 2 slots globais (FREE_SIDE)
    def _fake_sigs(strategy_id: str, bars: tuple[Any, ...], **kwargs: Any):
        if strategy_id == "C43":
            return (
                [
                    EntrySignal(
                        strategy_id="C43",
                        signal_bar_index=len(bars) - 1,
                        side="LONG",
                        order_type="MARKET_NEXT_OPEN",
                        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                        exit_config=ExitManagementConfig(
                            target_r_multiple=2.0, allow_signal_exit=False
                        ),
                    )
                ],
                [],
            )
        return [], []

    monkeypatch.setattr(
        "bitget_lab.paper.portfolio_shadow_scanner.generate_strategy_signals", _fake_sigs
    )
    monkeypatch.setattr(
        "bitget_lab.paper.portfolio_shadow_scanner.apply_causal_filter",
        lambda entries, *_a, **_kw: list(entries),
    )

    syms = [
        ("LOWUSDT", "2000000"),
        ("TOPUSDT", "90000000"),
        ("MIDUSDT", "30000000"),
    ]
    snap_root = tmp_path / "snaps"
    stops_by_scanner: dict[str, float] = {}
    for scanner_id, spec in PORTFOLIO_SHADOW_SPECS.items():
        slug = spec.branch.split("/")[-1]
        base = snap_root / slug
        client = BitgetPublicClient(
            http_get=_make_multi_sym_http(syms, tight_volatility=True),
            sleep_fn=lambda _s: None,
            request_interval_seconds=0.0,
        )
        st = run_paper_portfolio_shadow_cycle(
            spec=spec,
            state_dir=base / spec.state_dir,
            reports_dir=base / spec.reports_dir,
            now_utc_ms=NOW_MS,
            client=client,
            cost_model=CostModelConfig(slippage_bps=3.0, spread_bps=2.0),
        )
        assert st["signals_detected_count"] == 3
        state_obj = json.loads(
            (base / spec.state_dir / "scanner_state.json").read_text(encoding="utf-8")
        )
        ops = state_obj["profiles"]["reference_50_5x"]["open_positions"]
        # 2 slots globais, FREE_SIDE (ambos LONG permitidos) e desempate VOLUME_24H (TOP + MID)
        assert len(ops) == 2
        assert [op["symbol"] for op in ops] == ["TOPUSDT", "MIDUSDT"]
        stops_by_scanner[scanner_id] = ops[0]["stop_price"]
        if scanner_id == "PORT_ALL_6_NOTIONAL_1_5X":
            # Volatilidade baixa força sizing alto -> MAX_NOTIONAL_1_5X_EQUITY deve limitar notional
            assert ops[0]["notional_usdt"] <= 50.0 * 1.5 + 1e-3
            assert ops[0]["notional_cap_rule"] == NOTIONAL_CAP_RULE_ID
            assert ops[0]["notional_cap_applied"] is True

    # Stop permanece idêntico mesmo com MAX_NOTIONAL_1_5X_EQUITY ativo
    assert (
        stops_by_scanner["PORT_ALL_4_PLUS_C01"]
        == stops_by_scanner["PORT_ALL_6_NOTIONAL_1_5X"]
    )

    target_branches = {
        "paper-state/port-all-4-plus-c01",
        "paper-state/port-all-6-notional-1-5x",
    }
    specs = tuple(s for s in DEFAULT_SCANNER_SPECS if s.branch in target_branches)
    payload = build_unified_snapshot(
        snapshots_root=snap_root, specs=specs, generated_utc="2027-01-02T12:00:00Z"
    )
    assert payload["live_trading_enabled"] is False
    assert payload["scanners_count"] == 2
    assert all(s["sha256_verified"] is True for s in payload["scanners"])
    assert all(s["timeframe"] == "2H-8H" for s in payload["scanners"])

    out_dir = tmp_path / "out"
    write_unified_reports(payload, out_dir)
    md = (out_dir / "COMPARATIVO_GLOBAL.md").read_text(encoding="utf-8")
    assert "`PORT_ALL_4_PLUS_C01` | `2H-8H`" in md
    assert "`PORT_ALL_6_NOTIONAL_1_5X` | `2H-8H`" in md
    assert md.count("`OK`") == 2
