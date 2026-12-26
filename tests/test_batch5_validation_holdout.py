"""Testes offline para fechamento do Lote 5 (Etapa A, maker/taker e holdout uso único)."""

from __future__ import annotations

import math
from pathlib import Path

from bitget_lab.catalog import load_lab_config
from bitget_lab.data import DataQualityReport
from bitget_lab.engine import FundingEvent, OHLCVBar
from bitget_lab.research.batch5_maker_taker import (
    BATCH5_FIXED_ARMS,
    simulate_batch5_portfolio,
)
from bitget_lab.research.batch5_validation_holdout import (
    BATCH5_HIGHLIGHTS,
    Batch5ValHoldoutSettings,
    collect_batch5_validation_shard,
    run_batch5_validation_and_holdout,
)
from bitget_lab.risk import ContractSpec


def _make_bars(
    *,
    start_ms: int,
    step_ms: int,
    count: int,
    base: float,
    vol_mult: float = 1.0,
) -> tuple[OHLCVBar, ...]:
    out: list[OHLCVBar] = []
    price = base
    for i in range(count):
        ts = start_ms + i * step_ms
        drift = -0.0010 if (i % 120) < 70 else 0.0015
        wave = 0.010 * math.sin(i / 3.5)
        o = max(0.2, price)
        c = max(0.2, o * (1.0 + drift + wave))
        hi = max(o, c) * 1.007
        lo = min(o, c) * 0.993
        out.append(
            OHLCVBar(
                timestamp_ms=ts,
                close_timestamp_ms=ts + step_ms,
                open=round(o, 4),
                high=round(hi, 4),
                low=round(lo, 4),
                close=round(c, 4),
                volume=1000.0 * vol_mult,
                mark_open=round(o, 4),
                mark_high=round(hi, 4),
                mark_low=round(lo, 4),
                mark_close=round(c, 4),
            )
        )
        price = c
    return tuple(out)


class _FakeBatch5ValClient:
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
        step_ms = 1_800_000 if timeframe == "30m" else 14_400_000
        count = max(30, (end_ms - start_ms) // step_ms)
        idx = self.symbols.index(symbol)
        bars = _make_bars(
            start_ms=start_ms,
            step_ms=step_ms,
            count=count,
            base=10.0 + idx * 4.0,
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


def test_batch5_validation_and_single_use_holdout(tmp_path: Path) -> None:
    symbols = ("AAAUSDT", "BBBUSDT", "CCCUSDT")
    start_ms = 1_782_345_600_000  # 2026-06-25T00:00:00Z
    end_ms = start_ms + 600 * 1_800_000  # 600 barras 30m (~12.5 dias sintéticos)
    settings = Batch5ValHoldoutSettings(
        start_ms=start_ms,
        end_ms=end_ms,
        symbols=symbols,
        output_dir=tmp_path / "out",
        cache_dir=tmp_path / "cache",
        mc_simulations=50,
        wf_folds=2,
        macro_warmup_days=5,
        request_interval_seconds=0.0,
    )
    fake = _FakeBatch5ValClient(symbols)

    sh = collect_batch5_validation_shard(
        shard_index=0,
        num_shards=1,
        settings=settings,
        client=fake,  # type: ignore[arg-type]
    )
    assert sh["symbols_count"] == 3
    assert all(v > 0 for v in sh["funding_events_by_symbol"].values())

    out = run_batch5_validation_and_holdout(
        settings=settings,
        client=fake,  # type: ignore[arg-type]
    )
    manifest = out["manifest"]
    assert manifest["live_trading_enabled"] is False
    assert manifest["tie_breaker"] == "volume_24h"
    assert manifest["macro_regime_filter"] == "4H_EMA200_CAUSAL"
    assert manifest["holdout_single_use_verified"] is True
    assert manifest["holdout_series_unlocked"] == 3
    assert manifest["holdout_mean_real_funding_coverage_pct"] > 90.0
    assert manifest["highlights"] == [
        "C43_SHORT_2R|30m",
        "S22_SHORT_ATR2R|30m",
        "S59_LONG_ATR2R|30m",
        "C34_LONG_2R|30m",
    ]
    assert len(BATCH5_HIGHLIGHTS) == 4

    # Etapa A: 4 destaques × 2 modos (mt/mm) × 3 escopos (agg, 20_5x, 50_5x) = 24 linhas
    assert len(out["stage_a_robustness"]) == 24
    # Folds: 24 × 2 folds = 48 linhas
    assert len(out["stage_a_wf_folds"]) == 48
    # Comparativo direto mt vs mm: 4 × 3 = 12 linhas
    assert len(out["stage_a_mode_comparison"]) == 12

    # Etapa B: 4 destaques × 3 modos = 12 linhas agregadas; 12 × 2 perfis = 24 linhas carteira
    assert len(out["stage_b_aggregate"]) == 12
    assert len(out["stage_b_portfolio"]) == 24
    assert len(out["stage_b_per_symbol"]) == 36  # 4 × 3 símbolos × 3 modos
    assert all(r["holdout_unlock_count"] == 1 for r in out["holdout_audit_rows"])

    # Verifica que arquivos CSV/JSON foram gravados
    out_dir = settings.output_dir
    for fname in (
        "manifest.json",
        "stage_a_walkforward_sensitivity_mc.csv",
        "stage_a_walkforward_sensitivity_mc.json",
        "stage_a_walkforward_folds.csv",
        "stage_a_walkforward_folds.json",
        "stage_a_mode_comparison.csv",
        "stage_a_mode_comparison.json",
        "stage_b_holdout_aggregate.csv",
        "stage_b_holdout_aggregate.json",
        "stage_b_holdout_per_symbol.csv",
        "stage_b_holdout_portfolio.csv",
        "stage_b_holdout_portfolio.json",
        "holdout_single_use_audit.csv",
    ):
        assert (out_dir / fname).is_file()


def test_simulate_batch5_portfolio_real_funding_and_concentration() -> None:
    cfg = load_lab_config()
    prof = cfg.account_profiles["reference_baseline"]
    arm = next(a for a in BATCH5_FIXED_ARMS if a.arm_id == "C43_SHORT_2R")
    start_ms = 1_782_345_600_000
    end_ms = start_ms + 300 * 1_800_000
    fake = _FakeBatch5ValClient(("AAAUSDT", "BBBUSDT"))
    contracts = {c.symbol: c for c in fake.fetch_contracts()}
    assets_data = {}
    funding_map = {}
    for sym in ("AAAUSDT", "BBBUSDT"):
        b30, _ = fake.fetch_candles(symbol=sym, timeframe="30m", start_ms=start_ms, end_ms=end_ms)
        b4h, _ = fake.fetch_candles(symbol=sym, timeframe="4H", start_ms=start_ms, end_ms=end_ms)
        assets_data[sym] = (contracts[sym], b30, b4h)
        funding_map[sym] = fake.fetch_funding_history(symbol=sym, start_ms=start_ms, end_ms=end_ms)

    r_no_f = simulate_batch5_portfolio(
        arm=arm,
        timeframe="30m",
        profile=prof,
        execution_mode="maker_taker",
        assets_data=assets_data,
        include_trade_pnls=True,
    )
    r_with_f = simulate_batch5_portfolio(
        arm=arm,
        timeframe="30m",
        profile=prof,
        execution_mode="maker_taker",
        assets_data=assets_data,
        funding_events_by_symbol=funding_map,
        include_trade_pnls=True,
    )
    funding_zero = {
        sym: tuple(FundingEvent(timestamp_ms=e.timestamp_ms, rate=0.0) for e in evs)
        for sym, evs in funding_map.items()
    }
    r_zero_f = simulate_batch5_portfolio(
        arm=arm,
        timeframe="30m",
        profile=prof,
        execution_mode="maker_taker",
        assets_data=assets_data,
        funding_events_by_symbol=funding_zero,
        include_trade_pnls=True,
    )
    assert "closed_pnls" in r_no_f
    assert "top1_symbol_share_pct" in r_with_f
    assert "top5_symbols_share_pct" in r_with_f
    assert r_no_f["real_funding_events_applied"] == 0
    assert r_zero_f["real_funding_usdt"] == 0.0
    assert r_zero_f["net_return_usdt"] == r_no_f["net_return_usdt"]
    assert r_zero_f["stress_001_net_usdt"] == r_no_f["stress_001_net_usdt"]
    assert r_zero_f["stress_003_net_usdt"] == r_no_f["stress_003_net_usdt"]
    # Stress 0.01% e 0.03% calculado sobre PnL de execução (não duplica funding real)
    if r_with_f["fees_usdt"] == r_no_f["fees_usdt"]:
        assert r_with_f["stress_001_net_usdt"] == r_no_f["stress_001_net_usdt"]
        assert r_with_f["stress_003_net_usdt"] == r_no_f["stress_003_net_usdt"]
