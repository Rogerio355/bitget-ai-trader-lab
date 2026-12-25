"""CLI da Avaliação Final Única no Holdout de 20% (read-only; live trading disabled)."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research import HoldoutFinalSettings, run_holdout_final_evaluation


def _ms(date_str: str) -> int:
    dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=UTC)
    return int(dt.timestamp() * 1000)


def main() -> None:
    assert LIVE_TRADING_ENABLED is False, "Live trading must remain permanently disabled."
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2025-01-01", help="UTC date, inclusive (YYYY-MM-DD)")
    ap.add_argument("--end", default="2026-01-01", help="UTC date, exclusive (YYYY-MM-DD)")
    ap.add_argument("--output-dir", default="reports/holdout_final_lote_1")
    ap.add_argument("--cache-dir", default="data_cache")
    args = ap.parse_args()

    manifest = run_holdout_final_evaluation(
        HoldoutFinalSettings(
            start_ms=_ms(args.start),
            end_ms=_ms(args.end),
            output_dir=args.output_dir,
            cache_dir=args.cache_dir,
        )
    )
    print("HOLDOUT_FINAL_MANIFEST:", manifest)


if __name__ == "__main__":
    main()
