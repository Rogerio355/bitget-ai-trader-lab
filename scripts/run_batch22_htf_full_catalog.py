#!/usr/bin/env python3
"""CLI offline do Lote Empírico 22 — Catálogo completo em 6H, 12H e 1D."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch22_htf_full_catalog import run_batch22_htf_full_catalog_study


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    parser = argparse.ArgumentParser(
        description="Run Empirical Batch 22 offline 6H/12H/1D full catalog scan."
    )
    parser.add_argument("--cache-dir", required=True)
    parser.add_argument("--output-dir", default="reports/lote_empirico_22_htf_full_catalog")
    parser.add_argument("--max-workers", type=int, default=None)
    parser.add_argument("--per-bucket-phase2", type=int, default=3)
    parser.add_argument("--max-total-phase2", type=int, default=16)
    parser.add_argument("--checkpoint-dir", default=None)
    args = parser.parse_args()
    manifest = run_batch22_htf_full_catalog_study(
        cache_dir=Path(args.cache_dir),
        output_dir=Path(args.output_dir),
        max_workers=args.max_workers,
        per_bucket_phase2=args.per_bucket_phase2,
        max_total_phase2=args.max_total_phase2,
        checkpoint_dir=Path(args.checkpoint_dir) if args.checkpoint_dir else None,
    )
    print(json.dumps(manifest["counts"], indent=2))


if __name__ == "__main__":
    main()
