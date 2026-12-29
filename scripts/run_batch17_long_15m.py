#!/usr/bin/env python3
"""CLI do Lote Empírico 17 — Varredura Sistemática de LONG em 15m (Shards + Agregador)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch17_long_15m import (
    run_batch17_aggregate_and_phase2,
    run_batch17_shard,
)


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    parser = argparse.ArgumentParser(description="Run Empirical Batch 17 (15m LONG multi-regime).")
    parser.add_argument("--step", required=True, choices=("shard", "aggregate"))
    parser.add_argument("--shard-index", type=int, default=0)
    parser.add_argument("--num-shards", type=int, default=10)
    parser.add_argument("--output-dir", default="reports/lote_empirico_17_long_15m")
    parser.add_argument("--cache-dir", default="data_cache")
    parser.add_argument("--top-k-phase2", type=int, default=12)
    args = parser.parse_args()

    if args.step == "shard":
        res = run_batch17_shard(
            shard_index=args.shard_index,
            num_shards=args.num_shards,
            output_dir=Path(args.output_dir),
            cache_dir=Path(args.cache_dir),
        )
    else:
        res = run_batch17_aggregate_and_phase2(
            num_shards=args.num_shards,
            output_dir=Path(args.output_dir),
            cache_dir=Path(args.cache_dir),
            top_k_phase2=args.top_k_phase2,
        )["counts"]
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
