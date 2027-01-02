#!/usr/bin/env python3
"""CLI offline do Lote Empírico 30 — Stress Tests (8H: S54, S21, C01) e PORT_ALL_4."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch30_stress_8h import (
    DEFAULT_MC_ITERATIONS_30,
    DEFAULT_MC_SEED_30,
    DEFAULT_SUBPERIODS_30,
    run_batch30_stress_8h_study,
)


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    parser = argparse.ArgumentParser(
        description="Run Empirical Batch 30 offline stress tests on 8H candidates and PORT_ALL_4."
    )
    parser.add_argument("--cache-dir", required=True)
    parser.add_argument("--output-dir", default="reports/lote_empirico_30_stress_novos_8h")
    parser.add_argument(
        "--cache-source-label",
        default="batch13-shard-0..4 (Run 52400568469)",
    )
    parser.add_argument("--mc-iterations", type=int, default=DEFAULT_MC_ITERATIONS_30)
    parser.add_argument("--mc-seed", type=int, default=DEFAULT_MC_SEED_30)
    parser.add_argument("--n-subperiods", type=int, default=DEFAULT_SUBPERIODS_30)
    args = parser.parse_args()
    manifest = run_batch30_stress_8h_study(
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
