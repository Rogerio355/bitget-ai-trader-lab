"""CLI runner do Lote Empírico 12 (Fase 1 em shards + Agregação / Fase 2).

Somente endpoints públicos read-only da Bitget (zero API keys, LIVE_TRADING_ENABLED = False).
Holdout final (~2026-10-13..2026-12-25) permanece 100% SELADO (`unlock_count == 0`).
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch12_ltf_scan import (
    Batch12Settings,
    run_batch12_aggregate_and_phase2,
    run_batch12_shard,
)


def _ms(date_str: str) -> int:
    return int(datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=UTC).timestamp() * 1000)


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    ap = argparse.ArgumentParser()
    ap.add_argument("--step", choices=("shard", "aggregate"), required=True)
    ap.add_argument("--shard-index", type=int, default=0)
    ap.add_argument("--num-shards", type=int, default=10)
    ap.add_argument("--start", default="2025-12-25")
    ap.add_argument("--end", default="2026-12-25")
    ap.add_argument("--output-dir", default="reports/lote_empirico_12")
    ap.add_argument("--cache-dir", default="data_cache")
    ap.add_argument("--top-finalists", type=int, default=12)
    args = ap.parse_args()

    settings = Batch12Settings(
        start_ms=_ms(args.start),
        end_ms=_ms(args.end),
        output_dir=Path(args.output_dir),
        cache_dir=Path(args.cache_dir),
        top_finalists=args.top_finalists,
    )
    if args.step == "shard":
        acct = run_batch12_shard(
            shard_index=args.shard_index,
            num_shards=args.num_shards,
            settings=settings,
        )
        print(f"Shard {args.shard_index} finished: {acct}", flush=True)
    else:
        manifest = run_batch12_aggregate_and_phase2(
            num_shards=args.num_shards,
            settings=settings,
        )
        print(
            f"Aggregate + Phase 2 finished: accounting={manifest['accounting']} "
            f"holdout_unlock={manifest['holdout_unlock_count']}",
            flush=True,
        )


if __name__ == "__main__":
    main()
