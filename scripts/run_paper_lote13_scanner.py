"""CLI unificada para os 4 scanners independentes read-only do Lote Empírico 13."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.paper.lote13_scanner import (
    LOTE13_SCANNER_SPECS,
    run_lote13_paper_scanner_cycle,
)


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    parser = argparse.ArgumentParser(
        description="Executa 1 ciclo read-only de um dos 4 scanners independentes do Lote 13."
    )
    parser.add_argument(
        "--scanner-id", choices=tuple(LOTE13_SCANNER_SPECS.keys()), required=True
    )
    parser.add_argument("--state-dir", default=None)
    parser.add_argument("--reports-dir", default=None)
    parser.add_argument("--max-symbols", type=int, default=None)
    args = parser.parse_args()

    spec = LOTE13_SCANNER_SPECS[args.scanner_id]
    status = run_lote13_paper_scanner_cycle(
        spec=spec,
        state_dir=Path(args.state_dir) if args.state_dir else None,
        reports_dir=Path(args.reports_dir) if args.reports_dir else None,
        max_symbols_override=args.max_symbols,
    )
    print(
        json.dumps(
            {
                "strategy": status["strategy"],
                "timeframe": status["timeframe"],
                "macro_filter": status["macro_filter"],
                "last_closed_bar_close_utc": status["last_closed_bar_close_utc"],
                "symbols_scanned": status["symbols_scanned_with_closed_bar"],
                "signals_detected": status["signals_detected_count"],
                "cycles_completed": status["cycles_completed"],
                "state_sha256": status["state_sha256"],
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
