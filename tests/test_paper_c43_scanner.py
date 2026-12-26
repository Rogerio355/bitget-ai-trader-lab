"""Testes offline para o scanner multi-ativo C43_SHORT_2R | 2H em paper trading somente leitura."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bitget_lab.data import DataQualityReport
from bitget_lab.engine import FundingEvent, OHLCVBar
from bitget_lab.paper.c43_scanner import (
    FOUR_HOURS_MS,
    ONE_HOUR_MS,
    TWO_HOURS_MS,
    PaperC43ScannerSettings,
    build_paper_observation_profiles,
    load_or_init_scanner_state,
    run_paper_c43_scanner_cycle,
)
from bitget_lab.research.batch4_universe_probe import CONTRACTS_ENDPOINT, TICKERS_ENDPOINT


def _make_bearish_1h_series_with_c43_at_end(
    *,
    end_close_ms: int,
    hours: int,
    base_price: float,
    vol_per_hour: float,
    include_forming_bar: bool = False,
) -> tuple[OHLCVBar, ...]:
    """Cria série 1H em tendência de baixa cujo último par 2H forma Shooting Star/C43 baixista."""
    start_ms = end_close_ms - hours * ONE_HOUR_MS
    bars: list[OHLCVBar] = []
    px = base_price
    for i in range(hours):
        ts = start_ms + i * ONE_HOUR_MS
        # Últimas 2 horas formam candle 2H com pavio superior longo (padrão C43 baixista)
        if i == hours - 2:
            o = px
            h = px * 1.045
            lo = px * 0.996
            c = px * 0.998
        elif i == hours - 1:
            o = bars[-1].close
            h = o * 1.002
            lo = o * 0.993
            c = o * 0.995
        else:
            o = px
            c = max(0.5, px * 0.9985)
            h = max(o, c) * 1.003
            lo = min(o, c) * 0.997
        bars.append(
            OHLCVBar(
                timestamp_ms=ts,
                close_timestamp_ms=ts + ONE_HOUR_MS,
                open=round(o, 4),
                high=round(h, 4),
                low=round(lo, 4),
                close=round(c, 4),
                volume=vol_per_hour,
            )
        )
        px = c

    if include_forming_bar:
        ts = end_close_ms
        bars.append(
            OHLCVBar(
                timestamp_ms=ts,
                close_timestamp_ms=ts + ONE_HOUR_MS,
                open=px,
                high=px * 1.1,
                low=px * 0.9,
                close=px,
                volume=vol_per_hour,
            )
        )
    return tuple(bars)


def _make_bearish_4h_series(
    *, end_close_ms: int, count: int, start_price: float
) -> tuple[OHLCVBar, ...]:
    """Cria série 4H em queda constante (fechamento sempre abaixo da EMA200 4H)."""
    start_ms = end_close_ms - count * FOUR_HOURS_MS
    bars: list[OHLCVBar] = []
    px = start_price
    for i in range(count):
        ts = start_ms + i * FOUR_HOURS_MS
        o = px
        c = max(0.5, px * 0.996)
        bars.append(
            OHLCVBar(
                timestamp_ms=ts,
                close_timestamp_ms=ts + FOUR_HOURS_MS,
                open=round(o, 4),
                high=round(o * 1.002, 4),
                low=round(c * 0.998, 4),
                close=round(c, 4),
                volume=5000.0,
            )
        )
        px = c
    return tuple(bars)


class _FakePaperClient:
    product_type = "USDT-FUTURES"

    def __init__(self, *, cycle_close_ms: int, trigger_tp_next: bool = False) -> None:
        self.cycle_close_ms = cycle_close_ms
        self.trigger_tp_next = trigger_tp_next

    def _get_with_retry(self, endpoint: str, params: dict[str, str]) -> list[dict[str, str]]:
        if endpoint == CONTRACTS_ENDPOINT:
            return [
                # 3 altcoins elegíveis + 1 stablecoin (deve ser excluída) + 1 ilíquida (excluída)
                {
                    "symbol": "ALPHUSDT",
                    "baseCoin": "ALPH",
                    "symbolStatus": "normal",
                    "symbolType": "perpetual",
                    "minTradeNum": "0.1",
                    "minTradeUSDT": "1.0",
                    "pricePlace": "4",
                    "priceEndStep": "1",
                    "sizeMultiplier": "0.1",
                    "maxLever": "20",
                    "makerFeeRate": "0.0002",
                    "takerFeeRate": "0.0006",
                },
                {
                    "symbol": "BETAUSDT",
                    "baseCoin": "BETA",
                    "symbolStatus": "normal",
                    "symbolType": "perpetual",
                    "minTradeNum": "0.1",
                    "minTradeUSDT": "1.0",
                    "pricePlace": "4",
                    "priceEndStep": "1",
                    "sizeMultiplier": "0.1",
                    "maxLever": "20",
                    "makerFeeRate": "0.0002",
                    "takerFeeRate": "0.0006",
                },
                {
                    "symbol": "GAMMAUSDT",
                    "baseCoin": "GAMMA",
                    "symbolStatus": "normal",
                    "symbolType": "perpetual",
                    "minTradeNum": "0.1",
                    "minTradeUSDT": "1.0",
                    "pricePlace": "4",
                    "priceEndStep": "1",
                    "sizeMultiplier": "0.1",
                    "maxLever": "20",
                    "makerFeeRate": "0.0002",
                    "takerFeeRate": "0.0006",
                },
                {
                    "symbol": "USDCUSDT",
                    "baseCoin": "USDC",
                    "symbolStatus": "normal",
                    "symbolType": "perpetual",
                    "minTradeNum": "1",
                    "minTradeUSDT": "1.0",
                    "pricePlace": "4",
                    "priceEndStep": "1",
                    "sizeMultiplier": "1",
                    "maxLever": "20",
                },
                {
                    "symbol": "DEADUSDT",
                    "baseCoin": "DEAD",
                    "symbolStatus": "normal",
                    "symbolType": "perpetual",
                    "minTradeNum": "1",
                    "minTradeUSDT": "1.0",
                    "pricePlace": "4",
                    "priceEndStep": "1",
                    "sizeMultiplier": "1",
                    "maxLever": "20",
                },
            ]
        if endpoint == TICKERS_ENDPOINT:
            return [
                {
                    "symbol": "ALPHUSDT",
                    "usdtVolume": "2000000",
                    "lastPr": "10.0",
                    "markPrice": "10.0",
                },
                {
                    "symbol": "BETAUSDT",
                    "usdtVolume": "50000000",
                    "lastPr": "10.0",
                    "markPrice": "10.0",
                },
                {
                    "symbol": "GAMMAUSDT",
                    "usdtVolume": "15000000",
                    "lastPr": "10.0",
                    "markPrice": "10.0",
                },
                {
                    "symbol": "USDCUSDT",
                    "usdtVolume": "90000000",
                    "lastPr": "1.0",
                    "markPrice": "1.0",
                },
                {"symbol": "DEADUSDT", "usdtVolume": "10000", "lastPr": "1.0", "markPrice": "1.0"},
            ]
        return []

    def fetch_candles(
        self,
        *,
        symbol: str,
        timeframe: str,
        start_ms: int,
        end_ms: int,
        is_mark_price: bool = False,
        use_cache: bool = False,
    ) -> tuple[tuple[OHLCVBar, ...], DataQualityReport]:
        vol_map = {"ALPHUSDT": 100.0, "BETAUSDT": 9000.0, "GAMMAUSDT": 3000.0}
        if timeframe == "1H":
            bars = _make_bearish_1h_series_with_c43_at_end(
                end_close_ms=self.cycle_close_ms,
                hours=96,
                base_price=20.0,
                vol_per_hour=vol_map.get(symbol, 100.0),
                include_forming_bar=True,
            )
            if self.trigger_tp_next:
                # Simula queda forte no último candle fechado atingindo TP
                last = bars[-2]
                bars = bars[:-2] + (
                    OHLCVBar(
                        timestamp_ms=last.timestamp_ms,
                        close_timestamp_ms=last.close_timestamp_ms,
                        open=last.open,
                        high=last.open * 1.001,
                        low=last.open * 0.50,
                        close=last.open * 0.55,
                        volume=last.volume,
                    ),
                    bars[-1],
                )
        else:
            bars = _make_bearish_4h_series(
                end_close_ms=self.cycle_close_ms, count=260, start_price=80.0
            )
        dq = DataQualityReport(
            symbol=symbol,
            timeframe=timeframe,
            raw_count=len(bars),
            valid_count=len(bars),
            duplicate_count=0,
            invalid_ohlc_count=0,
            zero_volume_count=0,
            gaps=(),
            missing_bars_total=0,
            first_timestamp_ms=bars[0].timestamp_ms,
            last_timestamp_ms=bars[-1].timestamp_ms,
        )
        return bars, dq

    def fetch_funding_history(
        self,
        *,
        symbol: str,
        start_ms: int,
        end_ms: int,
        use_cache: bool = False,
    ) -> tuple[FundingEvent, ...]:
        return (FundingEvent(timestamp_ms=self.cycle_close_ms, rate=0.0002),)


def test_paper_c43_scanner_lifecycle_sha256_and_idempotency(tmp_path: Path) -> None:
    cycle1_close_ms = 1_766_707_200_000  # Timestamp exato múltiplo de 2H UTC
    settings = PaperC43ScannerSettings(
        state_dir=tmp_path / "state",
        reports_dir=tmp_path / "reports",
        request_interval_seconds=0.0,
    )

    # Ciclo 1: descobre universo (3 elegíveis), descarta barras em formação e salva SHA-256
    c1 = _FakePaperClient(cycle_close_ms=cycle1_close_ms)
    st1 = run_paper_c43_scanner_cycle(
        settings=settings,
        now_utc_ms=cycle1_close_ms + 300_000,  # 5 min após fechamento 2H
        client=c1,  # type: ignore[arg-type]
    )
    assert st1["live_trading_enabled"] is False
    assert st1["universe_funnel"]["eligible_dynamic_universe"] == 3
    assert st1["forming_bars_discarded"] > 0
    assert st1["cycles_completed"] == 1
    assert (tmp_path / "state" / "scanner_state.json").exists()
    assert (tmp_path / "state" / "scanner_state.sha256").exists()
    assert (tmp_path / "reports" / "DASHBOARD.md").exists()
    assert (tmp_path / "reports" / "latest_status.json").exists()

    # Verifica os 3 perfis de observação (50_5x, 20_5x, 50_5x_1pct)
    profiles = build_paper_observation_profiles()
    assert [p.id for p in profiles] == [
        "reference_50_5x",
        "reference_20_5x",
        "reference_50_5x_1pct",
    ]
    assert profiles[2].max_risk_per_trade_pct == 1.0

    # Idempotência: re-rodar no mesmo candle 2H fechado não duplica ciclo nem posições
    st1_dup = run_paper_c43_scanner_cycle(
        settings=settings,
        now_utc_ms=cycle1_close_ms + 600_000,
        client=c1,  # type: ignore[arg-type]
    )
    assert st1_dup["already_processed_bar"] is True
    assert st1_dup["cycles_completed"] == 1

    # Ciclo 2 (2 horas depois): aplica funding real e fecha posições no TP se abertas
    cycle2_close_ms = cycle1_close_ms + TWO_HOURS_MS
    c2 = _FakePaperClient(cycle_close_ms=cycle2_close_ms, trigger_tp_next=True)
    st2 = run_paper_c43_scanner_cycle(
        settings=settings,
        now_utc_ms=cycle2_close_ms + 300_000,
        client=c2,  # type: ignore[arg-type]
    )
    assert st2["already_processed_bar"] is False
    assert st2["cycles_completed"] == 2

    # Integridade SHA-256: alterar o JSON manualmente deve disparar ValueError
    state_file = tmp_path / "state" / "scanner_state.json"
    tampered = json.loads(state_file.read_text(encoding="utf-8"))
    tampered["cycles_completed"] = 999
    state_file.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        load_or_init_scanner_state(tmp_path / "state", profiles)
