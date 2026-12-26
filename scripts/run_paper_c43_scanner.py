"""CLI do scanner multi-ativo em Paper Trading (somente leitura) para C43_SHORT_2R | 2H."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab.paper.c43_scanner import (
    PaperC43ScannerSettings,
    run_paper_c43_scanner_cycle,
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Paper Trading Scanner Read-Only: C43_SHORT_2R | 2H + 4H_EMA200_CAUSAL"
    )
    parser.add_argument("--state-dir", default="state/paper_c43_short_2h")
    parser.add_argument("--reports-dir", default="reports/paper_c43_short_2h")
    parser.add_argument("--min-vol-24h", type=float, default=1_000_000.0)
    parser.add_argument("--max-min-notional", type=float, default=5.0)
    parser.add_argument("--max-symbols", type=int, default=None)
    args = parser.parse_args()

    settings = PaperC43ScannerSettings(
        state_dir=Path(args.state_dir),
        reports_dir=Path(args.reports_dir),
        min_volume_24h_usdt=args.min_vol_24h,
        max_effective_min_notional_usdt=args.max_min_notional,
        max_symbols_override=args.max_symbols,
    )
    status = run_paper_c43_scanner_cycle(settings=settings)
    print(json.dumps(status, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
