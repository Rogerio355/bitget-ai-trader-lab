#!/usr/bin/env python3
"""CLI para execução de um ciclo read-only de qualquer um dos 3 scanners HTF do Lote 15."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.paper.lote15_htf_scanner import (
    LOTE15_SCANNER_SPECS,
    run_lote15_paper_scanner_cycle,
)


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    parser = argparse.ArgumentParser(description="Run a Lote 15 read-only HTF paper scanner cycle.")
    parser.add_argument(
        "--scanner-id",
        required=True,
        choices=sorted(LOTE15_SCANNER_SPECS.keys()),
        help="Identificador congelado do scanner HTF.",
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
    spec = LOTE15_SCANNER_SPECS[args.scanner_id]
    status = run_lote15_paper_scanner_cycle(
        spec=spec,
        state_dir=Path(args.state_dir) if args.state_dir else None,
        reports_dir=Path(args.reports_dir) if args.reports_dir else None,
        max_symbols_override=args.max_symbols,
    )
    print(json.dumps(status, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
