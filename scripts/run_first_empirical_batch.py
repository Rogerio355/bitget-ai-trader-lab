"""Run the first empirical batch (public Bitget data only; read-only; live trading disabled)."""

from __future__ import annotations

import argparse
import os
from datetime import UTC, datetime

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research import FirstBatchSettings, run_first_empirical_batch


def _ms(date_str: str) -> int:
    dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=UTC)
    return int(dt.timestamp() * 1000)


def main() -> None:
    assert LIVE_TRADING_ENABLED is False, "Live trading must remain permanently disabled."
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2025-01-01", help="UTC date, inclusive (YYYY-MM-DD)")
    ap.add_argument("--end", default="2026-01-01", help="UTC date, exclusive (YYYY-MM-DD)")
    ap.add_argument("--output-dir", default="reports/first_empirical_batch")
    ap.add_argument("--cache-dir", default="data_cache")
    ap.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 1))
    args = ap.parse_args()
    manifest = run_first_empirical_batch(
        FirstBatchSettings(
            start_ms=_ms(args.start),
            end_ms=_ms(args.end),
            output_dir=args.output_dir,
            cache_dir=args.cache_dir,
            max_workers=args.workers,
        )
    )
    print("MANIFEST:", {k: v for k, v in manifest.items() if k != "cache_file_sha256"})


if __name__ == "__main__":
    main()
