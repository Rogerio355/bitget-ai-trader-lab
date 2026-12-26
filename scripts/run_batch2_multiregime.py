"""CLI do Lote Empírico 2: sonda de retenção da API ou execução completa (read-only)."""

from __future__ import annotations

import argparse
import os
from datetime import UTC, datetime

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch2_multiregime import (
    Batch2Settings,
    probe_bitget_api_retention,
    run_empirical_batch_2,
)


def _ms(date_str: str) -> int:
    dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=UTC)
    return int(dt.timestamp() * 1000)


def main() -> None:
    assert LIVE_TRADING_ENABLED is False, "Live trading must remain permanently disabled."
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("probe_only", "full_batch"), default="probe_only")
    ap.add_argument("--start", default="2024-01-01", help="UTC date, inclusive (YYYY-MM-DD)")
    ap.add_argument("--end", default="2026-12-25", help="UTC date, exclusive (YYYY-MM-DD)")
    ap.add_argument("--timeframes", default="1H,4H", help="Comma-separated TFs (ex: 1H,4H)")
    ap.add_argument("--min-trades", type=int, default=60)
    ap.add_argument("--output-dir", default="reports/lote_empirico_2")
    ap.add_argument("--cache-dir", default="data_cache")
    ap.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 1))
    args = ap.parse_args()

    tfs = tuple(x.strip() for x in args.timeframes.split(",") if x.strip())
    all_mtf = (("15m", "1H"), ("1H", "4H"))
    mtf_pairs = tuple(p for p in all_mtf if p[0] in tfs and p[1] in tfs)

    if args.mode == "probe_only":
        summary = probe_bitget_api_retention(
            start_ms=_ms(args.start),
            end_ms=_ms(args.end),
            timeframes=tfs,
            output_dir=args.output_dir,
        )
        print("BATCH2_PROBE_SUMMARY:", summary)
    else:
        manifest = run_empirical_batch_2(
            Batch2Settings(
                start_ms=_ms(args.start),
                end_ms=_ms(args.end),
                timeframes=tfs,
                mtf_pairs=mtf_pairs,
                min_trades_calibration=args.min_trades,
                output_dir=args.output_dir,
                cache_dir=args.cache_dir,
                max_workers=args.workers,
            )
        )
        print("BATCH2_MANIFEST:", manifest)


if __name__ == "__main__":
    main()
