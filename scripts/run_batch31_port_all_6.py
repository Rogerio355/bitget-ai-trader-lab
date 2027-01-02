#!/usr/bin/env python3
"""CLI offline do Lote Empírico 31 — PORT_ALL_4 vs PORT_ALL_6 e MAX_NOTIONAL_1_5X_EQUITY."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch31_port_all_6 import (
    DEFAULT_MC_ITERATIONS_31,
    DEFAULT_MC_SEED_31,
    DEFAULT_SUBPERIODS_31,
    run_batch31_port_all_6_study,
)


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    parser = argparse.ArgumentParser(
        description="Run Empirical Batch 31 offline PORT_ALL_6 and notional cap comparison."
    )
    parser.add_argument("--cache-dir", required=True)
    parser.add_argument("--output-dir", default="reports/lote_empirico_31_port_all_6")
    parser.add_argument(
        "--cache-source-label",
        default="batch13-shard-0..4 (Run 52400568469)",
    )
    parser.add_argument("--mc-iterations", type=int, default=DEFAULT_MC_ITERATIONS_31)
    parser.add_argument("--mc-seed", type=int, default=DEFAULT_MC_SEED_31)
    parser.add_argument("--n-subperiods", type=int, default=DEFAULT_SUBPERIODS_31)
    args = parser.parse_args()
    manifest = run_batch31_port_all_6_study(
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
