"""CLI do Lote Empírico 3 (matriz paralela por símbolo + agregação Fase B de stops)."""

from __future__ import annotations

import argparse
import os
from datetime import UTC, datetime

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch3_altcoins import (
    BATCH3_SYMBOLS,
    Batch3Settings,
    run_batch3_aggregate_phase_b,
    run_batch3_symbol_phase_a,
)


def _ms(date_str: str) -> int:
    dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=UTC)
    return int(dt.timestamp() * 1000)


def main() -> None:
    assert LIVE_TRADING_ENABLED is False, "Live trading must remain permanently disabled."
    ap = argparse.ArgumentParser()
    ap.add_argument("--step", choices=("phase_a_symbol", "aggregate_phase_b"), required=True)
    ap.add_argument("--symbol", default="", help="Required when --step phase_a_symbol")
    ap.add_argument("--start", default="2025-01-01")
    ap.add_argument("--end", default="2026-12-25")
    ap.add_argument("--min-trades", type=int, default=50)
    ap.add_argument("--top-n", type=int, default=15)
    ap.add_argument("--output-dir", default="reports/lote_empirico_3")
    ap.add_argument("--cache-dir", default="data_cache")
    ap.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 1))
    args = ap.parse_args()

    settings = Batch3Settings(
        start_ms=_ms(args.start),
        end_ms=_ms(args.end),
        symbols=BATCH3_SYMBOLS,
        min_trades_calibration=args.min_trades,
        top_n_phase_b=args.top_n,
        output_dir=args.output_dir,
        cache_dir=args.cache_dir,
        max_workers=args.workers,
    )
    if args.step == "phase_a_symbol":
        if not args.symbol:
            raise SystemExit("--symbol is required for phase_a_symbol")
        res = run_batch3_symbol_phase_a(symbol=args.symbol.upper(), settings=settings)
        print(f"BATCH3_PHASE_A_DONE {args.symbol.upper()} rows={len(res['phase_a_rows'])}")
    else:
        manifest = run_batch3_aggregate_phase_b(settings=settings)
        print("BATCH3_MANIFEST:", manifest)


if __name__ == "__main__":
    main()
