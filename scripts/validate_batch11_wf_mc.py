"""Validação offline WF (4 folds) + Sensibilidade + Monte Carlo (1.000 sims) — Lote 11 (`2H`).

Reaproveita exclusivamente o cache local de 50 moedas (`merged_cache`), ZERO chamadas Bitget,
LIVE_TRADING_ENABLED = False, holdout 100% SELADO (`holdout_unlock_count == 0`).
Compara `fixed_2_0r` (baseline) contra `fixed_3_5r`, `fixed_4_0r` e `hybrid_p50_2_0r_be_trail`
em `C09_SHORT`, `S32_SHORT`, `S60_SHORT`, `C43_SHORT` e `S17_SHORT` (2 slots, 5x, `volume_24h`).
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import load_lab_config
from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.engine import EntrySignal, ExitSignal, OHLCVBar
from bitget_lab.metrics import (
    bootstrap_trade_drawdown,
    resolve_git_commit_sha,
    split_dataset_chronologically,
)
from bitget_lab.research.batch3_altcoins import _collect_symbol_series, _derive_batch3_profiles
from bitget_lab.research.batch4_market_wide import load_universe_symbols
from bitget_lab.research.batch6_new_templates import SPLIT_CONFIG_60_20_20
from bitget_lab.research.batch11_exits import (
    BATCH11_STRATEGIES,
    ExitModeSpec,
    StrategySpec,
    _compute_atr_filled,
    generate_base_signals,
    iso_utc,
    simulate_portfolio_exit_mode,
    write_csv,
)
from bitget_lab.risk import ContractSpec

TARGET_ARMS: tuple[str, ...] = (
    "C09_SHORT",
    "S32_SHORT",
    "S60_SHORT",
    "C43_SHORT",
    "S17_SHORT",
)
MAIN_MODES: tuple[ExitModeSpec, ...] = (
    ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R (baseline)", target_r_multiple=2.0),
    ExitModeSpec("fixed_3_5r", "2_extended_r", "Alvo estendido 3.5R", target_r_multiple=3.5),
    ExitModeSpec("fixed_4_0r", "2_extended_r", "Alvo estendido 4.0R", target_r_multiple=4.0),
    ExitModeSpec(
        "hybrid_p50_2_0r_be_trail",
        "4_hybrid",
        "Híbrido 50% 2.0R + BE + Trail 2.0x",
        target_r_multiple=None,
        partial_exit_r_multiple=2.0,
        partial_exit_fraction=0.5,
        move_stop_to_breakeven_on_partial=True,
        trailing_atr_multiplier=2.0,
    ),
)
NEIGHBOR_MODES: tuple[ExitModeSpec, ...] = (
    ExitModeSpec("sens_fixed_3_0r", "sens_r", "Fixo 3.0R", target_r_multiple=3.0),
    ExitModeSpec("sens_fixed_3_5r", "sens_r", "Fixo 3.5R", target_r_multiple=3.5),
    ExitModeSpec("sens_fixed_4_0r", "sens_r", "Fixo 4.0R", target_r_multiple=4.0),
    ExitModeSpec("sens_fixed_4_5r", "sens_r", "Fixo 4.5R", target_r_multiple=4.5),
    ExitModeSpec(
        "sens_hyb_p50_1_5r_t2_0",
        "sens_hybrid",
        "Híbrido 50% 1.5R + BE + Trail 2.0x",
        partial_exit_r_multiple=1.5,
        partial_exit_fraction=0.5,
        move_stop_to_breakeven_on_partial=True,
        trailing_atr_multiplier=2.0,
    ),
    ExitModeSpec(
        "sens_hyb_p50_2_0r_t1_5",
        "sens_hybrid",
        "Híbrido 50% 2.0R + BE + Trail 1.5x",
        partial_exit_r_multiple=2.0,
        partial_exit_fraction=0.5,
        move_stop_to_breakeven_on_partial=True,
        trailing_atr_multiplier=1.5,
    ),
    ExitModeSpec(
        "sens_hyb_p50_2_0r_t2_0",
        "sens_hybrid",
        "Híbrido 50% 2.0R + BE + Trail 2.0x",
        partial_exit_r_multiple=2.0,
        partial_exit_fraction=0.5,
        move_stop_to_breakeven_on_partial=True,
        trailing_atr_multiplier=2.0,
    ),
    ExitModeSpec(
        "sens_hyb_p50_2_0r_t2_5",
        "sens_hybrid",
        "Híbrido 50% 2.0R + BE + Trail 2.5x",
        partial_exit_r_multiple=2.0,
        partial_exit_fraction=0.5,
        move_stop_to_breakeven_on_partial=True,
        trailing_atr_multiplier=2.5,
    ),
    ExitModeSpec(
        "sens_hyb_p50_2_5r_t2_0",
        "sens_hybrid",
        "Híbrido 50% 2.5R + BE + Trail 2.0x",
        partial_exit_r_multiple=2.5,
        partial_exit_fraction=0.5,
        move_stop_to_breakeven_on_partial=True,
        trailing_atr_multiplier=2.0,
    ),
)

_CTX: dict[str, Any] = {}


def _ms(date_str: str) -> int:
    return int(datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=UTC).timestamp() * 1000)


def _init_worker(ctx: dict[str, Any]) -> None:
    _CTX.clear()
    _CTX.update(ctx)


def _slice_fold(
    assets_data: dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]],
    base_signals: dict[str, tuple[list[EntrySignal], list[ExitSignal]]],
    atr_by_sym: dict[str, list[float]],
    frac_s: float,
    frac_e: float,
) -> tuple[
    dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]],
    dict[str, tuple[list[EntrySignal], list[ExitSignal]]],
    dict[str, list[float]],
    str,
    str,
]:
    f_assets: dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]] = {}
    f_sigs: dict[str, tuple[list[EntrySignal], list[ExitSignal]]] = {}
    f_atr: dict[str, list[float]] = {}
    start_ts_list: list[int] = []
    end_ts_list: list[int] = []

    for sym, (contract, bars) in assets_data.items():
        n = len(bars)
        i0 = int(n * frac_s)
        i1 = int(n * frac_e)
        if i1 - i0 < 5:
            continue
        sub = bars[i0:i1]
        f_assets[sym] = (contract, sub)
        f_atr[sym] = atr_by_sym[sym][i0:i1]
        start_ts_list.append(sub[0].timestamp_ms)
        end_ts_list.append(sub[-1].close_timestamp_ms)
        raw_e, raw_x = base_signals[sym]
        sub_e = [
            EntrySignal(
                strategy_id=s.strategy_id,
                signal_bar_index=s.signal_bar_index - i0,
                side=s.side,
                order_type=s.order_type,
                trigger_price=s.trigger_price,
                invalidation_price=s.invalidation_price,
                expiry_bars=s.expiry_bars,
                stop_config=s.stop_config,
                exit_config=s.exit_config,
                structural_stop_level=s.structural_stop_level,
                explicit_stop_price=s.explicit_stop_price,
            )
            for s in raw_e
            if i0 <= s.signal_bar_index < i1
        ]
        sub_x = [
            ExitSignal(
                strategy_id=x.strategy_id,
                signal_bar_index=x.signal_bar_index - i0,
                side=x.side,
            )
            for x in raw_x
            if i0 <= x.signal_bar_index < i1
        ]
        f_sigs[sym] = (sub_e, sub_x)
    s_utc = iso_utc(min(start_ts_list)) if start_ts_list else ""
    e_utc = iso_utc(max(end_ts_list)) if end_ts_list else ""
    return f_assets, f_sigs, f_atr, s_utc, e_utc


def _run_strategy(
    strat: StrategySpec,
) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], float]:
    t0 = time.perf_counter()
    assets_data: dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]] = _CTX["assets_data"]
    macro_4h_by_sym: dict[str, tuple[OHLCVBar, ...]] = _CTX["macro_4h_by_sym"]
    atr_by_sym: dict[str, list[float]] = _CTX["atr_by_sym"]
    qvol_by_sym: dict[str, list[float]] = _CTX["qvol_by_sym"]
    profiles = (_CTX["p50"], _CTX["p20"])
    n_folds: int = _CTX["wf_folds"]
    mc_sims: int = _CTX["mc_sims"]

    base_signals: dict[str, tuple[list[EntrySignal], list[ExitSignal]]] = {}
    for sym, (_, cal_bars) in assets_data.items():
        base_signals[sym] = generate_base_signals(strat, cal_bars, macro_4h_by_sym[sym])

    # Pre-slices dos 4 folds OOS nos últimos 75% da calibração (padrão batch6)
    folds_data = []
    for fi in range(n_folds):
        fs = 0.25 + 0.75 * (fi / n_folds)
        fe = 0.25 + 0.75 * ((fi + 1) / n_folds)
        folds_data.append((fi + 1, *_slice_fold(assets_data, base_signals, atr_by_sym, fs, fe)))

    summary_rows: list[dict[str, Any]] = []
    wf_rows: list[dict[str, Any]] = []
    sens_rows: list[dict[str, Any]] = []

    for mode in MAIN_MODES:
        for prof in profiles:
            base = simulate_portfolio_exit_mode(
                assets_data=assets_data,
                base_signals_by_sym=base_signals,
                exit_mode=mode,
                timeframe="2H",
                profile=prof,
                exec_mode="taker_taker",
                tie_breaker="volume_24h",
                atr_by_sym=atr_by_sym,
                prefix_qvol_by_sym=qvol_by_sym,
                include_trade_pnls=True,
            )
            pnls = base.pop("closed_pnls", [])
            base.pop("closed_r_multiples", None)

            mc = bootstrap_trade_drawdown(
                pnls,
                initial_capital_usdt=prof.capital_usdt,
                n_simulations=mc_sims,
                mode="permutation",
                seed=42,
                max_acceptable_drawdown_pct=25.0,
            )

            fold_rets: list[float] = []
            fold_pfs: list[float] = []
            fold_pos = 0
            for fnum, fa, fsigs, fatr, s_utc, e_utc in folds_data:
                fm = simulate_portfolio_exit_mode(
                    assets_data=fa,
                    base_signals_by_sym=fsigs,
                    exit_mode=mode,
                    timeframe="2H",
                    profile=prof,
                    exec_mode="taker_taker",
                    tie_breaker="volume_24h",
                    atr_by_sym=fatr,
                )
                ret = float(fm["net_return_pct"])
                fold_rets.append(ret)
                if fm["profit_factor"] is not None:
                    fold_pfs.append(float(fm["profit_factor"]))
                if ret > 0.0:
                    fold_pos += 1
                wf_rows.append(
                    {
                        "arm_id": strat.arm_id,
                        "exit_mode": mode.mode_id,
                        "profile_id": prof.id,
                        "fold": fnum,
                        "fold_start_utc": s_utc,
                        "fold_end_utc": e_utc,
                        "trades_closed": fm["trades_closed"],
                        "win_rate_pct": fm["win_rate_pct"],
                        "net_return_pct": fm["net_return_pct"],
                        "profit_factor": fm["profit_factor"],
                        "expectancy_r": fm["expectancy_r"],
                        "max_drawdown_pct": fm["max_drawdown_pct"],
                        "liquidations": fm["liquidations"],
                        "stress_003_net_usdt": fm["stress_003_net_usdt"],
                    }
                )

            summary_rows.append(
                {
                    "arm_id": strat.arm_id,
                    "family": strat.family,
                    "exit_mode": mode.mode_id,
                    "profile_id": prof.id,
                    "trades_closed": base["trades_closed"],
                    "stat_flag_lt100_trades": base["trades_closed"] < 100,
                    "win_rate_pct": base["win_rate_pct"],
                    "net_return_pct": base["net_return_pct"],
                    "profit_factor": base["profit_factor"],
                    "expectancy_r": base["expectancy_r"],
                    "max_drawdown_pct": base["max_drawdown_pct"],
                    "liquidations": base["liquidations"],
                    "stress_001_net_usdt": base["stress_001_net_usdt"],
                    "stress_003_net_usdt": base["stress_003_net_usdt"],
                    "mfe_capture_pct": base["mfe_capture_pct"],
                    "wf_folds_positive": fold_pos,
                    "wf_folds_total": n_folds,
                    "wf_mean_ret_pct": round(statistics.mean(fold_rets), 2) if fold_rets else 0.0,
                    "wf_median_ret_pct": (
                        round(statistics.median(fold_rets), 2) if fold_rets else 0.0
                    ),
                    "wf_mean_pf": round(statistics.mean(fold_pfs), 4) if fold_pfs else None,
                    "mc_dd_p50_pct": round(mc.dd_pct_p50, 2),
                    "mc_dd_p95_pct": round(mc.dd_pct_p95, 2),
                    "mc_prob_dd_gt_25_pct": round(mc.breach_probability_pct, 2),
                    "mc_ruin_prob_pct": round(mc.ruin_probability_pct, 2),
                }
            )

    # Sensibilidade de parâmetros vizinhos em reference_50_5x
    p50 = _CTX["p50"]
    for nmode in NEIGHBOR_MODES:
        nm = simulate_portfolio_exit_mode(
            assets_data=assets_data,
            base_signals_by_sym=base_signals,
            exit_mode=nmode,
            timeframe="2H",
            profile=p50,
            exec_mode="taker_taker",
            tie_breaker="volume_24h",
            atr_by_sym=atr_by_sym,
            prefix_qvol_by_sym=qvol_by_sym,
        )
        sens_rows.append(
            {
                "arm_id": strat.arm_id,
                "neighbor_group": nmode.group,
                "neighbor_id": nmode.mode_id,
                "label": nmode.label,
                "profile_id": p50.id,
                "trades_closed": nm["trades_closed"],
                "win_rate_pct": nm["win_rate_pct"],
                "net_return_pct": nm["net_return_pct"],
                "profit_factor": nm["profit_factor"],
                "expectancy_r": nm["expectancy_r"],
                "max_drawdown_pct": nm["max_drawdown_pct"],
                "liquidations": nm["liquidations"],
                "stress_001_net_usdt": nm["stress_001_net_usdt"],
                "stress_003_net_usdt": nm["stress_003_net_usdt"],
            }
        )

    return strat.arm_id, summary_rows, wf_rows, sens_rows, time.perf_counter() - t0


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--cache-2h",
        default="/home/antigravity/.gemini/jetski/brain/v1/default/"
        "jetski_remote_agents_3p_devbox/a2b7371d-3bd7-43fa-bfa9-3b551221672b/"
        "scratch/merged_cache",
    )
    ap.add_argument(
        "--universe-csv", default="reports/lote_empirico_4_probe/eligible_universe_18m.csv"
    )
    ap.add_argument("--output-dir", default="reports/lote_empirico_11_wf_mc")
    ap.add_argument("--wf-folds", type=int, default=4)
    ap.add_argument("--mc-sims", type=int, default=1000)
    ap.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 2))
    args = ap.parse_args()

    t_start = time.perf_counter()
    cache = MarketDataCache(args.cache_2h)
    client = BitgetPublicClient(cache=cache)
    contracts = {c.symbol.upper(): c for c in client.fetch_contracts(use_cache=True)}
    symbols = load_universe_symbols(args.universe_csv)
    cfg = load_lab_config()
    p20, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))

    start_ms, end_ms = _ms("2025-07-01"), _ms("2026-12-25")
    assets_data: dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]] = {}
    macro_4h_by_sym: dict[str, tuple[OHLCVBar, ...]] = {}
    atr_by_sym: dict[str, list[float]] = {}
    qvol_by_sym: dict[str, list[float]] = {}
    cal_start = cal_end = ""
    all_untouched = True
    max_unlock = 0

    for sym in symbols:
        if sym not in contracts:
            continue
        series, _ = _collect_symbol_series(
            client=client, symbol=sym, start_ms=start_ms, end_ms=end_ms, timeframes=("2H",)
        )
        sp = split_dataset_chronologically(series["2H"], config=SPLIT_CONFIG_60_20_20)
        all_untouched = all_untouched and sp.holdout_is_untouched
        max_unlock = max(max_unlock, sp.holdout_unlock_count)
        if not sp.holdout_is_untouched or sp.holdout_unlock_count != 0:
            raise RuntimeError(f"Holdout seal violated for {sym}!")
        cal_bars = sp.calibration_bars
        cut = cal_bars[-1].close_timestamp_ms
        if not cal_start:
            cal_start = iso_utc(cal_bars[0].timestamp_ms)
            cal_end = iso_utc(cut)
        assets_data[sym] = (contracts[sym], cal_bars)
        macro_4h_by_sym[sym] = tuple(b for b in series["4H"] if b.close_timestamp_ms <= cut)
        atr_by_sym[sym] = _compute_atr_filled(cal_bars, contracts[sym].tick_size, 14)
        pq = [0.0] * (len(cal_bars) + 1)
        for idx_b, b in enumerate(cal_bars):
            pq[idx_b + 1] = pq[idx_b] + max(0.0, b.volume * b.close)
        qvol_by_sym[sym] = pq

    strats = [s for s in BATCH11_STRATEGIES if s.arm_id in TARGET_ARMS]
    ctx = {
        "assets_data": assets_data,
        "macro_4h_by_sym": macro_4h_by_sym,
        "atr_by_sym": atr_by_sym,
        "qvol_by_sym": qvol_by_sym,
        "p50": p50,
        "p20": p20,
        "wf_folds": args.wf_folds,
        "mc_sims": args.mc_sims,
    }
    print(f"Running WF({args.wf_folds})/Sens/MC({args.mc_sims}) on {len(assets_data)} coins, "
          f"{len(strats)} strategies...", flush=True)

    sum_map: dict[str, list[dict[str, Any]]] = {}
    wf_map: dict[str, list[dict[str, Any]]] = {}
    sens_map: dict[str, list[dict[str, Any]]] = {}
    with ProcessPoolExecutor(
        max_workers=args.workers, initializer=_init_worker, initargs=(ctx,)
    ) as pool:
        futs = [pool.submit(_run_strategy, s) for s in strats]
        for fut in as_completed(futs):
            aid, sr, wr, sn, el = fut.result()
            sum_map[aid] = sr
            wf_map[aid] = wr
            sens_map[aid] = sn
            print(f"Finished {aid} in {el:.1f}s", flush=True)

    summary_rows: list[dict[str, Any]] = []
    wf_rows: list[dict[str, Any]] = []
    sens_rows: list[dict[str, Any]] = []
    for aid in TARGET_ARMS:
        summary_rows.extend(sum_map[aid])
        wf_rows.extend(wf_map[aid])
        sens_rows.extend(sens_map[aid])

    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "summary_arms.csv", summary_rows)
    write_csv(out / "walk_forward_folds.csv", wf_rows)
    write_csv(out / "sensitivity_neighbors.csv", sens_rows)

    manifest = {
        "batch": "lote_empirico_11_wf_mc_2h",
        "git_commit_sha": resolve_git_commit_sha(),
        "generated_at_utc": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "all_holdouts_untouched": all_untouched,
        "holdout_unlock_count": max_unlock,
        "timeframe": "2H",
        "symbols_count": len(assets_data),
        "calibration_start_utc": cal_start,
        "calibration_end_utc": cal_end,
        "macro_filter": "4H_EMA200_CAUSAL",
        "tie_breaker": "volume_24h",
        "max_simultaneous_positions": 2,
        "leverage": 5.0,
        "exec_mode": "taker_taker",
        "wf_folds": args.wf_folds,
        "mc_simulations": args.mc_sims,
        "mc_mode": "permutation",
        "target_arms": list(TARGET_ARMS),
        "main_exit_modes": [m.mode_id for m in MAIN_MODES],
        "counts": {
            "summary_arms_rows": len(summary_rows),
            "walk_forward_folds_rows": len(wf_rows),
            "sensitivity_neighbors_rows": len(sens_rows),
        },
        "runtime_seconds": round(time.perf_counter() - t_start, 2),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Done in {manifest['runtime_seconds']}s! Exported to {out}", flush=True)


if __name__ == "__main__":
    main()
