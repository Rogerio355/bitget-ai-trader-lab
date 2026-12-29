#!/usr/bin/env python3
"""CLI offline do Lote Empírico 16 — Varredura Sistemática LONG em LTF (30m)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch16_long_ltf import run_batch16_long_ltf_study


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    parser = argparse.ArgumentParser(
        description="Run Empirical Batch 16 offline LONG-only LTF (30m) scan."
    )
    parser.add_argument(
        "--cache-dir",
        required=True,
        help="Diretório com cache local do Lote 13 (candles/ e contracts/).",
    )
    parser.add_argument(
        "--output-dir",
        default="reports/lote_empirico_16_long_ltf",
        help="Diretório de saída dos relatórios CSV/JSON/README.",
    )
    parser.add_argument(
        "--max-workers",
        type=int,
        default=None,
        help="Número de workers paralelos para Fase 1 (padrão: até 4).",
    )
    parser.add_argument(
        "--top-k-phase2",
        type=int,
        default=12,
        help="Top K configs únicas da Fase 1 enviadas para Fase 2.",
    )
    parser.add_argument(
        "--checkpoint-dir",
        default=None,
        help="Opcional: diretório de checkpoints por (window, symbol).",
    )
    args = parser.parse_args()
    manifest = run_batch16_long_ltf_study(
        cache_dir=Path(args.cache_dir),
        output_dir=Path(args.output_dir),
        max_workers=args.max_workers,
        top_k_phase2=args.top_k_phase2,
        checkpoint_dir=Path(args.checkpoint_dir) if args.checkpoint_dir else None,
    )
    print(json.dumps(manifest["counts"], indent=2))


if __name__ == "__main__":
    main()
