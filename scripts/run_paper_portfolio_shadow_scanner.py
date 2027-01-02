#!/usr/bin/env python3
"""CLI read-only dos scanners de portfólio (PORT_ALL_4_PLUS_C01 / PORT_ALL_6_NOTIONAL_1_5X)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.paper.portfolio_shadow_scanner import (
    PORTFOLIO_SHADOW_SPECS,
    run_paper_portfolio_shadow_cycle,
)


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    parser = argparse.ArgumentParser(
        description="Run a read-only multi-strategy portfolio shadow paper scanner cycle."
    )
    parser.add_argument(
        "--scanner",
        required=True,
        choices=sorted(PORTFOLIO_SHADOW_SPECS.keys()),
        help="ID do scanner shadow de portfólio.",
    )
    parser.add_argument("--max-symbols", type=int, default=None)
    parser.add_argument("--state-dir", default=None)
    parser.add_argument("--reports-dir", default=None)
    args = parser.parse_args()
    spec = PORTFOLIO_SHADOW_SPECS[args.scanner]
    status = run_paper_portfolio_shadow_cycle(
        spec=spec,
        state_dir=Path(args.state_dir) if args.state_dir else None,
        reports_dir=Path(args.reports_dir) if args.reports_dir else None,
        max_symbols_override=args.max_symbols,
    )
    print(json.dumps(status, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
