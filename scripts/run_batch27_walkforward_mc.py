#!/usr/bin/env python3
"""CLI offline do Lote Empírico 27 — Walk-Forward (3 sub-janelas), Monte Carlo e Outliers Top-3."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch27_walkforward_mc import (
    DEFAULT_MC_ITERATIONS,
    DEFAULT_MC_SEED,
    DEFAULT_SUBPERIODS,
    run_batch27_walkforward_mc_study,
)


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    parser = argparse.ArgumentParser(
        description=(
            "Run Empirical Batch 27 offline walk-forward, Monte Carlo bootstrap, "
            "and top-3 outlier dependency study."
        )
    )
    parser.add_argument("--cache-dir", required=True)
    parser.add_argument("--output-dir", default="reports/lote_empirico_27_walkforward_montecarlo")
    parser.add_argument(
        "--cache-source-label",
        default="batch13-shard-0..4 (Run 52400568469)",
    )
    parser.add_argument("--mc-iterations", type=int, default=DEFAULT_MC_ITERATIONS)
    parser.add_argument("--mc-seed", type=int, default=DEFAULT_MC_SEED)
    parser.add_argument("--n-subperiods", type=int, default=DEFAULT_SUBPERIODS)
    args = parser.parse_args()
    manifest = run_batch27_walkforward_mc_study(
        cache_dir=Path(args.cache_dir),
        output_dir=Path(args.output_dir),
        cache_source_label=args.cache_source_label,
        mc_iterations=args.mc_iterations,
        mc_seed=args.mc_seed,
        n_subperiods=args.n_subperiods,
    )
    print(json.dumps(manifest["counts"], indent=2))


if __name__ == "__main__":
    main()
