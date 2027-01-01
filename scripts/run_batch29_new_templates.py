#!/usr/bin/env python3
"""CLI offline do Lote Empírico 29 — Varredura de Novos Templates e Impacto no PORT_ALL_4."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch29_new_templates import run_batch29_new_templates_study


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    parser = argparse.ArgumentParser(
        description="Run Empirical Batch 29 offline new templates scan and PORT_ALL_4 impact study."
    )
    parser.add_argument("--cache-dir", required=True)
    parser.add_argument(
        "--output-dir", default="reports/lote_empirico_29_varredura_novos_templates"
    )
    parser.add_argument(
        "--cache-source-label",
        default="batch13-shard-0..4 (Run 52400568469)",
    )
    parser.add_argument("--max-workers", type=int, default=None)
    args = parser.parse_args()
    manifest = run_batch29_new_templates_study(
        cache_dir=Path(args.cache_dir),
        output_dir=Path(args.output_dir),
        cache_source_label=args.cache_source_label,
        max_workers=args.max_workers,
    )
    print(json.dumps(manifest["counts"], indent=2))


if __name__ == "__main__":
    main()
