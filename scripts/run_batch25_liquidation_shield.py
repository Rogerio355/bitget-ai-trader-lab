#!/usr/bin/env python3
"""CLI offline do Lote Empírico 25 — Blindagem contra Liquidação e Tie-Breakers."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch25_liquidation_shield import run_batch25_liquidation_shield_study


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    parser = argparse.ArgumentParser(
        description="Run Empirical Batch 25 offline liquidation shield and tie-breaker study."
    )
    parser.add_argument("--cache-dir", required=True)
    parser.add_argument("--output-dir", default="reports/lote_empirico_25_blindagem_liquidacao")
    parser.add_argument(
        "--cache-source-label",
        default="batch13-shard-0..4 (Run 52400568469)",
    )
    args = parser.parse_args()
    manifest = run_batch25_liquidation_shield_study(
        cache_dir=Path(args.cache_dir),
        output_dir=Path(args.output_dir),
        cache_source_label=args.cache_source_label,
    )
    print(json.dumps(manifest["counts"], indent=2))


if __name__ == "__main__":
    main()
