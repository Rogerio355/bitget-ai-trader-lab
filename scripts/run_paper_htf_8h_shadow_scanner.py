#!/usr/bin/env python3
"""CLI para execução de um ciclo read-only dos scanners shadow 8H (C01_LONG_8H / S54_LONG_8H)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.paper.htf_8h_shadow_scanner import HTF_8H_SHADOW_SPECS, run_paper_8h_shadow_cycle


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    parser = argparse.ArgumentParser(
        description="Run an 8H shadow paper scanner cycle (C01_LONG_8H or S54_LONG_8H)."
    )
    parser.add_argument(
        "--scanner",
        required=True,
        choices=sorted(HTF_8H_SHADOW_SPECS.keys()),
        help="ID do scanner shadow 8H.",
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
    spec = HTF_8H_SHADOW_SPECS[args.scanner]
    status = run_paper_8h_shadow_cycle(
        spec=spec,
        state_dir=Path(args.state_dir) if args.state_dir else None,
        reports_dir=Path(args.reports_dir) if args.reports_dir else None,
        max_symbols_override=args.max_symbols,
    )
    print(json.dumps(status, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
