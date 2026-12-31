#!/usr/bin/env python3
"""CLI offline do Lote Empírico 21 — Varredura SHORT em 1H e 4H."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch21_short_1h_4h import run_batch21_short_1h_4h_study


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    parser = argparse.ArgumentParser(
        description="Run Empirical Batch 21 offline SHORT-only 1H/4H scan."
    )
    parser.add_argument("--cache-dir", required=True)
    parser.add_argument("--output-dir", default="reports/lote_empirico_21_short_1h_4h")
    parser.add_argument("--max-workers", type=int, default=None)
    parser.add_argument("--top-k-phase2", type=int, default=12)
    parser.add_argument("--checkpoint-dir", default=None)
    args = parser.parse_args()
    manifest = run_batch21_short_1h_4h_study(
        cache_dir=Path(args.cache_dir),
        output_dir=Path(args.output_dir),
        max_workers=args.max_workers,
        top_k_phase2=args.top_k_phase2,
        checkpoint_dir=Path(args.checkpoint_dir) if args.checkpoint_dir else None,
    )
    print(json.dumps(manifest["counts"], indent=2))


if __name__ == "__main__":
    main()
