"""CLI runner do Lote Empírico 13 (Coleta em shards + Simulação bi-direcional multi-regime)."""

from __future__ import annotations

import argparse
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch13_bidirectional import (
    run_batch13_aggregate_and_simulate,
    run_batch13_collect_shard,
)


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    ap = argparse.ArgumentParser()
    ap.add_argument("--step", choices=("shard", "aggregate"), required=True)
    ap.add_argument("--shard-index", type=int, default=0)
    ap.add_argument("--num-shards", type=int, default=5)
    ap.add_argument("--output-dir", default="reports/lote_empirico_13_bidirecional")
    ap.add_argument("--cache-dir", default="data_cache")
    args = ap.parse_args()

    out = Path(args.output_dir)
    cache = Path(args.cache_dir)
    if args.step == "shard":
        res = run_batch13_collect_shard(
            shard_index=args.shard_index,
            num_shards=args.num_shards,
            output_dir=out,
            cache_dir=cache,
        )
        print(f"Shard {args.shard_index} collected: {res}", flush=True)
    else:
        manifest = run_batch13_aggregate_and_simulate(
            num_shards=args.num_shards,
            output_dir=out,
            cache_dir=cache,
        )
        print(f"Batch 13 done: {manifest['counts']}", flush=True)


if __name__ == "__main__":
    main()
