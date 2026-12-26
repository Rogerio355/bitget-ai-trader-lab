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


def test_reprice_closed_positions_for_mode_tp_and_stop() -> None:
    from bitget_lab.engine import ExitFillLeg, PositionRecord
    from bitget_lab.research.batch5_maker_taker import _reprice_closed_positions_for_mode
    from bitget_lab.risk import ExitManagementConfig

    tp_pos = PositionRecord(
        position_id=1,
        order_id=1,
        strategy_id="C43",
        symbol="BTCUSDT",
        side="SHORT",
        entry_order_type="MARKET_NEXT_OPEN",
        state="CLOSED_TARGET",
        entry_bar=10,
        entry_timestamp_ms=1_782_345_600_000,
        raw_entry_price=100.0,
        entry_price=100.0,
        initial_qty=10.0,
        open_qty=0.0,
        effective_leverage=5.0,
        allocated_margin_usdt=200.0,
        initial_stop_price=102.0,
        current_stop_price=102.0,
        target_price=96.0,
        partial_target_price=None,
        exit_config=ExitManagementConfig(target_r_multiple=2.0),
        liquidation_price=120.0,
        initial_risk_usdt=20.0,
        entry_fee_usdt=0.60,
        slippage_spread_cost_usdt=0.60,
        exit_fees_usdt=0.576,
        gross_pnl_usdt=40.0,
        net_pnl_usdt=38.224,
        exit_bar=15,
        exit_timestamp_ms=1_782_345_600_000 + 3_600_000,
        exit_legs=[
            ExitFillLeg(
                bar_index=15,
                timestamp_ms=1_782_345_600_000 + 3_600_000,
                qty=10.0,
                raw_price=96.0,
                exec_price=96.0,
                fee_usdt=0.576,
                gross_pnl_usdt=40.0,
                net_leg_pnl_usdt=39.424,
                reason="TARGET",
            )
        ],
    )
    sl_pos = PositionRecord(
        position_id=2,
        order_id=2,
        strategy_id="C43",
        symbol="BTCUSDT",
        side="SHORT",
        entry_order_type="MARKET_NEXT_OPEN",
        state="CLOSED_STOP",
        entry_bar=20,
        entry_timestamp_ms=1_782_345_600_000 + 7_200_000,
        raw_entry_price=100.0,
        entry_price=100.0,
        initial_qty=10.0,
        open_qty=0.0,
        effective_leverage=5.0,
        allocated_margin_usdt=200.0,
        initial_stop_price=102.0,
        current_stop_price=102.0,
        target_price=96.0,
        partial_target_price=None,
        exit_config=ExitManagementConfig(target_r_multiple=2.0),
        liquidation_price=120.0,
        initial_risk_usdt=20.0,
        entry_fee_usdt=0.60,
        slippage_spread_cost_usdt=0.60,
        exit_fees_usdt=0.612,
        gross_pnl_usdt=-20.0,
        net_pnl_usdt=-21.812,
        exit_bar=25,
        exit_timestamp_ms=1_782_345_600_000 + 10_800_000,
        exit_legs=[
            ExitFillLeg(
                bar_index=25,
                timestamp_ms=1_782_345_600_000 + 10_800_000,
                qty=10.0,
                raw_price=102.0,
                exec_price=102.0,
                fee_usdt=0.612,
                gross_pnl_usdt=-20.0,
                net_leg_pnl_usdt=-20.612,
                reason="STOP_LOSS",
            )
        ],
    )
    tt, _, _, _, _, _ = _reprice_closed_positions_for_mode([tp_pos, sl_pos], "taker_taker")
    mt, _, _, _, _, _ = _reprice_closed_positions_for_mode([tp_pos, sl_pos], "maker_taker")
    mm, _, _, _, _, _ = _reprice_closed_positions_for_mode([tp_pos, sl_pos], "maker_maker")
    mm_pure, _, _, _, _, _ = _reprice_closed_positions_for_mode(
        [tp_pos, sl_pos], "maker_maker", pure_maker_exit=True
    )
    assert sum(mm_pure) > sum(mm) > sum(mt) > sum(tt)
    # Stop-loss em maker_maker realista continua taker (igual ao maker_taker no trade de stop)
    assert mm[1] == mt[1]
    assert mm[0] > mt[0]
