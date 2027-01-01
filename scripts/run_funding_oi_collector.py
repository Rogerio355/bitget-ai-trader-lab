#!/usr/bin/env python3
"""CLI read-only do coletor contínuo de Funding Rate e Open Interest da Bitget."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.data.funding_oi_collector import (
    DEFAULT_DATA_DIR,
    DEFAULT_MIN_VOLUME_24H_USDT,
    CollectorSettings,
    collect_bitget_funding_oi_snapshot,
)


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    parser = argparse.ArgumentParser(
        description="Collect public Bitget funding rate and open interest snapshot (read-only)."
    )
    parser.add_argument(
        "--data-dir",
        default=str(DEFAULT_DATA_DIR),
        help="Diretório de persistência incremental particionada por mês UTC.",
    )
    parser.add_argument(
        "--min-volume-24h",
        type=float,
        default=DEFAULT_MIN_VOLUME_24H_USDT,
        help="Volume mínimo em USDT nas últimas 24h (padrão: 1000000).",
    )
    parser.add_argument(
        "--request-interval",
        type=float,
        default=0.15,
        help="Intervalo conservador entre requisições HTTP em segundos.",
    )
    parser.add_argument(
        "--max-symbols",
        type=int,
        default=None,
        help="Opcional: limitar quantidade de símbolos para smoke run.",
    )
    args = parser.parse_args()
    settings = CollectorSettings(
        data_dir=Path(args.data_dir),
        min_volume_24h_usdt=args.min_volume_24h,
        request_interval_seconds=args.request_interval,
        max_symbols_override=args.max_symbols,
    )
    status = collect_bitget_funding_oi_snapshot(settings=settings)
    print(json.dumps(status, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
