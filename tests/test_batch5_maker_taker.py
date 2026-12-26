"""Testes offline do Lote Empírico 5 (maker vs taker, carteira 24h e holdout selado)."""

from __future__ import annotations

import math
from pathlib import Path

from bitget_lab.data import DataQualityReport
from bitget_lab.engine import OHLCVBar
from bitget_lab.research.batch5_maker_taker import (
    BATCH5_FIXED_ARMS,
    Batch5Settings,
    run_batch5_aggregate_and_portfolio,
    run_batch5_shard,
)
from bitget_lab.risk import ContractSpec


def _make_synthetic_bars(
    *, start_ms: int, step_ms: int, count: int, base: float, vol_mult: float
) -> tuple[OHLCVBar, ...]:
    bars: list[OHLCVBar] = []
    px = base
    for i in range(count):
        ts = start_ms + i * step_ms
        drift = -0.0010 if (i % 90) < 55 else 0.0014
        wave = 0.010 * math.sin(i / 3.0)
        o = max(0.2, px)
        c = max(0.2, o * (1.0 + drift + wave))
        hi = max(o, c) * 1.006
        lo = min(o, c) * 0.994
        bars.append(
            OHLCVBar(
                timestamp_ms=ts,
                close_timestamp_ms=ts + step_ms,
                open=round(o, 4),
                high=round(hi, 4),
                low=round(lo, 4),
                close=round(c, 4),
                volume=500.0 * vol_mult,
                mark_open=round(o, 4),
                mark_high=round(hi, 4),
                mark_low=round(lo, 4),
                mark_close=round(c, 4),
            )
        )
        px = c
    return tuple(bars)


class _FakeBatch5Client:
    def __init__(self, symbols: tuple[str, ...]) -> None:
        self.symbols = symbols

    def fetch_contracts(self, *, use_cache: bool = True) -> tuple[ContractSpec, ...]:
        return tuple(
            ContractSpec(
                symbol=s,
                tick_size=0.001,
                lot_size=0.1,
                min_qty=0.1,
                min_notional_usdt=1.0,
                max_leverage=20.0,
                maker_fee_rate=0.0002,
                taker_fee_rate=0.0006,
            )
            for s in self.symbols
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
        step_map = {"5m": 300_000, "15m": 900_000, "30m": 1_800_000, "4H": 14_400_000}
        step_ms = step_map[timeframe]
        count = max(30, (end_ms - start_ms) // step_ms)
        idx = self.symbols.index(symbol)
        bars = _make_synthetic_bars(
            start_ms=start_ms,
            step_ms=step_ms,
            count=count,
            base=10.0 + idx * 5.0,
            vol_mult=1.0 + idx * 3.0,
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


def test_batch5_maker_vs_taker_shards_and_monotonic_fee_savings(tmp_path: Path) -> None:
    symbols = ("AAAUSDT", "BBBUSDT")
    start_ms = 1_782_345_600_000  # 2026-06-25T00:00:00Z
    end_ms = start_ms + 300 * 1_800_000  # 300 barras de 30m (~6.25 dias sintéticos)
    settings = Batch5Settings(
        start_ms=start_ms,
        end_ms=end_ms,
        symbols=symbols,
        timeframes=("15m", "30m"),
        output_dir=tmp_path / "out",
        cache_dir=tmp_path / "cache",
        request_interval_seconds=0.0,
        macro_warmup_days=5,
    )
    fake = _FakeBatch5Client(symbols)
    arms = BATCH5_FIXED_ARMS[:2]  # C34_LONG_2R e C24_LONG_2R

    for s_idx in range(2):
        acc = run_batch5_shard(
            shard_index=s_idx,
            num_shards=2,
            settings=settings,
            arms=arms,
            client=fake,  # type: ignore[arg-type]
        )
        assert acc["planned"] == 12  # 1 moeda × 2 TFs × 2 braços × 3 modos
        assert acc["executed"] == 12
        assert acc["failed"] == 0

    out = run_batch5_aggregate_and_portfolio(
        num_shards=2,
        settings=settings,
        arms=arms,
        client=fake,  # type: ignore[arg-type]
    )
    manifest = out["manifest"]
    assert manifest["live_trading_enabled"] is False
    assert manifest["holdout_final_unlocked"] is False
    assert manifest["accounting_ok"] is True
    assert manifest["accounting_totals"]["planned"] == 24
    assert manifest["accounting_totals"]["executed"] == 24

    # Verifica monotonicidade maker_maker >= maker_taker >= taker_taker nos mesmos sinais
    for d in out["delta_rows"]:
        assert d["delta_mt_vs_tt_ret_pct"] >= 0.0
        assert d["delta_mm_vs_tt_ret_pct"] >= d["delta_mt_vs_tt_ret_pct"]

    # Verifica carteira multi-ativo com 2 perfis × 3 modos × 2 TFs × 2 braços = 24 linhas
    assert len(out["portfolio_rows"]) == 24
    assert all(r["tie_breaker"] == "volume_24h" for r in out["portfolio_rows"])
