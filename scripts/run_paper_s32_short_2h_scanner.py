"""CLI do 6º scanner independente em Paper Trading read-only (S32_SHORT_ATR2R | 2H, Triple SMA)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.paper.s32_scanner import (
    S32_DEFAULT_LOOKBACK_1H_HOURS,
    PaperS32ScannerSettings,
    run_paper_s32_scanner_cycle,
)


def main() -> None:
    assert LIVE_TRADING_ENABLED is False, "Live trading must remain permanently disabled."
    parser = argparse.ArgumentParser(
        description=(
            "Paper Trading Scanner Read-Only — S32_SHORT_ATR2R | 2H "
            "(Triple SMA 20/50/200 + 4H_EMA200_CAUSAL, tie_breaker=volume_24h)"
        )
    )
    parser.add_argument("--state-dir", default="state/paper_s32_short_2h")
    parser.add_argument("--reports-dir", default="reports/paper_s32_short_2h")
    parser.add_argument("--lookback-1h-hours", type=int, default=S32_DEFAULT_LOOKBACK_1H_HOURS)
    parser.add_argument("--min-vol-24h", type=float, default=1_000_000.0)
    parser.add_argument("--max-min-notional", type=float, default=5.0)
    parser.add_argument("--max-symbols", type=int, default=None)
    args = parser.parse_args()

    settings = PaperS32ScannerSettings(
        state_dir=Path(args.state_dir),
        reports_dir=Path(args.reports_dir),
        lookback_1h_hours=args.lookback_1h_hours,
        min_volume_24h_usdt=args.min_vol_24h,
        max_effective_min_notional_usdt=args.max_min_notional,
        max_symbols_override=args.max_symbols,
    )
    status = run_paper_s32_scanner_cycle(settings=settings)
    print(json.dumps(status, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
