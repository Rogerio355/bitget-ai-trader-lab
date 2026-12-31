#!/usr/bin/env python3
"""CLI do Lote Empírico 24 — Funding Rate & Open Interest (Bitget real + proxy Binance)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch24_funding_oi import (
    collect_batch24_shard,
    run_batch24_offline_backtest,
)


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    parser = argparse.ArgumentParser(
        description="Empirical Batch 24: Funding Rate & Open Interest probe + offline backtest."
    )
    parser.add_argument("--step", choices=("collect-shard", "offline-backtest"), required=True)
    parser.add_argument("--shard-index", type=int, default=0)
    parser.add_argument("--num-shards", type=int, default=5)
    parser.add_argument("--cache-dir", default="data_cache")
    parser.add_argument("--output-dir", default="reports/lote_empirico_24_funding_oi")
    parser.add_argument("--skip-candles", action="store_true")
    parser.add_argument("--skip-binance-proxy", action="store_true")
    parser.add_argument("--skip-vision-oi", action="store_true")
    args = parser.parse_args()

    if args.step == "collect-shard":
        summary = collect_batch24_shard(
            shard_index=args.shard_index,
            num_shards=args.num_shards,
            cache_dir=Path(args.cache_dir),
            collect_candles=not args.skip_candles,
            fetch_binance_proxy=not args.skip_binance_proxy,
            fetch_vision_oi_metrics=not args.skip_vision_oi,
        )
        print(json.dumps(summary, indent=2))
    else:
        manifest = run_batch24_offline_backtest(
            cache_dir=Path(args.cache_dir),
            output_dir=Path(args.output_dir),
            num_shards=args.num_shards,
        )
        print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
