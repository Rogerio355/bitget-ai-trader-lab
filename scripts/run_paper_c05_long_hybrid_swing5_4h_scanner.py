#!/usr/bin/env python3
"""CLI para execução de um ciclo read-only do scanner C05_LONG_HYBRID_SWING5 | 4H."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.paper.c05_long_hybrid_swing5_4h_scanner import (
    run_paper_c05_long_hybrid_swing5_4h_cycle,
)


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    parser = argparse.ArgumentParser(
        description="Run a C05_LONG_HYBRID_SWING5 | 4H read-only shadow paper scanner cycle."
    )
    parser.add_argument(
        "--max-symbols",
        type=int,
        default=None,
        help="Opcional: limitar universo para smoke run local.",
    )
    parser.add_argument(
        "--state-dir",
        default=None,
        help="Opcional: sobrescrever diretório de estado.",
    )
    parser.add_argument(
        "--reports-dir",
        default=None,
        help="Opcional: sobrescrever diretório de relatórios.",
    )
    args = parser.parse_args()
    status = run_paper_c05_long_hybrid_swing5_4h_cycle(
        state_dir=Path(args.state_dir) if args.state_dir else None,
        reports_dir=Path(args.reports_dir) if args.reports_dir else None,
        max_symbols_override=args.max_symbols,
    )
    print(json.dumps(status, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
