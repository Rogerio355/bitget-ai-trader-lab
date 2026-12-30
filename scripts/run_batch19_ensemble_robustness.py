#!/usr/bin/env python3
"""CLI offline para execução do Lote Empírico 19 (zero chamadas HTTP à Bitget)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch19_ensemble_robustness import run_batch19_study


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    parser = argparse.ArgumentParser(description="Run offline Lote Empírico 19 study.")
    parser.add_argument("--cache-dir", default="/tmp/b13_merged_cache")
    parser.add_argument("--output-dir", default="reports/lote_empirico_19_ensemble_robustez")
    args = parser.parse_args()
    manifest = run_batch19_study(
        cache_dir=Path(args.cache_dir),
        output_dir=Path(args.output_dir),
    )
    print(json.dumps(manifest["counts"], indent=2))


if __name__ == "__main__":
    main()
