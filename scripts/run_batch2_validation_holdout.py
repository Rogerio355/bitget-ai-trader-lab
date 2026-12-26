"""CLI do pipeline único Lote 2: Etapa A (calibração) -> Gate -> Etapa B (holdout 2026)."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch2_validation_holdout import (
    Batch2ValidationHoldoutSettings,
    run_batch2_validation_and_holdout,
)


def _ms(date_str: str) -> int:
    dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=UTC)
    return int(dt.timestamp() * 1000)


def main() -> None:
    assert LIVE_TRADING_ENABLED is False, "Live trading must remain permanently disabled."
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2024-01-01", help="UTC date, inclusive (YYYY-MM-DD)")
    ap.add_argument("--end", default="2026-12-25", help="UTC date, exclusive (YYYY-MM-DD)")
    ap.add_argument("--mc-sims", type=int, default=1000)
    ap.add_argument("--output-dir", default="reports/lote_2_validacao_holdout_2026")
    ap.add_argument("--cache-dir", default="data_cache")
    args = ap.parse_args()

    manifest = run_batch2_validation_and_holdout(
        Batch2ValidationHoldoutSettings(
            start_ms=_ms(args.start),
            end_ms=_ms(args.end),
            mc_simulations=args.mc_sims,
            output_dir=args.output_dir,
            cache_dir=args.cache_dir,
        )
    )
    print("BATCH2_VAL_HOLDOUT_MANIFEST:", manifest)


if __name__ == "__main__":
    main()
