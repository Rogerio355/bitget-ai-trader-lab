"""CLI da sonda pública de altcoins voláteis para o Lote Empírico 3 (read-only)."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch3_altcoins_probe import (
    AltcoinProbeSettings,
    run_altcoin_universe_probe,
)


def main() -> None:
    assert LIVE_TRADING_ENABLED is False, "Live trading must remain permanently disabled."
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-vol", type=float, default=5_000_000.0)
    ap.add_argument("--max-vol", type=float, default=500_000_000.0)
    ap.add_argument("--top-k", type=int, default=30)
    ap.add_argument("--select-n", type=int, default=10)
    ap.add_argument("--output-dir", default="reports/lote_empirico_3_probe")
    args = ap.parse_args()

    now_ms = int(datetime.now(tz=UTC).timestamp() * 1000)
    summary = run_altcoin_universe_probe(
        AltcoinProbeSettings(
            now_ms=now_ms,
            min_volume_24h_usdt=args.min_vol,
            max_volume_24h_usdt=args.max_vol,
            preselect_top_k=args.top_k,
            target_selection_count=args.select_n,
            output_dir=args.output_dir,
        )
    )
    print("BATCH3_ALTCOIN_PROBE:", summary)


if __name__ == "__main__":
    main()
