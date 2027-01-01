"""Testes unitários do 16º scanner shadow read-only: C05_LONG_HYBRID_SWING5 | 4H."""

from __future__ import annotations

import math
import shutil
from pathlib import Path
from typing import Any

import pytest

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.data import BitgetPublicClient
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.paper.c05_long_hybrid_swing5_4h_scanner import (
    C05_LONG_HYBRID_SWING5_SPEC,
    compute_causal_swing5_level,
    run_paper_c05_long_hybrid_swing5_4h_cycle,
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
from bitget_lab.research.batch23_confluences_exits import compute_swing5_structural_stop
from bitget_lab.risk import CostModelConfig, StopModelConfig, compute_r_target_price

ONE_HOUR = 3_600_000
FOUR_HOURS = 4 * ONE_HOUR
NOW_MS = 1_798_300_000_000
LAST_4H_CLOSE = (NOW_MS // FOUR_HOURS) * FOUR_HOURS


def _make_fake_http(
    hours_back: int,
    *,
    symbols: tuple[str, ...] = ("BTCUSDT",),
    drop_last_bar_for: set[str] | None = None,
    include_forming_bar: bool = False,
    captured_candle_calls: list[dict[str, Any]] | None = None,
) -> Any:
    start_ms = LAST_4H_CLOSE - hours_back * ONE_HOUR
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
                        "pricePlace": "1",
                        "priceEndStep": "1",
                        "sizeMultiplier": "0.00001",
                        "minTradeNum": "0.00001",
                        "minTradeUSDT": "5",
                        "maxLever": "125",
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
                        "usdtVolume": str(1_500_000_000 - idx * 100_000_000),
                        "lastPr": "65000.0",
                        "markPrice": "65002.0",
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
        # quando endTime <= LAST_4H_CLOSE, sem criar buracos nas páginas intermediárias.
        upper_closed = LAST_4H_CLOSE - step if sym in dropped else LAST_4H_CLOSE
        stamps = []
        for t in range(start_ms, upper_closed, step):
            if not (st <= t <= en):
                continue
            if en <= LAST_4H_CLOSE and (t + step) == LAST_4H_CLOSE:
                continue
            stamps.append(t)
        if include_forming_bar and sym not in dropped:
            forming_ts = LAST_4H_CLOSE
            if st <= forming_ts <= en:
                stamps.append(forming_ts)
        stamps = stamps[-lim:]

        rows = []
        for t in stamps:
            i = (t - start_ms) / ONE_HOUR
            base = 65000.0 + 10.0 * i + 200.0 * math.sin(i / 24.0)
            o = base - 5.0
            c = base + 5.0
            # Vela em formação com spike extremo: nunca pode vazar para o cálculo
            if t >= LAST_4H_CLOSE:
                rows.append([str(t), "1.0", "999999.0", "0.5", "500000.0", "99999", "99999999"])
            else:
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


def test_c05_swing5_spec_isolation_and_cron_non_collision() -> None:
    assert LIVE_TRADING_ENABLED is False
    spec = C05_LONG_HYBRID_SWING5_SPEC
    assert spec.scanner_id == "C05_LONG_HYBRID_SWING5"
    assert spec.strategy_id == "C05"
    assert spec.timeframe == "4H"
    assert spec.hours_per_bar == 4
    assert spec.side_mode == "LONG"
    assert spec.stop_model == "swing5_cap_3atr"
    assert spec.swing_window_bars == 5
    assert spec.swing_atr_cap_mult == 3.0
    assert spec.exit_mode.mode_id == "hybrid_p50_2_0r_be_trail"
    assert spec.filter_mode == "4H_EMA200_CAUSAL"
    assert spec.cron_utc == "41 */4 * * *"
    assert spec.branch == "paper-state/c05-long-hybrid-swing5-4h"
    assert spec.branch != "paper-state/c05-long-4h"
    assert spec.state_dir != "state/paper_c05_long_4h"
    assert spec.reports_dir != "reports/paper_c05_long_4h"
    assert spec.lookback_1h_hours == 1200
    assert spec.convergence_check == "ema200"

    # Painel unificado registra os 17 scanners mantendo os 16 anteriores e cron sem colisão
    assert len(DEFAULT_SCANNER_SPECS) == 17
    assert spec.branch in {s.branch for s in DEFAULT_SCANNER_SPECS}
    existing_mins = {
        s.cron_utc.split()[0] for s in DEFAULT_SCANNER_SPECS if s.branch != spec.branch
    }
    assert spec.cron_utc.split()[0] not in existing_mins

    wf_txt = Path(
        ".github/workflows/paper_c05_long_hybrid_swing5_4h_scanner.yml"
    ).read_text(encoding="utf-8")
    assert "41 */4 * * *" in wf_txt
    assert "paper-state/c05-long-hybrid-swing5-4h" in wf_txt
    assert "scripts/run_paper_c05_long_hybrid_swing5_4h_scanner.py" in wf_txt


def test_c05_swing5_buffer_plus_one_strict_cutoff_and_closed_counter(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []
    client = BitgetPublicClient(
        http_get=_make_fake_http(
            C05_LONG_HYBRID_SWING5_SPEC.lookback_1h_hours + 24 * 5,
            symbols=("BTCUSDT", "ETHUSDT"),
            drop_last_bar_for={"ETHUSDT"},
            include_forming_bar=True,
            captured_candle_calls=calls,
        ),
        sleep_fn=lambda _s: None,
        request_interval_seconds=0.0,
    )
    sdir = tmp_path / "state"
    rdir = tmp_path / "reports"
    status = run_paper_c05_long_hybrid_swing5_4h_cycle(
        state_dir=sdir,
        reports_dir=rdir,
        now_utc_ms=NOW_MS,
        client=client,
    )

    # Buffer +1 barra exigido (PR #52) na chamada inicial (maior endTime) de 1H (mkt/mark) e 4H
    assert len(calls) > 0
    max_end_by_key: dict[tuple[str, str, str], int] = {}
    for c in calls:
        key = (str(c["url"]), str(c["params"]["symbol"]), str(c["params"]["granularity"]))
        en = int(c["params"]["endTime"])
        max_end_by_key[key] = max(max_end_by_key.get(key, 0), en)
    assert len(max_end_by_key) == 6  # (BTC, ETH) x (1H mkt, 1H mark, 4H macro)
    for (_url, _sym, gran), max_en in max_end_by_key.items():
        if gran == "1H":
            assert max_en == LAST_4H_CLOSE + ONE_HOUR - 1
        elif gran == "4H":
            assert max_en == LAST_4H_CLOSE + FOUR_HOURS - 1

    # Barras em formação descartadas (1H mkt + 1H mark + 4H macro para BTCUSDT)
    assert status["forming_bars_discarded"] == 3
    # Apenas BTCUSDT possui candle 4H fechado exatamente em LAST_4H_CLOSE
    assert status["symbols_scanned_with_closed_bar"] == 1
    assert status["symbols_scanned_with_closed_2h"] == 1
    assert status["stop_model"] == "swing5_cap_3atr"
    assert status["live_trading_enabled"] is False
    assert (sdir / "scanner_state.sha256").exists()


def test_causal_swing5_level_truncation_and_cap_3atr() -> None:
    def _bar(i: int, lo: float, hi: float, cl: float) -> OHLCVBar:
        ts = i * FOUR_HOURS
        return OHLCVBar(
            timestamp_ms=ts,
            close_timestamp_ms=ts + FOUR_HOURS,
            open=cl,
            high=hi,
            low=lo,
            close=cl,
            volume=100.0,
        )

    lows = [100.0, 99.0, 90.0, 95.0, 96.0, 97.0, 80.0, 50.0]
    bars_full = tuple(_bar(i, lo, lo + 5.0, lo + 3.0) for i, lo in enumerate(lows))
    bars_trunc = bars_full[:6]

    # Janela de 5 barras no índice 5: índices 1..5 -> min(low) = 90.0 (futuro 80.0/50.0 ignorado)
    lvl_full = compute_causal_swing5_level(bars_full, signal_bar_index=5, side="LONG")
    lvl_trunc = compute_causal_swing5_level(bars_trunc, signal_bar_index=5, side="LONG")
    assert lvl_full == lvl_trunc == 90.0

    # Cap em 3.0 * ATR14: raw_dist = 100 - 80 = 20 > 3 * 5 = 15 -> stop = 100 - 15 = 85.0
    capped = compute_swing5_structural_stop(
        side="LONG",
        entry_price=100.0,
        swing_level=80.0,
        atr_value=5.0,
        tick_size=0.1,
        atr_cap_mult=3.0,
    )
    assert capped == pytest.approx(85.0)

    # Sem acionar o cap: raw_dist = 100 - 94 = 6 < 3 * 5 = 15 -> stop = 94.0
    uncapped = compute_swing5_structural_stop(
        side="LONG",
        entry_price=100.0,
        swing_level=94.0,
        atr_value=5.0,
        tick_size=0.1,
        atr_cap_mult=3.0,
    )
    assert uncapped == pytest.approx(94.0)


def test_c05_swing5_applies_structural_stop_idempotency_and_dashboard_compat(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import bitget_lab.paper.c05_long_hybrid_swing5_4h_scanner as mod

    def _fake_generate_signals(**kwargs: Any) -> tuple[list[EntrySignal], list[Any]]:
        bars = kwargs["bars"]
        idx = len(bars) - 1
        sig = EntrySignal(
            strategy_id="C05",
            signal_bar_index=idx,
            side="LONG",
            order_type="MARKET_NEXT_OPEN",
            stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
        )
        return [sig], []

    monkeypatch.setattr(mod, "generate_strategy_signals", _fake_generate_signals)
    monkeypatch.setattr(mod, "apply_causal_filter", lambda sigs, *_a, **_kw: sigs)

    client = BitgetPublicClient(
        http_get=_make_fake_http(C05_LONG_HYBRID_SWING5_SPEC.lookback_1h_hours + 24 * 5),
        sleep_fn=lambda _s: None,
        request_interval_seconds=0.0,
    )
    sdir = tmp_path / "state"
    rdir = tmp_path / "reports"
    costs = CostModelConfig()
    slip_rate = (costs.slippage_bps + 0.5 * costs.spread_bps) / 10_000.0

    s1 = run_paper_c05_long_hybrid_swing5_4h_cycle(
        state_dir=sdir,
        reports_dir=rdir,
        now_utc_ms=NOW_MS,
        client=client,
        cost_model=costs,
    )
    assert s1["signals_detected_count"] == 1
    assert s1["cycles_completed"] == 1
    sig_row = s1["signals_top5"][0]
    assert sig_row["stop_mode"] == "swing5_cap_3atr"

    profiles = build_paper_observation_profiles()
    state = load_or_init_scanner_state(
        sdir, profiles, strategy_id=C05_LONG_HYBRID_SWING5_SPEC.scanner_id
    )
    assert state["timeframe"] == "4H"
    assert state["stop_model"] == "swing5_cap_3atr"

    # Confere que o stop e a parcial 2.0R usam exatamente swing5_cap_3atr (e não ATR 2.0x nativo)
    entry_px = float(sig_row["bar_close"]) * (1.0 + slip_rate)
    expected_stop = compute_swing5_structural_stop(
        side="LONG",
        entry_price=entry_px,
        swing_level=float(sig_row["swing5_level"]),
        atr_value=float(sig_row["atr14"]),
        tick_size=0.1,
        atr_cap_mult=3.0,
    )
    expected_part = compute_r_target_price(
        side="LONG",
        entry_price=entry_px,
        initial_stop_price=expected_stop,
        r_multiple=2.0,
        tick_size=0.1,
    )
    op = state["profiles"]["reference_50_5x"]["open_positions"][0]
    assert op["stop_model"] == "swing5_cap_3atr"
    assert op["swing5_level"] == pytest.approx(float(sig_row["swing5_level"]))
    assert op["stop_price"] == pytest.approx(expected_stop, abs=1e-6)
    assert op["partial_target_price"] == pytest.approx(expected_part, abs=1e-6)

    # Isolamento de estado contra C05_LONG_HYBRID nativo
    with pytest.raises(ValueError, match="State strategy mismatch"):
        load_or_init_scanner_state(sdir, profiles, strategy_id="C05_LONG_HYBRID")

    # Idempotência no mesmo candle 4H
    s2 = run_paper_c05_long_hybrid_swing5_4h_cycle(
        state_dir=sdir,
        reports_dir=rdir,
        now_utc_ms=NOW_MS,
        client=client,
        cost_model=costs,
    )
    assert s2["already_processed_bar"] is True
    assert s2["cycles_completed"] == 1

    # Compatibilidade direta com o parser do painel unificado (sem modificar o painel)
    snap_root = tmp_path / "snapshots"
    slug = C05_LONG_HYBRID_SWING5_SPEC.branch.split("/")[-1]
    shutil.copytree(sdir, snap_root / slug / C05_LONG_HYBRID_SWING5_SPEC.state_dir)
    shutil.copytree(rdir, snap_root / slug / C05_LONG_HYBRID_SWING5_SPEC.reports_dir)
    spec_dash = ScannerBranchSpec(
        C05_LONG_HYBRID_SWING5_SPEC.branch,
        C05_LONG_HYBRID_SWING5_SPEC.reports_dir,
        C05_LONG_HYBRID_SWING5_SPEC.state_dir,
        C05_LONG_HYBRID_SWING5_SPEC.cron_utc,
        C05_LONG_HYBRID_SWING5_SPEC.family,
        C05_LONG_HYBRID_SWING5_SPEC.timeframe,
    )
    unified = build_unified_snapshot(snapshots_root=snap_root, specs=(spec_dash,))
    assert unified["scanners_count"] == 1
    entry = unified["scanners"][0]
    assert entry["strategy"] == "C05_LONG_HYBRID_SWING5"
    assert entry["timeframe"] == "4H"
    assert entry["sha256_verified"] is True
    assert entry["symbols_scanned"] == 1
    assert "C05_LONG_HYBRID_SWING5" in (rdir / "DASHBOARD.md").read_text(encoding="utf-8")
