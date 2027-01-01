"""Testes unitários offline do 17º scanner shadow read-only: C43_LS_2R_CAP50 | 2H."""

from __future__ import annotations

import math
import shutil
from pathlib import Path
from typing import Any

import pytest

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.data import BitgetPublicClient
from bitget_lab.engine import EntrySignal
from bitget_lab.paper.c43_ls_cap50_2h_scanner import (
    C43_LS_2R_CAP50_SPEC,
    run_paper_c43_ls_cap50_2h_cycle,
)
from bitget_lab.paper.c43_scanner import (
    build_paper_observation_profiles,
    load_or_init_scanner_state,
)
from bitget_lab.paper.unified_dashboard import (
    DEFAULT_SCANNER_SPECS,
    ScannerBranchSpec,
    build_unified_snapshot,
)
from bitget_lab.risk import CostModelConfig, StopModelConfig, compute_r_target_price

ONE_HOUR = 3_600_000
TWO_HOURS = 2 * ONE_HOUR
FOUR_HOURS = 4 * ONE_HOUR
NOW_MS = 1_798_329_600_000 + 600_000  # 2026-12-27T00:10:00Z
LAST_2H_CLOSE = (NOW_MS // TWO_HOURS) * TWO_HOURS


def _make_fake_http(
    hours_back: int,
    *,
    symbols: tuple[str, ...] = ("BTCUSDT",),
    drop_last_bar_for: set[str] | None = None,
    include_forming_bar: bool = False,
    captured_candle_calls: list[dict[str, Any]] | None = None,
    base_price: float = 100.0,
) -> Any:
    start_ms = LAST_2H_CLOSE - hours_back * ONE_HOUR
    dropped = drop_last_bar_for or set()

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
                        "lastPr": f"{base_price:.2f}",
                        "markPrice": f"{base_price:.2f}",
                    }
                    for idx, sym in enumerate(symbols)
                ],
            }
        if url.endswith("history-fund-rate"):
            return {"code": "00000", "msg": "ok", "data": []}

        if captured_candle_calls is not None:
            captured_candle_calls.append({"url": url, "params": dict(params)})

        sym = str(params["symbol"])
        step = FOUR_HOURS if params["granularity"] == "4H" else ONE_HOUR
        st = int(params["startTime"])
        en = int(params["endTime"])
        lim = int(params["limit"])

        # Emula a semântica real da Bitget (PR #52): omite a última barra fechada
        # quando endTime <= LAST_2H_CLOSE.
        upper_closed = LAST_2H_CLOSE - step if sym in dropped else LAST_2H_CLOSE
        stamps = []
        for t in range(start_ms, upper_closed, step):
            if not (st <= t <= en):
                continue
            if en <= LAST_2H_CLOSE and (t + step) == LAST_2H_CLOSE:
                continue
            stamps.append(t)
        if include_forming_bar and sym not in dropped:
            forming_ts = LAST_2H_CLOSE
            if st <= forming_ts <= en:
                stamps.append(forming_ts)
        stamps = stamps[-lim:]

        rows = []
        for t in stamps:
            if t >= LAST_2H_CLOSE:
                rows.append([str(t), "1.00", "9999.00", "0.10", "5000.00", "99999", "9999999"])
            else:
                i = (t - start_ms) / ONE_HOUR
                px = base_price + 0.01 * math.sin(i / 6.0)
                rows.append(
                    [
                        str(t),
                        f"{px:.2f}",
                        f"{px + 0.25:.2f}",
                        f"{px - 0.25:.2f}",
                        f"{px:.2f}",
                        "1000",
                        "100000",
                    ]
                )
        return {"code": "00000", "msg": "ok", "data": rows}

    return _fake


def test_c43_cap50_spec_isolation_and_cron_non_collision() -> None:
    assert LIVE_TRADING_ENABLED is False
    spec = C43_LS_2R_CAP50_SPEC
    assert spec.scanner_id == "C43_LS_2R_CAP50"
    assert spec.strategy_id == "C43"
    assert spec.timeframe == "2H"
    assert spec.side_mode == "LONG_AND_SHORT"
    assert spec.exit_mode.mode_id == "fixed_2_0r"
    assert spec.filter_mode == "4H_EMA200_CAUSAL"
    assert spec.margin_cap_rule == "CAP_MARGIN_50PCT"
    assert spec.max_margin_fraction_of_cash == 0.50
    assert spec.cron_utc == "49 */2 * * *"
    assert spec.branch == "paper-state/c43-ls-cap50-2h"
    assert spec.branch != "paper-state/c43-ls-2h"
    assert spec.state_dir != "state/paper_c43_ls_2h"
    assert spec.reports_dir != "reports/paper_c43_ls_2h"

    # Painel unificado registra os 17 scanners mantendo os 16 anteriores sem colisão de cron
    assert len(DEFAULT_SCANNER_SPECS) == 17
    assert spec.branch in {s.branch for s in DEFAULT_SCANNER_SPECS}
    dash_mins = {
        s.cron_utc.split()[0] for s in DEFAULT_SCANNER_SPECS if s.branch != spec.branch
    }
    assert spec.cron_utc.split()[0] not in dash_mins

    existing_mins: set[str] = set()
    for p in Path(".github/workflows").glob("*.yml"):
        if p.name == "paper_c43_ls_cap50_2h_scanner.yml":
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            if "cron:" in line:
                expr = line.split('"')[1]
                existing_mins.update(expr.split()[0].split(","))
    assert spec.cron_utc.split()[0] not in existing_mins


def test_c43_cap50_buffer_plus_one_strict_cutoff_and_closed_counter(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []
    client = BitgetPublicClient(
        http_get=_make_fake_http(
            C43_LS_2R_CAP50_SPEC.lookback_1h_hours + 24 * 5,
            symbols=("BTCUSDT", "ETHUSDT"),
            drop_last_bar_for={"ETHUSDT"},
            include_forming_bar=True,
            captured_candle_calls=calls,
        ),
        sleep_fn=lambda _s: None,
        request_interval_seconds=0.0,
    )
    status = run_paper_c43_ls_cap50_2h_cycle(
        state_dir=tmp_path / "state",
        reports_dir=tmp_path / "reports",
        now_utc_ms=NOW_MS,
        client=client,
    )

    max_end_by_key: dict[tuple[str, str, str], int] = {}
    for c in calls:
        key = (str(c["url"]), str(c["params"]["symbol"]), str(c["params"]["granularity"]))
        en = int(c["params"]["endTime"])
        max_end_by_key[key] = max(max_end_by_key.get(key, 0), en)
    assert len(max_end_by_key) == 6
    for (_url, _sym, gran), max_en in max_end_by_key.items():
        if gran == "1H":
            assert max_en == LAST_2H_CLOSE + ONE_HOUR - 1
        elif gran == "4H":
            assert max_en == LAST_2H_CLOSE + FOUR_HOURS - 1

    # Barras em formação descartadas (1H mkt + 1H mark + 4H macro para BTCUSDT)
    assert status["forming_bars_discarded"] == 3
    # Contador gravado estritamente após confirmar fechamento em LAST_2H_CLOSE
    assert status["symbols_scanned_with_closed_bar"] == 1
    assert status["symbols_scanned_with_closed_2h"] == 1
    assert status["margin_cap_rule"] == "CAP_MARGIN_50PCT"
    assert status["live_trading_enabled"] is False


def test_c43_cap50_caps_margin_without_changing_stop_and_dashboard_compat(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import bitget_lab.paper.c43_ls_cap50_2h_scanner as mod

    # Stop curto (~0.25%): sizing padrão usaria quase 100% do caixa; CAP_MARGIN_50PCT deve
    # limitar margem+taxa a <= 50% do caixa livre sem alterar stop_price nem target_price.
    def _fake_generate_signals(**kwargs: Any) -> tuple[list[EntrySignal], list[Any]]:
        bars = kwargs["bars"]
        idx = len(bars) - 1
        last_close = bars[idx].close
        sig = EntrySignal(
            strategy_id="C43",
            signal_bar_index=idx,
            side="LONG",
            order_type="MARKET_NEXT_OPEN",
            stop_config=StopModelConfig(mode="explicit"),
            explicit_stop_price=round(last_close - 0.25, 2),
        )
        return [sig], []

    monkeypatch.setattr(mod, "generate_strategy_signals", _fake_generate_signals)
    monkeypatch.setattr(mod, "apply_causal_filter", lambda sigs, *_a, **_kw: sigs)

    client = BitgetPublicClient(
        http_get=_make_fake_http(C43_LS_2R_CAP50_SPEC.lookback_1h_hours + 24 * 5),
        sleep_fn=lambda _s: None,
        request_interval_seconds=0.0,
    )
    sdir = tmp_path / "state"
    rdir = tmp_path / "reports"
    costs = CostModelConfig()
    slip_rate = (costs.slippage_bps + 0.5 * costs.spread_bps) / 10_000.0

    s1 = run_paper_c43_ls_cap50_2h_cycle(
        state_dir=sdir,
        reports_dir=rdir,
        now_utc_ms=NOW_MS,
        client=client,
        cost_model=costs,
    )
    assert s1["signals_detected_count"] == 1
    assert s1["cap_margin_applied_count"] >= 1

    profiles = build_paper_observation_profiles()
    state = load_or_init_scanner_state(
        sdir, profiles, strategy_id=C43_LS_2R_CAP50_SPEC.scanner_id
    )
    ps50 = state["profiles"]["reference_50_5x"]
    op = ps50["open_positions"][0]
    sig_row = s1["signals_top5"][0]

    # Stop e TP permanecem idênticos ao stop explícito original (sem alargar/mover stop)
    entry_px = float(sig_row["bar_close"]) * (1.0 + slip_rate)
    expected_stop = round(float(sig_row["explicit_stop_price"]), 2)
    expected_tp = compute_r_target_price(
        side="LONG",
        entry_price=entry_px,
        initial_stop_price=expected_stop,
        r_multiple=2.0,
        tick_size=0.01,
    )
    assert op["stop_price"] == pytest.approx(expected_stop, abs=0.01)
    assert op["target_price"] == pytest.approx(expected_tp, abs=0.02)
    assert op["margin_cap_rule"] == "CAP_MARGIN_50PCT"
    assert op["margin_cap_applied"] is True
    # Margem + taxa de entrada <= 50% do capital livre inicial (US$ 50 * 0.50 = US$ 25)
    assert float(op["margin_usdt"]) + float(op["entry_fee"]) <= 25.0 + 1e-6

    # Isolamento contra C43_LS_2R nativo
    with pytest.raises(ValueError, match="State strategy mismatch"):
        load_or_init_scanner_state(sdir, profiles, strategy_id="C43_LS_2R")

    # Idempotência no mesmo candle 2H
    s2 = run_paper_c43_ls_cap50_2h_cycle(
        state_dir=sdir,
        reports_dir=rdir,
        now_utc_ms=NOW_MS,
        client=client,
        cost_model=costs,
    )
    assert s2["already_processed_bar"] is True
    assert s2["cycles_completed"] == 1

    # Compatibilidade direta com o painel unificado (sem modificar o painel)
    snap_root = tmp_path / "snapshots"
    slug = C43_LS_2R_CAP50_SPEC.branch.split("/")[-1]
    shutil.copytree(sdir, snap_root / slug / C43_LS_2R_CAP50_SPEC.state_dir)
    shutil.copytree(rdir, snap_root / slug / C43_LS_2R_CAP50_SPEC.reports_dir)
    spec_dash = ScannerBranchSpec(
        C43_LS_2R_CAP50_SPEC.branch,
        C43_LS_2R_CAP50_SPEC.reports_dir,
        C43_LS_2R_CAP50_SPEC.state_dir,
        C43_LS_2R_CAP50_SPEC.cron_utc,
        C43_LS_2R_CAP50_SPEC.family,
        C43_LS_2R_CAP50_SPEC.timeframe,
    )
    unified = build_unified_snapshot(snapshots_root=snap_root, specs=(spec_dash,))
    assert unified["scanners_count"] == 1
    assert unified["scanners"][0]["strategy"] == "C43_LS_2R_CAP50"
    assert unified["scanners"][0]["sha256_verified"] is True
    assert unified["scanners"][0]["timeframe"] == "2H"
