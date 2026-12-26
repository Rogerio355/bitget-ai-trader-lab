"""CLI do Lote Empírico 5: impacto Maker vs Taker em 5m/15m/30m (Top 12) + carteira 24h."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from bitget_lab.research.batch5_maker_taker import (
    Batch5Settings,
    run_batch5_aggregate_and_portfolio,
    run_batch5_shard,
)


def _parse_iso_ms(text: str) -> int:
    dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return int(dt.timestamp() * 1000)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Lote Empírico 5: Maker vs Taker em 5m/15m/30m (Top 12, holdout selado)"
    )
    parser.add_argument("--step", choices=("shard", "aggregate"), required=True)
    parser.add_argument("--shard-index", type=int, default=0)
    parser.add_argument("--num-shards", type=int, default=6)
    parser.add_argument("--start", default="2026-06-25")
    parser.add_argument("--end", default="2026-12-25")
    parser.add_argument("--output-dir", default="reports/lote_empirico_5")
    parser.add_argument("--cache-dir", default="data_cache")
    args = parser.parse_args()

    settings = Batch5Settings(
        start_ms=_parse_iso_ms(args.start),
        end_ms=_parse_iso_ms(args.end),
        output_dir=Path(args.output_dir),
        cache_dir=Path(args.cache_dir),
    )

    if args.step == "shard":
        acc = run_batch5_shard(
            shard_index=args.shard_index,
            num_shards=args.num_shards,
            settings=settings,
        )
        print(json.dumps(acc, indent=2))
    else:
        res = run_batch5_aggregate_and_portfolio(
            num_shards=args.num_shards,
            settings=settings,
        )
        print(json.dumps(res["manifest"], indent=2))


if __name__ == "__main__":
    main()
