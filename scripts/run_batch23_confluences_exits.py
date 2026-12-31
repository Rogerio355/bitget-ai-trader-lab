#!/usr/bin/env python3
"""CLI offline do Lote Empírico 23 — Confluências 1C+1O e novos modelos de saída/stop."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch23_confluences_exits import run_batch23_confluences_exits_study


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    parser = argparse.ArgumentParser(
        description="Run Empirical Batch 23 offline confluences and exit/stop study."
    )
    parser.add_argument("--cache-dir", required=True)
    parser.add_argument("--output-dir", default="reports/lote_empirico_23_confluencias_saidas")
    args = parser.parse_args()
    manifest = run_batch23_confluences_exits_study(
        cache_dir=Path(args.cache_dir),
        output_dir=Path(args.output_dir),
    )
    print(json.dumps(manifest["counts"], indent=2))


if __name__ == "__main__":
    main()
