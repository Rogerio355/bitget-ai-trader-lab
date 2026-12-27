"""CLI parametrizado do scanner multi-ativo em Paper Trading read-only (2H UTC fechado)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.paper.c43_scanner import (
    PAPER_2H_ARMS_BY_ID,
    Paper2HScannerSettings,
    run_paper_2h_scanner_cycle,
)


def main() -> None:
    assert LIVE_TRADING_ENABLED is False, "Live trading must remain permanently disabled."
    parser = argparse.ArgumentParser(
        description=(
            "Paper Trading Scanner Read-Only (2H + 4H_EMA200_CAUSAL, tie_breaker=volume_24h)"
        )
    )
    parser.add_argument(
        "--arm-id",
        required=True,
        choices=sorted(PAPER_2H_ARMS_BY_ID.keys()),
    )
    parser.add_argument("--state-dir", required=True)
    parser.add_argument("--reports-dir", required=True)
    parser.add_argument("--lookback-1h-hours", type=int, default=None)
    parser.add_argument("--min-vol-24h", type=float, default=1_000_000.0)
    parser.add_argument("--max-min-notional", type=float, default=5.0)
    parser.add_argument("--max-symbols", type=int, default=None)
    args = parser.parse_args()

    # S43 exige EMA(200) no próprio gráfico 2H -> warmup mínimo >= 200 barras 2H (600h = 300x2H)
    default_lookback_1h = 600 if args.arm_id == "S43_SHORT_ATR2R" else 96
    lookback_1h = (
        args.lookback_1h_hours if args.lookback_1h_hours is not None else default_lookback_1h
    )

    settings = Paper2HScannerSettings(
        state_dir=Path(args.state_dir),
        reports_dir=Path(args.reports_dir),
        arm_id=args.arm_id,
        lookback_1h_hours=lookback_1h,
        min_volume_24h_usdt=args.min_vol_24h,
        max_effective_min_notional_usdt=args.max_min_notional,
        max_symbols_override=args.max_symbols,
    )
    status = run_paper_2h_scanner_cycle(settings=settings)
    print(json.dumps(status, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
