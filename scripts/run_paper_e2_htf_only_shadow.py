#!/usr/bin/env python3
"""CLI para execução de um ciclo read-only do scanner shadow E2_HTF_ONLY."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.paper.e2_htf_only_shadow_scanner import run_e2_htf_only_shadow_cycle


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    parser = argparse.ArgumentParser(
        description="Run an E2_HTF_ONLY shadow read-only paper scanner cycle."
    )
    parser.add_argument("--max-symbols", type=int, default=None)
    parser.add_argument("--state-dir", default=None)
    parser.add_argument("--reports-dir", default=None)
    args = parser.parse_args()
    status = run_e2_htf_only_shadow_cycle(
        state_dir=Path(args.state_dir) if args.state_dir else None,
        reports_dir=Path(args.reports_dir) if args.reports_dir else None,
        max_symbols_override=args.max_symbols,
    )
    print(json.dumps(status, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
