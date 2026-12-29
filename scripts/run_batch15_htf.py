#!/usr/bin/env python3
"""CLI offline do Lote Empírico 15 — Varredura HTF (6H, 12H e 1D)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch15_htf import run_batch15_htf_study


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    parser = argparse.ArgumentParser(
        description="Run Empirical Batch 15 offline HTF (6H/12H/1D) scan."
    )
    parser.add_argument(
        "--cache-dir",
        required=True,
        help="Diretório com cache local do Lote 13 (candles/ e contracts/).",
    )
    parser.add_argument(
        "--output-dir",
        default="reports/lote_empirico_15_htf",
        help="Diretório de saída dos relatórios CSV/JSON/README.",
    )
    parser.add_argument(
        "--cache-source-label",
        default="batch13-shard-0..4 (Run 52400568469)",
        help="Identificação da origem do cache registrada no manifest.json.",
    )
    args = parser.parse_args()
    manifest = run_batch15_htf_study(
        cache_dir=Path(args.cache_dir),
        output_dir=Path(args.output_dir),
        cache_source_label=args.cache_source_label,
    )
    print(json.dumps(manifest["counts"], indent=2))


if __name__ == "__main__":
    main()
