"""CLI do Lote Empírico 9+10 (5 shards × 10 moedas × 24 braços SHORT | 2H + agregador/carteira)."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch4_market_wide import load_universe_symbols
from bitget_lab.research.batch9_10_short_2h import (
    BATCH9_10_TIE_BREAKER,
    BATCH9_10_TIMEFRAMES,
    Batch910Settings,
    run_batch9_10_aggregate_and_portfolio,
    run_batch9_10_shard,
)


def _ms(date_str: str) -> int:
    dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=UTC)
    return int(dt.timestamp() * 1000)


def main() -> None:
    assert LIVE_TRADING_ENABLED is False, "Live trading must remain permanently disabled."
    ap = argparse.ArgumentParser()
    ap.add_argument("--step", choices=("shard", "aggregate"), required=True)
    ap.add_argument("--shard-index", type=int, default=0)
    ap.add_argument("--num-shards", type=int, default=5)
    ap.add_argument(
        "--universe-csv", default="reports/lote_empirico_4_probe/eligible_universe_18m.csv"
    )
    ap.add_argument("--start", default="2025-07-01")
    ap.add_argument("--end", default="2026-12-25")
    ap.add_argument("--tie-breaker", default=BATCH9_10_TIE_BREAKER)
    ap.add_argument("--output-dir", default="reports/lote_empirico_9_10")
    ap.add_argument("--cache-dir", default="data_cache")
    args = ap.parse_args()

    symbols = load_universe_symbols(args.universe_csv)
    settings = Batch910Settings(
        start_ms=_ms(args.start),
        end_ms=_ms(args.end),
        symbols=symbols,
        timeframes=BATCH9_10_TIMEFRAMES,
        tie_breaker=args.tie_breaker,
        output_dir=args.output_dir,
        cache_dir=args.cache_dir,
    )
    if args.step == "shard":
        res = run_batch9_10_shard(
            shard_index=args.shard_index, num_shards=args.num_shards, settings=settings
        )
        print(
            f"BATCH9_10_SHARD_{args.shard_index}_DONE syms={len(res['symbols'])} "
            f"counts={res['counts']}"
        )
    else:
        manifest = run_batch9_10_aggregate_and_portfolio(
            num_shards=args.num_shards, settings=settings
        )
        print("BATCH9_10_MANIFEST:", manifest)


if __name__ == "__main__":
    main()
