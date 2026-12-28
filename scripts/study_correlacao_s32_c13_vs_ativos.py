"""Estudo rápido offline: S32_SHORT_ATR2R e C13_SHORT_2R vs 4 braços ativos (SHORT 2H).

Reaproveita exclusivamente o cache local de 50 moedas (Run 52090848995) sem acessar a rede
e mantendo o holdout final do Lote 7 100% SELADO (untouched=True, unlock_count=0).

Avalia na calibração (80%, 2025-07-01..~2026-09-07, 2 slots, 4H_EMA200_CAUSAL, volume_24h):
- Desempenho isolado (ref_20_5x e ref_50_5x, ambos com máx. 2 posições simultâneas):
  S32_SHORT_ATR2R, C13_SHORT_2R, C43_SHORT_2R, C09_SHORT_2R, S43_SHORT_ATR2R, S60_SHORT_ATR2R.
- Sobreposição de sinais (Jaccard, mesmo candle 2H + moeda).
- Correlação diária de PnL realizado (Pearson) entre todos os pares envolvendo S32 e C13.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import load_lab_config
from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.indicators import atr
from bitget_lab.metrics import split_dataset_chronologically
from bitget_lab.paper.c43_scanner import PAPER_2H_ARMS_BY_ID
from bitget_lab.research.batch3_altcoins import _collect_symbol_series, _derive_batch3_profiles
from bitget_lab.research.batch4_market_wide import (
    FixedStrategyArm,
    _generate_filtered_signals,
    load_universe_symbols,
)
from bitget_lab.research.batch6_new_templates import SPLIT_CONFIG_60_20_20
from bitget_lab.research.batch8_short_2h import BATCH8_STRATEGIES
from bitget_lab.research.batch9_10_short_2h import BATCH9_10_STRATEGIES
from bitget_lab.risk import ContractSpec
from scripts.study_combined_c43_c09_s43_s60 import _simulate_mode
from scripts.study_combined_short_2h_portfolio import _pearson, _write_csv

STUDY_ARMS: tuple[str, ...] = (
    "S32_SHORT_ATR2R",
    "C13_SHORT_2R",
    "C43_SHORT_2R",
    "C09_SHORT_2R",
    "S43_SHORT_ATR2R",
    "S60_SHORT_ATR2R",
)
_SHORT_NAME: dict[str, str] = {
    "S32_SHORT_ATR2R": "S32",
    "C13_SHORT_2R": "C13",
    "C43_SHORT_2R": "C43",
    "C09_SHORT_2R": "C09",
    "S43_SHORT_ATR2R": "S43",
    "S60_SHORT_ATR2R": "S60",
}
_ARM_FAMILY: dict[str, str] = {
    "S32_SHORT_ATR2R": "MA_TRIPLE",
    "C13_SHORT_2R": "CANDLES",
    "C43_SHORT_2R": "CANDLES",
    "C09_SHORT_2R": "CANDLES",
    "S43_SHORT_ATR2R": "OSCILLATOR",
    "S60_SHORT_ATR2R": "ICHIMOKU",
}
_DAY_MS = 86_400_000


def _ms(date_str: str) -> int:
    return int(datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=UTC).timestamp() * 1000)


def main() -> None:
    assert LIVE_TRADING_ENABLED is False, "Live trading must remain permanently disabled."
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--cache-dir",
        default="/home/antigravity/.gemini/jetski/brain/v1/default/"
        "jetski_remote_agents_3p_devbox/a2b7371d-3bd7-43fa-bfa9-3b551221672b/"
        "scratch/merged_cache",
    )
    ap.add_argument(
        "--universe-csv", default="reports/lote_empirico_4_probe/eligible_universe_18m.csv"
    )
    ap.add_argument("--output-dir", default="reports/estudo_correlacao_s32_c13_vs_ativos")
    ap.add_argument("--start", default="2025-07-01")
    ap.add_argument("--end", default="2026-12-25")
    args = ap.parse_args()

    cache = MarketDataCache(args.cache_dir)
    client = BitgetPublicClient(cache=cache)
    symbols = load_universe_symbols(args.universe_csv)
    contracts = {c.symbol.upper(): c for c in client.fetch_contracts(use_cache=True)}

    arms_map: dict[str, FixedStrategyArm] = dict(PAPER_2H_ARMS_BY_ID)
    for a in (*BATCH8_STRATEGIES, *BATCH9_10_STRATEGIES):
        if a.arm_id in STUDY_ARMS:
            arms_map[a.arm_id] = a

    start_ms, end_ms = _ms(args.start), _ms(args.end)
    assets_data: dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]] = {}
    signals_by_arm_sym: dict[str, dict[str, list[EntrySignal]]] = {a: {} for a in STUDY_ARMS}
    atr_by_sym: dict[str, list[float]] = {}
    prefix_qvol_by_sym: dict[str, list[float]] = {}
    bars_by_ts_sym: dict[int, dict[str, OHLCVBar]] = {}
    all_ts_set: set[int] = set()

    for sym in symbols:
        if sym not in contracts:
            continue
        series, _ = _collect_symbol_series(
            client=client,
            symbol=sym,
            start_ms=start_ms,
            end_ms=end_ms,
            timeframes=("2H",),
        )
        sp = split_dataset_chronologically(series["2H"], config=SPLIT_CONFIG_60_20_20)
        if not sp.holdout_is_untouched or sp.holdout_unlock_count != 0:
            raise RuntimeError(f"Holdout seal violated for {sym}")
        cb = sp.calibration_bars
        cut = cb[-1].close_timestamp_ms
        macro_4h = tuple(b for b in series["4H"] if b.close_timestamp_ms <= cut)
        assets_data[sym] = (contracts[sym], cb)
        atr_by_sym[sym] = atr(
            [b.high for b in cb], [b.low for b in cb], [b.close for b in cb], 14
        )
        pq = [0.0]
        for b in cb:
            pq.append(pq[-1] + max(0.0, b.volume * b.close))
            bars_by_ts_sym.setdefault(b.timestamp_ms, {})[sym] = b
            all_ts_set.add(b.timestamp_ms)
        prefix_qvol_by_sym[sym] = pq
        for aid in STUDY_ARMS:
            entries, _ = _generate_filtered_signals(arms_map[aid], cb, macro_4h)
            signals_by_arm_sym[aid][sym] = entries

    all_timestamps = sorted(all_ts_set)
    all_days = sorted({ts // _DAY_MS for ts in all_timestamps})

    # Sobreposição de sinais (mesmo candle 2H + moeda)
    pair_sets: dict[str, set[tuple[int, str]]] = {}
    for aid in STUDY_ARMS:
        s: set[tuple[int, str]] = set()
        for sym, (_, cb) in assets_data.items():
            for sig in signals_by_arm_sym[aid][sym]:
                if sig.signal_bar_index + 1 < len(cb):
                    s.add((cb[sig.signal_bar_index + 1].timestamp_ms, sym))
        pair_sets[aid] = s

    overlap_rows: list[dict[str, Any]] = []
    for i, a in enumerate(STUDY_ARMS):
        for b in STUDY_ARMS[i + 1 :]:
            sa, sb = pair_sets[a], pair_sets[b]
            inter = len(sa & sb)
            union = len(sa | sb)
            overlap_rows.append(
                {
                    "arm_a": _SHORT_NAME[a],
                    "arm_b": _SHORT_NAME[b],
                    "signals_a": len(sa),
                    "signals_b": len(sb),
                    "shared_bar_symbol": inter,
                    "jaccard_pct": round(100.0 * inter / max(1, union), 2),
                    "overlap_of_smaller_pct": round(
                        100.0 * inter / max(1, min(len(sa), len(sb))), 2
                    ),
                }
            )

    prof_ref = load_lab_config().get_profile("reference_baseline")
    p20, p50 = _derive_batch3_profiles(prof_ref)

    comparison_rows: list[dict[str, Any]] = []
    corr_rows: list[dict[str, Any]] = []

    for prof in (p20, p50):
        iso_daily: dict[str, dict[int, float]] = {}
        for aid in STUDY_ARMS:
            row, dpnl = _simulate_mode(
                label=f"isolated_{_SHORT_NAME[aid]}",
                profile=prof,
                active_arms=(aid,),
                arm_priority={aid: 0},
                arm_family={aid: _ARM_FAMILY[aid]},
                family_caps=None,
                assets_data=assets_data,
                arms_map=arms_map,
                signals_by_arm_sym=signals_by_arm_sym,
                atr_by_sym=atr_by_sym,
                prefix_qvol_by_sym=prefix_qvol_by_sym,
                bars_by_ts_sym=bars_by_ts_sym,
                all_timestamps=all_timestamps,
            )
            compact = {
                "profile_id": row["profile_id"],
                "arm_id": aid,
                "family": _ARM_FAMILY[aid],
                "trades_closed": row["trades_closed"],
                "unique_symbols": row["unique_symbols"],
                "win_rate_pct": row["win_rate_pct"],
                "net_return_pct": row["net_return_pct"],
                "profit_factor": row["profit_factor"],
                "expectancy_r": row["expectancy_r"],
                "max_drawdown_pct": row["max_drawdown_pct"],
                "liquidations": row["liquidations"],
                "stress_001_net_usdt": row["stress_001_net_usdt"],
                "stress_003_net_usdt": row["stress_003_net_usdt"],
                "rej_maxP": row["rej_maxP"],
                "rej_minQ": row["rej_minQ"],
                "rej_minN": row["rej_minN"],
                "rej_liqS": row["rej_liqS"],
            }
            comparison_rows.append(compact)
            iso_daily[aid] = dpnl

        for i, a in enumerate(STUDY_ARMS):
            for b in STUDY_ARMS[i + 1 :]:
                xa = [iso_daily[a].get(d, 0.0) for d in all_days]
                xb = [iso_daily[b].get(d, 0.0) for d in all_days]
                corr_rows.append(
                    {
                        "profile_id": prof.id,
                        "arm_a": _SHORT_NAME[a],
                        "arm_b": _SHORT_NAME[b],
                        "days_observed": len(all_days),
                        "daily_pnl_pearson": round(_pearson(xa, xb), 4),
                    }
                )

    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in (
        ("isolated_comparison", comparison_rows),
        ("signal_overlap", overlap_rows),
        ("daily_pnl_correlation", corr_rows),
    ):
        _write_csv(out / f"{name}.csv", rows)
        (out / f"{name}.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")

    manifest = {
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "holdout_final_unlocked": False,
        "holdout_unlock_count": 0,
        "source_cache_run_id": 52090848995,
        "symbols_count": len(assets_data),
        "arms": list(STUDY_ARMS),
        "slots_per_profile": 2,
        "timeframe": "2H",
        "macro_regime_filter": "4H_EMA200_CAUSAL",
        "tie_breaker": "volume_24h",
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
    )
    print("STUDY_DONE", json.dumps(manifest))


if __name__ == "__main__":
    main()
