"""CLI da sonda de universo completo USDT-FUTURES da Bitget (Lote 4, read-only)."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research.batch4_universe_probe import (
    UniverseProbeSettings,
    run_full_universe_probe,
)


def main() -> None:
    assert LIVE_TRADING_ENABLED is False, "Live trading must remain permanently disabled."
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-vol", type=float, default=1_000_000.0)
    ap.add_argument("--max-min-notional", type=float, default=5.0)
    ap.add_argument("--output-dir", default="reports/lote_empirico_4_probe")
    args = ap.parse_args()

    now_ms = int(datetime.now(tz=UTC).timestamp() * 1000)
    funnel = run_full_universe_probe(
        UniverseProbeSettings(
            now_ms=now_ms,
            min_volume_24h_usdt=args.min_vol,
            max_effective_min_notional_usdt=args.max_min_notional,
            output_dir=args.output_dir,
        )
    )
    print("BATCH4_UNIVERSE_FUNNEL:", funnel)


if __name__ == "__main__":
    main()
