"""Testes unitários offline do Lote Empírico 24 (Funding Rate & OI)."""

from __future__ import annotations

import io
import json
import math
import zipfile
from pathlib import Path

from bitget_lab.data import DataQualityReport
from bitget_lab.engine import EntrySignal, FundingEvent, OHLCVBar
from bitget_lab.research.batch13_bidirectional import BATCH13_WINDOWS
from bitget_lab.research.batch24_funding_oi import (
    BINANCE_SYMBOL_CANDIDATES,
    EIGHT_HOURS_MS,
    OpenInterestPoint,
    RawHttpResponse,
    _parse_binance_funding_csv_bytes,
    _parse_binance_metrics_csv_bytes,
    align_causal_funding_for_bar_close,
    collect_batch24_shard,
    compute_causal_oi_delta_24h,
    filter_signals_by_funding_or_oi,
    generate_funding_contrarian_signals,
    resolve_binance_symbol_map,
    run_batch24_offline_backtest,
)
from bitget_lab.risk import ContractSpec


def _make_bars(
    start_ms: int, step_ms: int, count: int, base: float = 100.0
) -> tuple[OHLCVBar, ...]:
    out: list[OHLCVBar] = []
    px = base
    for i in range(count):
        ts = start_ms + i * step_ms
        drift = 0.002 * math.sin(i / 6.0) - 0.0002
        o = max(1.0, px)
        c = max(1.0, o * (1.0 + drift))
        hi = max(o, c) * 1.006
        lo = min(o, c) * 0.994
        out.append(
            OHLCVBar(
                timestamp_ms=ts,
                close_timestamp_ms=ts + step_ms,
                open=round(o, 4),
                high=round(hi, 4),
                low=round(lo, 4),
                close=round(c, 4),
                volume=1000.0,
                mark_open=round(o, 4),
                mark_high=round(hi, 4),
                mark_low=round(lo, 4),
                mark_close=round(c, 4),
            )
        )
        px = c
    return tuple(out)


def _zip_csv(filename: str, csv_text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(filename, csv_text)
    return buf.getvalue()


def test_causal_funding_and_oi_alignment_no_lookahead() -> None:
    t0 = 1_751_328_000_000  # 2025-07-01T00:00:00Z
    f_events = [
        FundingEvent(timestamp_ms=t0, rate=0.0002),
        FundingEvent(timestamp_ms=t0 + EIGHT_HOURS_MS, rate=0.0008),  # futuro!
    ]
    f_ts = [e.timestamp_ms for e in f_events]

    # Barra fecha ANTES do segundo evento: nunca pode enxergar 0.0008
    ev_early = align_causal_funding_for_bar_close(f_events, f_ts, t0 + EIGHT_HOURS_MS - 1)
    assert ev_early is not None and ev_early.rate == 0.0002

    # Truncar o futuro não altera o passado
    ev_trunc = align_causal_funding_for_bar_close(f_events[:1], f_ts[:1], t0 + EIGHT_HOURS_MS - 1)
    assert ev_trunc == ev_early

    # Sem evento passado ou muito antigo -> None (NO_DATA, zero imputação)
    assert align_causal_funding_for_bar_close(f_events, f_ts, t0 - 1) is None
    assert align_causal_funding_for_bar_close(f_events, f_ts, t0 + 48 * 3_600_000) is None

    # OI delta 24h estritamente causal
    oi_pts = [
        OpenInterestPoint(timestamp_ms=t0, open_interest=100.0, open_interest_value_usdt=1000.0),
        OpenInterestPoint(
            timestamp_ms=t0 + 24 * 3_600_000, open_interest=120.0, open_interest_value_usdt=1200.0
        ),
        OpenInterestPoint(
            timestamp_ms=t0 + 25 * 3_600_000, open_interest=50.0, open_interest_value_usdt=500.0
        ),
    ]
    o_ts = [p.timestamp_ms for p in oi_pts]
    d_full = compute_causal_oi_delta_24h(oi_pts, o_ts, t0 + 24 * 3_600_000)
    d_trunc = compute_causal_oi_delta_24h(oi_pts[:2], o_ts[:2], t0 + 24 * 3_600_000)
    assert d_full is not None and abs(d_full - 0.20) < 1e-9
    assert d_trunc == d_full
    # Sem ponto de 24h atrás -> None (NO_DATA)
    assert compute_causal_oi_delta_24h(oi_pts, o_ts, t0 + 12 * 3_600_000) is None


def test_filter_no_data_tracking_and_blocking() -> None:
    t0 = 1_751_328_000_000
    bars = _make_bars(t0, 4 * 3_600_000, 10)
    sigs = [
        EntrySignal(strategy_id="C05", signal_bar_index=0, side="LONG"),  # NO_DATA before t0+8h
        EntrySignal(strategy_id="C05", signal_bar_index=2, side="LONG"),  # sees +0.0004 -> blocked
        EntrySignal(strategy_id="C05", signal_bar_index=2, side="SHORT"),  # sees +0.0004 -> passed
    ]
    f_events = [FundingEvent(timestamp_ms=t0 + 8 * 3_600_000, rate=0.0004)]
    out, stats = filter_signals_by_funding_or_oi(
        entries=sigs,
        bars=bars,
        filter_id="FUNDING_ANTI_CROWD_FIXED",
        funding_events=f_events,
    )
    assert stats == {"total": 3, "passed": 2, "blocked": 1, "no_data": 1}
    assert len(out) == 2

    # OI expanding vs contracting
    oi_pts = [
        OpenInterestPoint(timestamp_ms=bars[0].close_timestamp_ms, open_interest=100.0),
        OpenInterestPoint(timestamp_ms=bars[6].close_timestamp_ms, open_interest=80.0),
    ]
    out_oi, st_oi = filter_signals_by_funding_or_oi(
        entries=[
            EntrySignal(strategy_id="C05", signal_bar_index=1, side="LONG"),  # NO_DATA
            EntrySignal(strategy_id="C05", signal_bar_index=6, side="LONG"),  # -20% -> blocked
        ],
        bars=bars,
        filter_id="OI_FILTER_EXPAND_24H",
        oi_points=oi_pts,
    )
    assert st_oi == {"total": 2, "passed": 1, "blocked": 1, "no_data": 1}
    assert len(out_oi) == 1


def test_binance_symbol_mapping_and_csv_parsers() -> None:
    assert "1000PEPEUSDT" in BINANCE_SYMBOL_CANDIDATES["PEPEUSDT"]

    def fake_get(url: str, timeout: float) -> RawHttpResponse:
        assert "exchangeInfo" in url
        payload = {
            "symbols": [
                {"symbol": "BTCUSDT", "contractType": "PERPETUAL"},
                {"symbol": "1000PEPEUSDT", "contractType": "PERPETUAL"},
            ]
        }
        return RawHttpResponse(200, json.dumps(payload).encode("utf-8"))

    mapping, ok = resolve_binance_symbol_map(["BTCUSDT", "PEPEUSDT", "FAKEUSDT"], raw_get=fake_get)
    assert ok is True
    assert mapping["BTCUSDT"] == ("BTCUSDT", "exact_match")
    assert mapping["PEPEUSDT"][0] == "1000PEPEUSDT"
    assert mapping["FAKEUSDT"][0] is None

    f_zip = _zip_csv(
        "BTCUSDT-fundingRate-2025-07.csv",
        "calc_time,funding_interval_hours,last_funding_rate\n"
        "1751328000000,8,0.00015\n"
        "1751356800000,8,-0.00060\n",
    )
    fevs = _parse_binance_funding_csv_bytes(f_zip)
    assert len(fevs) == 2 and fevs[1].rate == -0.0006

    m_zip = _zip_csv(
        "BTCUSDT-metrics-2025-07-01.csv",
        "create_time,symbol,sum_open_interest,sum_open_interest_value\n"
        "2025-07-01 00:05:00,BTCUSDT,100.0,1000000.0\n"
        "2025-07-01 00:55:00,BTCUSDT,105.0,1050000.0\n",
    )
    opts = _parse_binance_metrics_csv_bytes(m_zip)
    assert len(opts) == 1 and opts[0].open_interest_value_usdt == 1050000.0


def test_contrarian_signal_dedup_and_end_to_end_separation(tmp_path: Path) -> None:
    t0 = 1_751_328_000_000
    bars = _make_bars(t0, 4 * 3_600_000, 12)
    f_events = [
        FundingEvent(timestamp_ms=t0 + 8 * 3_600_000, rate=-0.0008),  # LONG once
        FundingEvent(timestamp_ms=t0 + 16 * 3_600_000, rate=0.0009),  # SHORT once
    ]
    csigs = generate_funding_contrarian_signals(bars=bars, funding_events=f_events)
    assert [s.side for s in csigs] == ["LONG", "SHORT"]

    # End-to-end shard + offline backtest separating bitget_real vs binance_proxy
    class _FakeBitget:
        product_type = "USDT-FUTURES"

        def fetch_contracts(self, *, use_cache: bool = True) -> tuple[ContractSpec, ...]:
            return (
                ContractSpec(
                    symbol="BTCUSDT",
                    tick_size=0.1,
                    lot_size=0.001,
                    min_qty=0.001,
                    min_notional_usdt=5.0,
                    max_leverage=20.0,
                    maker_fee_rate=0.0002,
                    taker_fee_rate=0.0006,
                ),
            )

        def fetch_candles(
            self,
            *,
            symbol: str,
            timeframe: str,
            start_ms: int,
            end_ms: int,
            is_mark_price: bool = False,
            use_cache: bool = True,
        ) -> tuple[tuple[OHLCVBar, ...], DataQualityReport]:
            step = 3_600_000 if timeframe == "1H" else 14_400_000
            cnt = max(220, (end_ms - start_ms) // step)
            bars_out = _make_bars(start_ms, step, cnt, base=100.0)
            dq = DataQualityReport(
                symbol=symbol,
                timeframe=timeframe,
                raw_count=len(bars_out),
                valid_count=len(bars_out),
                duplicate_count=0,
                invalid_ohlc_count=0,
                zero_volume_count=0,
                gaps=(),
                missing_bars_total=0,
                first_timestamp_ms=bars_out[0].timestamp_ms,
                last_timestamp_ms=bars_out[-1].timestamp_ms,
            )
            return bars_out, dq

        def fetch_funding_history(
            self, *, symbol: str, start_ms: int, end_ms: int, use_cache: bool = True
        ) -> tuple[FundingEvent, ...]:
            # Simula retenção parcial da Bitget (último evento)
            return (FundingEvent(timestamp_ms=end_ms - EIGHT_HOURS_MS, rate=0.0001),)

        def _get_with_retry(self, endpoint: str, params: dict[str, str]) -> dict[str, object]:
            return {"ts": str(BATCH13_WINDOWS[0].end_ms), "openInterestList": [{"size": "50000"}]}

    def _fake_binance_get(url: str, timeout: float) -> RawHttpResponse:
        if "exchangeInfo" in url:
            return RawHttpResponse(451, b"geo blocked")
        if "fundingRate" in url:
            return RawHttpResponse(
                200,
                _zip_csv(
                    "BTCUSDT-fundingRate.csv",
                    "calc_time,last_funding_rate\n"
                    f"{BATCH13_WINDOWS[0].start_ms + EIGHT_HOURS_MS},0.0006\n",
                ),
            )
        return RawHttpResponse(404, b"")

    from bitget_lab.data import MarketDataCache

    cache_dir = tmp_path / "cache"
    cache = MarketDataCache(cache_dir)
    fb = _FakeBitget()
    cache.save_contracts(contracts=fb.fetch_contracts())
    for win in BATCH13_WINDOWS:
        for tf, is_m in (("1H", False), ("1H", True), ("4H", False)):
            s_ms = win.start_ms - (45 * 24 * 3_600_000 if tf == "4H" else 0)
            b_data, _ = fb.fetch_candles(
                symbol="BTCUSDT", timeframe=tf, start_ms=s_ms, end_ms=win.end_ms, is_mark_price=is_m
            )
            cache.save_candles(
                symbol="BTCUSDT",
                timeframe=tf,
                kind="mark" if is_m else "market",
                start_ms=s_ms,
                end_ms=win.end_ms,
                bars=b_data,
            )

    sh = collect_batch24_shard(
        shard_index=0,
        num_shards=1,
        cache_dir=cache_dir,
        symbols=("BTCUSDT",),
        collect_candles=False,
        fetch_binance_proxy=True,
        fetch_vision_oi_metrics=False,
        bitget_client=fb,  # type: ignore[arg-type]
        raw_get=_fake_binance_get,
    )
    assert sh["binance_fapi_reachable"] is False  # HTTP 451 fallback acionado

    manifest = run_batch24_offline_backtest(
        cache_dir=cache_dir,
        output_dir=tmp_path / "out",
        num_shards=1,
        symbols=("BTCUSDT",),
    )
    assert manifest["live_trading_enabled"] is False
    assert (tmp_path / "out" / "availability_funding_oi.csv").exists()
    assert (tmp_path / "out" / "DELTA_VS_BASELINE.md").exists()
    avail_text = (tmp_path / "out" / "availability_funding_oi.csv").read_text(encoding="utf-8")
    assert "bitget_real" in avail_text and "binance_proxy" in avail_text
