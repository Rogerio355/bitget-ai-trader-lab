"""CLI da rodada de validação de robustez do Lote 1 (read-only; live trading disabled)."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.research import RobustnessSettings, run_robustness_validation


def _ms(date_str: str) -> int:
    dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=UTC)
    return int(dt.timestamp() * 1000)


def main() -> None:
    assert LIVE_TRADING_ENABLED is False, "Live trading must remain permanently disabled."
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2025-01-01", help="UTC date, inclusive (YYYY-MM-DD)")
    ap.add_argument("--end", default="2026-01-01", help="UTC date, exclusive (YYYY-MM-DD)")
    ap.add_argument("--probe-days", type=int, default=90)
    ap.add_argument("--mc-sims", type=int, default=1000)
    ap.add_argument("--output-dir", default="reports/validacao_lote_1")
    ap.add_argument("--cache-dir", default="data_cache")
    args = ap.parse_args()

    now_ms = int(datetime.now(tz=UTC).timestamp() * 1000)
    manifest = run_robustness_validation(
        RobustnessSettings(
            start_ms=_ms(args.start),
            end_ms=_ms(args.end),
            probe_now_ms=now_ms,
            probe_days=args.probe_days,
            mc_simulations=args.mc_sims,
            output_dir=args.output_dir,
            cache_dir=args.cache_dir,
        )
    )
    print("ROBUSTNESS_MANIFEST:", manifest)


if __name__ == "__main__":
    main()
