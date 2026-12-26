"""Testes offline para fechamento do Lote 4 (desempate causal, Etapa A e holdout uso único)."""

from __future__ import annotations

import csv
import math
from pathlib import Path

from bitget_lab.catalog import load_lab_config
from bitget_lab.data import DataQualityReport
from bitget_lab.engine import FundingEvent, OHLCVBar
from bitget_lab.research.batch4_market_wide import (
    BATCH4_FIXED_STRATEGIES,
    simulate_multi_asset_portfolio,
)
from bitget_lab.research.batch4_validation_holdout import (
    Batch4ValHoldoutSettings,
    collect_batch4_validation_shard,
    run_batch4_validation_and_holdout,
)
from bitget_lab.risk import ContractSpec


def _make_bars(
    *,
    start_ms: int,
    step_ms: int,
    count: int,
    base: float,
    vol_mult: float = 1.0,
    amp_mult: float = 1.0,
) -> tuple[OHLCVBar, ...]:
    out: list[OHLCVBar] = []
    price = base
    for i in range(count):
        ts = start_ms + i * step_ms
        # Série com ciclos mistos para disparar C43 e C34 sob EMA200 4H
        drift = -0.0012 if (i % 180) < 110 else 0.0018
        wave = 0.012 * amp_mult * math.sin(i / 4.0)
        o = max(0.2, price)
        c = max(0.2, o * (1.0 + drift + wave))
        hi = max(o, c) * (1.0 + 0.008 * amp_mult)
        lo = min(o, c) * (1.0 - 0.008 * amp_mult)
        out.append(
            OHLCVBar(
                timestamp_ms=ts,
                close_timestamp_ms=ts + step_ms,
                open=round(o, 4),
                high=round(hi, 4),
                low=round(lo, 4),
                close=round(c, 4),
                volume=1000.0 * vol_mult,
                mark_high=round(hi, 4),
                mark_low=round(lo, 4),
                mark_close=round(c, 4),
            )
        )
        price = c
    return tuple(out)


class _FakeValClient:
    def __init__(self, symbols: list[str], start_ms: int, end_ms: int) -> None:
        self.symbols = symbols
        self.start_ms = start_ms
        self.end_ms = end_ms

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
        step_ms = 3_600_000 if timeframe == "1H" else 14_400_000
        count = max(1, (end_ms - start_ms) // step_ms)
        idx = self.symbols.index(symbol)
        bars = _make_bars(
            start_ms=start_ms,
            step_ms=step_ms,
            count=count,
            base=10.0 + idx * 3.0,
            vol_mult=1.0 + idx * 5.0,
            amp_mult=1.0 + idx * 0.4,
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
        use_cache: bool = True,
    ) -> tuple[FundingEvent, ...]:
        step = 8 * 3_600_000
        evs: list[FundingEvent] = []
        ts = ((start_ms + step - 1) // step) * step
        while ts < end_ms:
            evs.append(FundingEvent(timestamp_ms=ts, rate=0.0001))
            ts += step
        return tuple(evs)


def test_batch4_validation_holdout_and_causal_tie_breakers(tmp_path: Path) -> None:
    symbols = ["AAAUSDT", "BBBUSDT", "CCCUSDT"]
    uni_csv = tmp_path / "eligible.csv"
    with uni_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["symbol"])
        w.writeheader()
        for s in symbols:
            w.writerow({"symbol": s})

    start_ms = 1_751_328_000_000  # 2025-07-01T00:00:00Z
    end_ms = start_ms + 900 * 3_600_000  # 900 horas (~37.5 dias sintéticos)
    settings = Batch4ValHoldoutSettings(
        start_ms=start_ms,
        end_ms=end_ms,
        universe_csv=uni_csv,
        output_dir=tmp_path / "out",
        cache_dir=tmp_path / "cache",
        mc_simulations=50,
        wf_folds=2,
        request_interval_seconds=0.0,
    )
    fake = _FakeValClient(symbols, start_ms, end_ms)

    # Coleta em shard
    sh = collect_batch4_validation_shard(
        shard_index=0,
        num_shards=1,
        settings=settings,
        client=fake,  # type: ignore[arg-type]
    )
    assert sh["symbols_count"] == 3

    # Pipeline completo Etapa A + Etapa B (uso único)
    out = run_batch4_validation_and_holdout(
        settings=settings,
        client=fake,  # type: ignore[arg-type]
    )
    manifest = out["manifest"]
    assert manifest["live_trading_enabled"] is False
    assert manifest["holdout_single_use_verified"] is True
    assert manifest["holdout_series_unlocked"] == 6  # 3 moedas × (1H, 2H)
    assert manifest["selected_causal_tie_breaker"] in ("volume_24h", "atr_pct")
    assert manifest["holdout_mean_real_funding_coverage_pct"] > 90.0

    # Verifica 3 tie-breakers × 2 finalistas × 2 perfis = 12 linhas na Etapa A
    assert len(out["stage_a_tie_breakers"]) == 12
    # Verifica 2 finalistas × 3 escopos (market_wide + 20_5x + 50_5x) = 6 linhas de robustez
    assert len(out["stage_a_robustness"]) == 6
    # Verifica Etapa B: 2 linhas market-wide e 4 linhas carteira
    assert len(out["stage_b_market_wide"]) == 2
    assert len(out["stage_b_portfolio"]) == 4
    assert all(r["holdout_unlock_count"] == 1 for r in out["holdout_audit_rows"])

    # Verifica causalidade explícita do tie-breaker volume_24h e atr_pct no simulador
    cfg = load_lab_config()
    prof = cfg.account_profiles["reference_baseline"]
    arm = next(a for a in BATCH4_FIXED_STRATEGIES if a.arm_id == "C43_SHORT_2R")
    contracts = {c.symbol: c for c in fake.fetch_contracts()}
    assets_data = {}
    for s in symbols:
        b1, _ = fake.fetch_candles(symbol=s, timeframe="1H", start_ms=start_ms, end_ms=end_ms)
        b4, _ = fake.fetch_candles(symbol=s, timeframe="4H", start_ms=start_ms, end_ms=end_ms)
        assets_data[s] = (contracts[s], b1, b4)

    for tb in ("alphabetical", "volume_24h", "atr_pct"):
        r = simulate_multi_asset_portfolio(
            arm=arm,
            timeframe="1H",
            profile=prof,
            assets_data=assets_data,
            tie_breaker=tb,  # type: ignore[arg-type]
        )
        assert r["tie_breaker"] == tb
        assert "top1_symbol_share_pct" in r
        assert "expectancy_r" in r
