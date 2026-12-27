"""CLI do 4º scanner independente em Paper Trading read-only (carteira combinada 1C + 1O, 2H)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.paper.combined_1c_1o_scanner import (
    PaperCombined1C1OSettings,
    run_paper_combined_1c_1o_cycle,
)


def main() -> None:
    assert LIVE_TRADING_ENABLED is False, "Live trading must remain permanently disabled."
    parser = argparse.ArgumentParser(
        description="Paper Trading Scanner Read-Only: COMBINED 1C+1O (C43>C09 + S43 | SHORT 2H)"
    )
    parser.add_argument("--state-dir", default="state/paper_combined_1c_1o_2h")
    parser.add_argument("--reports-dir", default="reports/paper_combined_1c_1o_2h")
    parser.add_argument("--lookback-1h-hours", type=int, default=600)
    parser.add_argument("--min-vol-24h", type=float, default=1_000_000.0)
    parser.add_argument("--max-min-notional", type=float, default=5.0)
    parser.add_argument("--max-symbols", type=int, default=None)
    args = parser.parse_args()

    settings = PaperCombined1C1OSettings(
        state_dir=Path(args.state_dir),
        reports_dir=Path(args.reports_dir),
        lookback_1h_hours=args.lookback_1h_hours,
        min_volume_24h_usdt=args.min_vol_24h,
        max_effective_min_notional_usdt=args.max_min_notional,
        max_symbols_override=args.max_symbols,
    )
    status = run_paper_combined_1c_1o_cycle(settings=settings)
    print(json.dumps(status, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
