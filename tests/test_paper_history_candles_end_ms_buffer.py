"""Testes de regressão do buffer +1 barra em end_ms e contador de barras fechadas.

Cobre os 6 módulos corrigidos em `src/bitget_lab/paper/`:
- `c43_scanner.py`
- `combined_1c_1o_scanner.py`
- `s32_scanner.py`
- `s60_scanner.py`
- `lote13_scanner.py` (modos 2H e 30m)
- `lote15_htf_scanner.py` (C43_LS_3_5R 12H)
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from bitget_lab.data import BitgetPublicClient
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.paper import (
    c43_scanner,
    combined_1c_1o_scanner,
    lote13_scanner,
    lote15_htf_scanner,
    s32_scanner,
    s60_scanner,
)
from bitget_lab.paper.c43_scanner import (
    FOUR_HOURS_MS,
    ONE_HOUR_MS,
    PaperC43ScannerSettings,
    _filter_strictly_closed,
    run_paper_c43_scanner_cycle,
)
from bitget_lab.paper.combined_1c_1o_scanner import (
    PaperCombined1C1OSettings,
    run_paper_combined_1c_1o_cycle,
)
from bitget_lab.paper.lote13_scanner import (
    LOTE13_SCANNER_SPECS,
    THIRTY_MIN_MS,
    run_lote13_paper_scanner_cycle,
)
from bitget_lab.paper.lote15_htf_scanner import (
    LOTE15_SCANNER_SPECS,
    run_lote15_paper_scanner_cycle,
)
from bitget_lab.paper.s32_scanner import (
    PaperS32ScannerSettings,
    run_paper_s32_scanner_cycle,
)
from bitget_lab.paper.s60_scanner import (
    PaperS60ScannerSettings,
    run_paper_s60_scanner_cycle,
)

# 2026-12-27T00:00:00Z — múltiplo exato de 30m, 1H, 2H, 4H, 6H e 12H
LAST_CLOSE_MS = 1_798_329_600_000
HISTORY_HOURS_BACK = 900  # > 720h (12H) e 600h (2H)
STEP_BY_GRANULARITY = {
    "30m": THIRTY_MIN_MS,
    "1H": ONE_HOUR_MS,
    "4H": FOUR_HOURS_MS,
}
SCANNER_CASES = [
    "c43_2h",
    "combined_2h",
    "s32_2h",
    "s60_2h",
    "lote13_2h",
    "lote13_30m",
    "lote15_12h",
]


def _iso_utc(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000.0, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _make_fake_http(
    *,
    emulate_bitget_boundary_drop: bool = True,
    omit_final_bar_always: bool = False,
    seen_end_ms: list[tuple[str, int]] | None = None,
) -> Any:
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

        gran = str(params["granularity"])
        step = STEP_BY_GRANULARITY[gran]
        st = int(params["startTime"])
        en = int(params["endTime"])
        lim = int(params["limit"])
        if seen_end_ms is not None:
            seen_end_ms.append((gran, en))

        start_ms = LAST_CLOSE_MS - HISTORY_HOURS_BACK * ONE_HOUR_MS
        # Inclui a barra de buffer aberta em LAST_CLOSE_MS (fecha em LAST_CLOSE_MS + step)
        upper_bound = LAST_CLOSE_MS + step
        stamps = []
        for t in range(start_ms, upper_bound + 1, step):
            if not ((st - step) <= t <= en):
                continue
            bar_close = t + step
            if omit_final_bar_always and bar_close >= LAST_CLOSE_MS:
                continue
            if emulate_bitget_boundary_drop and en <= LAST_CLOSE_MS and bar_close == LAST_CLOSE_MS:
                continue
            stamps.append(t)
        stamps = stamps[-lim:]

        rows = []
        for t in stamps:
            i = (t - start_ms) / ONE_HOUR_MS
            base = 65000.0 + 10.0 * i + 100.0 * math.sin(i / 12.0)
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


def _run_case(
    case: str,
    tmp_path: Path,
    client: BitgetPublicClient,
    now_ms: int,
) -> dict[str, Any]:
    sdir = tmp_path / f"{case}_state"
    rdir = tmp_path / f"{case}_reports"
    if case == "c43_2h":
        return run_paper_c43_scanner_cycle(
            settings=PaperC43ScannerSettings(
                state_dir=sdir,
                reports_dir=rdir,
                request_interval_seconds=0.0,
            ),
            now_utc_ms=now_ms,
            client=client,
        )
    if case == "combined_2h":
        return run_paper_combined_1c_1o_cycle(
            settings=PaperCombined1C1OSettings(
                state_dir=sdir,
                reports_dir=rdir,
                request_interval_seconds=0.0,
            ),
            now_utc_ms=now_ms,
            client=client,
        )
    if case == "s32_2h":
        return run_paper_s32_scanner_cycle(
            settings=PaperS32ScannerSettings(
                state_dir=sdir,
                reports_dir=rdir,
                request_interval_seconds=0.0,
            ),
            now_utc_ms=now_ms,
            client=client,
        )
    if case == "s60_2h":
        return run_paper_s60_scanner_cycle(
            settings=PaperS60ScannerSettings(
                state_dir=sdir,
                reports_dir=rdir,
                request_interval_seconds=0.0,
            ),
            now_utc_ms=now_ms,
            client=client,
        )
    if case == "lote13_2h":
        return run_lote13_paper_scanner_cycle(
            spec=LOTE13_SCANNER_SPECS["C43_LS_2R"],
            state_dir=sdir,
            reports_dir=rdir,
            now_utc_ms=now_ms,
            client=client,
        )
    if case == "lote13_30m":
        return run_lote13_paper_scanner_cycle(
            spec=LOTE13_SCANNER_SPECS["C34_LONG_3_5R"],
            state_dir=sdir,
            reports_dir=rdir,
            now_utc_ms=now_ms,
            client=client,
        )
    if case == "lote15_12h":
        return run_lote15_paper_scanner_cycle(
            spec=LOTE15_SCANNER_SPECS["C43_LS_3_5R"],
            state_dir=sdir,
            reports_dir=rdir,
            now_utc_ms=now_ms,
            client=client,
        )
    raise AssertionError(f"Unknown case: {case}")


def _patch_signal_hook(
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    observed_closes: list[tuple[int, int]],
    emit_signal_on_last_bar: bool,
) -> None:
    if case in {"c43_2h", "combined_2h", "s32_2h", "s60_2h"}:
        module = {
            "c43_2h": c43_scanner,
            "combined_2h": combined_1c_1o_scanner,
            "s32_2h": s32_scanner,
            "s60_2h": s60_scanner,
        }[case]

        def _fake_filtered(
            arm: Any,
            bars: Sequence[OHLCVBar],
            macro_4h: Sequence[OHLCVBar],
        ) -> tuple[list[EntrySignal], list[Any]]:
            observed_closes.append(
                (bars[-1].close_timestamp_ms, macro_4h[-1].close_timestamp_ms)
            )
            if emit_signal_on_last_bar and (
                case != "combined_2h" or arm.arm_id == "C43_SHORT_2R"
            ):
                sig = EntrySignal(
                    strategy_id=arm.strategy_id,
                    signal_bar_index=len(bars) - 1,
                    side="SHORT",
                )
                return [sig], []
            return [], []

        monkeypatch.setattr(module, "_generate_filtered_signals", _fake_filtered)
        return

    module = lote13_scanner if case.startswith("lote13_") else lote15_htf_scanner

    def _fake_gen(
        *,
        strategy_id: str,
        bars: Sequence[OHLCVBar],
        side_mode: str,
        stop_config: Any,
        exit_config: Any,
        htf_bars: Sequence[OHLCVBar] | None = None,
    ) -> tuple[list[EntrySignal], list[Any]]:
        last_4h = htf_bars[-1].close_timestamp_ms if htf_bars else -1
        observed_closes.append((bars[-1].close_timestamp_ms, last_4h))
        if emit_signal_on_last_bar:
            side = "LONG" if side_mode == "LONG" else "SHORT"
            sig = EntrySignal(
                strategy_id=strategy_id,
                signal_bar_index=len(bars) - 1,
                side=side,
            )
            return [sig], []
        return [], []

    def _fake_filter(
        entries: Sequence[EntrySignal],
        bars: Sequence[OHLCVBar],
        macro_4h: Sequence[OHLCVBar],
        filter_mode: str,
    ) -> list[EntrySignal]:
        observed_closes.append(
            (bars[-1].close_timestamp_ms, macro_4h[-1].close_timestamp_ms)
        )
        return list(entries)

    monkeypatch.setattr(module, "generate_strategy_signals", _fake_gen)
    monkeypatch.setattr(module, "apply_causal_filter", _fake_filter)


@pytest.mark.parametrize("case", SCANNER_CASES)
def test_end_ms_buffer_recovers_final_bar_and_counts_signal(
    case: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_end_ms: list[tuple[str, int]] = []
    observed_closes: list[tuple[int, int]] = []
    _patch_signal_hook(monkeypatch, case, observed_closes, emit_signal_on_last_bar=True)

    client = BitgetPublicClient(
        http_get=_make_fake_http(
            emulate_bitget_boundary_drop=True,
            omit_final_bar_always=False,
            seen_end_ms=seen_end_ms,
        ),
        sleep_fn=lambda _s: None,
        request_interval_seconds=0.0,
    )
    now_ms = LAST_CLOSE_MS + 5 * 60_000
    status = _run_case(case, tmp_path, client, now_ms)

    assert seen_end_ms, f"{case} did not call history-candles"
    for gran, en in seen_end_ms:
        expected_max = LAST_CLOSE_MS + STEP_BY_GRANULARITY[gran]
        assert en <= expected_max
    # BitgetPublicClient.fetch_candles envia endTime = end_ms - 1 no último chunk
    for gran in {g for g, _ in seen_end_ms}:
        max_en = max(en for g, en in seen_end_ms if g == gran)
        assert max_en == LAST_CLOSE_MS + STEP_BY_GRANULARITY[gran] - 1

    assert status["symbols_scanned_with_closed_2h"] == 1
    if "symbols_scanned_with_closed_bar" in status:
        assert status["symbols_scanned_with_closed_bar"] == 1
    assert status["signals_detected_count"] == 1
    assert status["forming_bars_discarded"] > 0
    assert observed_closes
    for bar_close, macro_close in observed_closes:
        assert bar_close == LAST_CLOSE_MS
        if macro_close != -1:
            assert macro_close <= LAST_CLOSE_MS


@pytest.mark.parametrize("case", SCANNER_CASES)
def test_delayed_cron_discards_buffer_bar_without_lookahead(
    case: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed_closes: list[tuple[int, int]] = []
    _patch_signal_hook(monkeypatch, case, observed_closes, emit_signal_on_last_bar=False)

    client = BitgetPublicClient(
        http_get=_make_fake_http(
            emulate_bitget_boundary_drop=True,
            omit_final_bar_always=False,
        ),
        sleep_fn=lambda _s: None,
        request_interval_seconds=0.0,
    )
    # Emula cron atrasado além do fechamento da barra de buffer, dentro do mesmo bucket do TF
    if case == "lote15_12h":
        now_ms = LAST_CLOSE_MS + FOUR_HOURS_MS + 5 * 60_000
    elif case == "lote13_30m":
        now_ms = LAST_CLOSE_MS + 25 * 60_000
    else:
        now_ms = LAST_CLOSE_MS + ONE_HOUR_MS + 5 * 60_000

    status = _run_case(case, tmp_path, client, now_ms)

    assert status["last_closed_2h_close_utc"] == _iso_utc(LAST_CLOSE_MS)
    if "last_closed_bar_close_utc" in status:
        assert status["last_closed_bar_close_utc"] == _iso_utc(LAST_CLOSE_MS)
    assert status["symbols_scanned_with_closed_2h"] == 1
    assert status["forming_bars_discarded"] > 0
    assert observed_closes
    for bar_close, macro_close in observed_closes:
        assert bar_close == LAST_CLOSE_MS
        if macro_close != -1:
            assert macro_close <= LAST_CLOSE_MS


def test_filter_strictly_closed_discards_buffer_bar_past_now_plus_one_bar() -> None:
    closed_bar = OHLCVBar(
        timestamp_ms=LAST_CLOSE_MS - THIRTY_MIN_MS,
        close_timestamp_ms=LAST_CLOSE_MS,
        open=100.0,
        high=101.0,
        low=99.0,
        close=100.5,
        volume=10.0,
    )
    buffer_bar = OHLCVBar(
        timestamp_ms=LAST_CLOSE_MS,
        close_timestamp_ms=LAST_CLOSE_MS + THIRTY_MIN_MS,
        open=100.5,
        high=102.0,
        low=100.0,
        close=101.5,
        volume=12.0,
    )
    # Mesmo com now_ms > LAST_CLOSE_MS + 2 barras, o cutoff fixado em LAST_CLOSE_MS descarta
    # a barra de buffer sem look-ahead.
    kept = _filter_strictly_closed([closed_bar, buffer_bar], LAST_CLOSE_MS)
    assert kept == (closed_bar,)


@pytest.mark.parametrize("case", SCANNER_CASES)
def test_missing_final_bar_does_not_inflate_closed_counter(
    case: str,
    tmp_path: Path,
) -> None:
    client = BitgetPublicClient(
        http_get=_make_fake_http(
            emulate_bitget_boundary_drop=True,
            omit_final_bar_always=True,
        ),
        sleep_fn=lambda _s: None,
        request_interval_seconds=0.0,
    )
    now_ms = LAST_CLOSE_MS + 5 * 60_000
    status = _run_case(case, tmp_path, client, now_ms)

    assert status["symbols_scanned_with_closed_2h"] == 0
    if "symbols_scanned_with_closed_bar" in status:
        assert status["symbols_scanned_with_closed_bar"] == 0
    assert status["signals_detected_count"] == 0
