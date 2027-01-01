"""Testes unitários offline do coletor contínuo de Funding Rate e Open Interest da Bitget."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

import pytest

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.data import BitgetPublicClient
from bitget_lab.data.funding_oi_collector import (
    DEFAULT_STATE_BRANCH,
    CollectorSettings,
    collect_bitget_funding_oi_snapshot,
    verify_collector_manifest,
)

NOW_1_MS = 1_798_704_000_000  # 2026-12-31T08:00:00Z
NOW_2_MS = NOW_1_MS + 4 * 3_600_000  # 2026-12-31T12:00:00Z
FUND_TS_1 = NOW_1_MS  # evento fechado em 08:00Z
FUND_TS_FUTURE = NOW_1_MS + 3_600_000  # evento futuro (deve ser ignorado no ciclo 1)


def _make_fake_http(
    *,
    oi_ts_ms: int = NOW_1_MS,
    include_future_funding: bool = True,
    missing_mark_for: set[str] | None = None,
    missing_oi_for: set[str] | None = None,
) -> Any:
    miss_mark = missing_mark_for or set()
    miss_oi = missing_oi_for or set()

    def _fake(url: str, params: dict[str, Any]) -> dict[str, Any]:
        if url.endswith("/contracts"):
            return {
                "code": "00000",
                "msg": "ok",
                "data": [
                    {"symbol": "BTCUSDT", "symbolStatus": "normal"},
                    {"symbol": "ETHUSDT", "symbolStatus": "normal"},
                    {"symbol": "ILLIQUSDT", "symbolStatus": "normal"},
                    {"symbol": "BTCUSD", "symbolStatus": "normal"},
                    {"symbol": "DEADUSDT", "symbolStatus": "offline"},
                ],
            }
        if url.endswith("/tickers"):
            rows = [
                {
                    "symbol": "BTCUSDT",
                    "usdtVolume": "150000000",
                    "markPrice": "" if "BTCUSDT" in miss_mark else "90000.5",
                },
                {
                    "symbol": "ETHUSDT",
                    "usdtVolume": "50000000",
                    "markPrice": "" if "ETHUSDT" in miss_mark else "3200.25",
                },
                {
                    "symbol": "ILLIQUSDT",
                    "usdtVolume": "500000",  # abaixo de US$ 1M -> excluído
                    "markPrice": "1.2",
                },
                {
                    "symbol": "BTCUSD",
                    "usdtVolume": "90000000",
                    "markPrice": "90000.0",
                },
            ]
            return {"code": "00000", "msg": "ok", "data": rows}
        if url.endswith("history-fund-rate"):
            sym = str(params["symbol"])
            if sym == "ETHUSDT":
                return {"code": "00000", "msg": "ok", "data": []}
            data = [
                {"symbol": sym, "fundingTime": str(FUND_TS_1), "fundingRate": "0.000125"},
            ]
            if include_future_funding:
                data.append(
                    {"symbol": sym, "fundingTime": str(FUND_TS_FUTURE), "fundingRate": "0.0099"}
                )
            return {"code": "00000", "msg": "ok", "data": data}
        if url.endswith("open-interest"):
            sym = str(params["symbol"])
            if sym in miss_oi:
                return {"code": "00000", "msg": "ok", "data": {"ts": str(oi_ts_ms)}}
            qty = "1234.5" if sym == "BTCUSDT" else "9876.0"
            return {
                "code": "00000",
                "msg": "ok",
                "data": {
                    "openInterestList": [{"symbol": sym, "size": qty}],
                    "ts": str(oi_ts_ms),
                },
            }
        raise AssertionError(f"Unexpected URL: {url}")

    return _fake


def test_collector_filters_universe_zero_imputation_and_sha256(tmp_path: Path) -> None:
    assert LIVE_TRADING_ENABLED is False
    data_dir = tmp_path / "bitget_funding_oi"
    client = BitgetPublicClient(
        http_get=_make_fake_http(missing_mark_for={"ETHUSDT"}, missing_oi_for={"ETHUSDT"}),
        sleep_fn=lambda _s: None,
        request_interval_seconds=0.0,
    )
    cfg = CollectorSettings(
        data_dir=data_dir,
        min_volume_24h_usdt=1_000_000.0,
        request_interval_seconds=0.0,
    )
    status = collect_bitget_funding_oi_snapshot(settings=cfg, client=client, now_utc_ms=NOW_1_MS)
    assert status["live_trading_enabled"] is False
    assert status["data_source"] == "bitget_real"
    assert status["state_branch"] == DEFAULT_STATE_BRANCH == "data-state/bitget-funding-oi"
    assert status["universe_funnel"] == {
        "active_usdt_perpetuals": 3,  # BTCUSDT, ETHUSDT, ILLIQUSDT
        "missing_ticker_volume": 0,
        "eligible_vol_ge_threshold": 2,  # BTCUSDT, ETHUSDT
    }
    # BTCUSDT fechou funding (ignora evento futuro); ETHUSDT sem funding/OI -> zero imputação
    assert status["funding_new_rows"] == 1
    assert status["funding_total_rows"] == 1
    assert status["missing_funding_count"] == 1
    assert status["oi_new_rows"] == 1
    assert status["oi_total_rows"] == 1
    assert status["missing_oi_count"] == 1
    assert status["cycles_completed"] == 1
    assert verify_collector_manifest(data_dir) is True

    f_rows = list(csv.DictReader((data_dir / "funding" / "2026-12.csv").open(encoding="utf-8")))
    assert len(f_rows) == 1
    assert f_rows[0]["symbol"] == "BTCUSDT"
    assert f_rows[0]["metric_ts_utc"] == "2026-12-31T08:00:00Z"
    assert f_rows[0]["funding_rate"] == "0.000125"
    assert f_rows[0]["mark_price"] == "90000.5"

    oi_rows = list(
        csv.DictReader((data_dir / "open_interest" / "2026-12.csv").open(encoding="utf-8"))
    )
    assert len(oi_rows) == 1
    assert oi_rows[0]["open_interest_qty"] == "1234.5"
    assert float(oi_rows[0]["open_interest_usdt"]) == pytest.approx(1234.5 * 90000.5, abs=0.02)


def test_collector_deduplicates_incrementally_and_preserves_missing_fields(tmp_path: Path) -> None:
    data_dir = tmp_path / "bitget_funding_oi"
    cfg = CollectorSettings(data_dir=data_dir, request_interval_seconds=0.0)

    c1 = BitgetPublicClient(
        http_get=_make_fake_http(oi_ts_ms=NOW_1_MS, missing_mark_for={"BTCUSDT"}),
        sleep_fn=lambda _s: None,
        request_interval_seconds=0.0,
    )
    s1 = collect_bitget_funding_oi_snapshot(settings=cfg, client=c1, now_utc_ms=NOW_1_MS)
    assert s1["funding_new_rows"] == 1
    assert s1["oi_new_rows"] == 2

    # Sem mark_price em BTCUSDT: open_interest_usdt e mark_price devem ficar vazios (zero imputação)
    oi_rows = list(
        csv.DictReader((data_dir / "open_interest" / "2026-12.csv").open(encoding="utf-8"))
    )
    btc_oi = next(r for r in oi_rows if r["symbol"] == "BTCUSDT")
    assert btc_oi["mark_price"] == ""
    assert btc_oi["open_interest_usdt"] == ""

    # Mesmo timestamp -> deduplicação evita duplicar linhas; novo ts de OI adiciona apenas OI
    c2 = BitgetPublicClient(
        http_get=_make_fake_http(oi_ts_ms=NOW_2_MS, include_future_funding=False),
        sleep_fn=lambda _s: None,
        request_interval_seconds=0.0,
    )
    s2 = collect_bitget_funding_oi_snapshot(settings=cfg, client=c2, now_utc_ms=NOW_2_MS)
    assert s2["funding_new_rows"] == 0
    assert s2["funding_total_rows"] == 1
    assert s2["oi_new_rows"] == 2
    assert s2["oi_total_rows"] == 4
    assert s2["cycles_completed"] == 2
    assert verify_collector_manifest(data_dir) is True

    # Corromper arquivo CSV deve invalidar verificação SHA-256
    f_path = data_dir / "funding" / "2026-12.csv"
    f_path.write_text(f_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert verify_collector_manifest(data_dir) is False


def test_collector_workflow_cron_does_not_collide_with_scanners() -> None:
    wf_path = Path(".github/workflows/collect_bitget_funding_oi.yml")
    txt = wf_path.read_text(encoding="utf-8")
    assert 'cron: "47 */4 * * *"' in txt
    assert "data-state/bitget-funding-oi" in txt
    assert "paper-state/" not in txt
    assert "scripts/run_funding_oi_collector.py" in txt

    existing_mins: set[str] = set()
    for p in Path(".github/workflows").glob("paper_*.yml"):
        for line in p.read_text(encoding="utf-8").splitlines():
            if "cron:" in line:
                expr = line.split('"')[1]
                existing_mins.update(expr.split()[0].split(","))
    assert "47" not in existing_mins
