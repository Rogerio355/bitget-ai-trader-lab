"""CLI do fechamento do Lote 4: coleta em shards, Etapa A (calibração) e Etapa B (holdout 2026)."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from bitget_lab.research.batch4_validation_holdout import (
    Batch4ValHoldoutSettings,
    collect_batch4_validation_shard,
    run_batch4_validation_and_holdout,
)


def _parse_iso_ms(text: str) -> int:
    dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return int(dt.timestamp() * 1000)


def main() -> None:
    parser = argparse.ArgumentParser(description="Lote 4: Validação de Robustez + Holdout 2026")
    parser.add_argument("--step", choices=("collect-shard", "validate-holdout"), required=True)
    parser.add_argument("--shard-index", type=int, default=0)
    parser.add_argument("--num-shards", type=int, default=5)
    parser.add_argument("--start", default="2025-07-01")
    parser.add_argument("--end", default="2026-12-25")
    parser.add_argument(
        "--universe-csv", default="reports/lote_empirico_4_probe/eligible_universe_18m.csv"
    )
    parser.add_argument("--output-dir", default="reports/lote_4_validacao_holdout_2026")
    parser.add_argument("--cache-dir", default="data_cache")
    parser.add_argument("--mc-simulations", type=int, default=1000)
    args = parser.parse_args()

    settings = Batch4ValHoldoutSettings(
        start_ms=_parse_iso_ms(args.start),
        end_ms=_parse_iso_ms(args.end),
        universe_csv=Path(args.universe_csv),
        output_dir=Path(args.output_dir),
        cache_dir=Path(args.cache_dir),
        mc_simulations=args.mc_simulations,
    )

    if args.step == "collect-shard":
        summary = collect_batch4_validation_shard(
            shard_index=args.shard_index,
            num_shards=args.num_shards,
            settings=settings,
        )
        print(json.dumps(summary, indent=2))
    else:
        result = run_batch4_validation_and_holdout(settings=settings)
        print(json.dumps(result["manifest"], indent=2))


if __name__ == "__main__":
    main()
