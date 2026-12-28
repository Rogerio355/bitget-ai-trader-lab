"""Runner offline do Lote Empírico 11 — Estudo Controlado de Saídas (2H e 30m).

Reaproveita exclusivamente caches locais existentes (zero chamadas à API Bitget, zero API keys,
LIVE_TRADING_ENABLED = False, holdout 100% SELADO: untouched=True, unlock_count=0):
- 2H: 50 moedas de eligible_universe_18m.csv (2025-07-01..2026-12-25 UTC, cal 80% selado).
- 30m: 12 moedas líquidas do Lote 5 (2026-06-25..2026-12-25 UTC, cal 80% selado).
"""

from __future__ import annotations

import argparse
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import load_lab_config
from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.engine import OHLCVBar
from bitget_lab.metrics import resolve_git_commit_sha, split_dataset_chronologically
from bitget_lab.research.batch3_altcoins import _collect_symbol_series, _derive_batch3_profiles
from bitget_lab.research.batch4_market_wide import load_universe_symbols
from bitget_lab.research.batch5_maker_taker import BATCH5_TOP12_SYMBOLS, _collect_ltf_symbol
from bitget_lab.research.batch6_new_templates import SPLIT_CONFIG_60_20_20
from bitget_lab.research.batch11_exits import (
    BATCH11_EXIT_MODES,
    BATCH11_STRATEGIES,
    ExecMode,
    StrategySpec,
    TradeMetricSample,
    _compute_atr_filled,
    generate_base_signals,
    iso_utc,
    run_aggregate_symbol_exit_mode,
    simulate_portfolio_exit_mode,
    summarize_samples,
    write_csv,
)
from bitget_lab.risk import ContractSpec

_WORKER_CTX: dict[str, Any] = {}


def _ms(date_str: str) -> int:
    return int(datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=UTC).timestamp() * 1000)


def _init_worker(ctx: dict[str, Any]) -> None:
    _WORKER_CTX.clear()
    _WORKER_CTX.update(ctx)


def _run_one_strategy(
    strat: StrategySpec,
) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]], float]:
    t0 = time.perf_counter()
    ctx = _WORKER_CTX
    timeframe: str = ctx["timeframe"]
    exec_modes: tuple[ExecMode, ...] = ctx["exec_modes"]
    assets_data: dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]] = ctx["assets_data"]
    macro_4h_by_sym: dict[str, tuple[OHLCVBar, ...]] = ctx["macro_4h_by_sym"]
    atr_by_sym: dict[str, list[float]] = ctx["atr_by_sym"]
    qvol_by_sym: dict[str, list[float]] = ctx["qvol_by_sym"]
    prof_unc = ctx["prof_unc"]
    p50 = ctx["p50"]
    p20 = ctx["p20"]
    loaded_syms = sorted(assets_data)

    base_signals_by_sym: dict[str, tuple[list[Any], list[Any]]] = {}
    raw_signal_count = 0
    for sym in loaded_syms:
        _, cal_bars = assets_data[sym]
        entries, exits = generate_base_signals(strat, cal_bars, macro_4h_by_sym[sym])
        base_signals_by_sym[sym] = (entries, exits)
        raw_signal_count += len(entries)

    agg_rows: list[dict[str, Any]] = []
    port_rows: list[dict[str, Any]] = []

    for exit_mode in BATCH11_EXIT_MODES:
        samples_by_exec: dict[ExecMode, list[TradeMetricSample]] = {em: [] for em in exec_modes}
        pos_syms_by_exec: dict[ExecMode, int] = {em: 0 for em in exec_modes}
        sym_rets_by_exec: dict[ExecMode, list[float]] = {em: [] for em in exec_modes}

        for sym in loaded_syms:
            contract, cal_bars = assets_data[sym]
            base_entries, combined_exits = base_signals_by_sym[sym]
            res_map = run_aggregate_symbol_exit_mode(
                contract=contract,
                profile_unc=prof_unc,
                cal_bars=cal_bars,
                base_entries=base_entries,
                combined_exits=combined_exits,
                exit_mode=exit_mode,
                timeframe=timeframe,
                exec_modes=exec_modes,
                atr_series=atr_by_sym[sym],
            )
            for em in exec_modes:
                s_list = res_map[em]
                samples_by_exec[em].extend(s_list)
                sym_net = sum(x.net_pnl_usdt for x in s_list)
                sym_rets_by_exec[em].append(sym_net)
                if sym_net > 0.0:
                    pos_syms_by_exec[em] += 1

        for em in exec_modes:
            sm = summarize_samples(
                samples_by_exec[em],
                capital_basis_usdt=None,
                max_drawdown_pct=0.0,
            )
            n_syms = len(loaded_syms)
            mean_ret = (sum(sym_rets_by_exec[em]) / n_syms) if n_syms else 0.0
            pct_pos = (100.0 * pos_syms_by_exec[em] / n_syms) if n_syms else 0.0
            agg_rows.append(
                {
                    "timeframe": timeframe,
                    "symbols_count": n_syms,
                    "arm_id": strat.arm_id,
                    "strategy_id": strat.strategy_id,
                    "family": strat.family,
                    "exit_mode": exit_mode.mode_id,
                    "exit_group": exit_mode.group,
                    "exec_mode": em,
                    "entry_signals_total": raw_signal_count,
                    "pct_symbols_positive": round(pct_pos, 2),
                    "mean_symbol_net_usdt": round(mean_ret, 4),
                    **sm,
                }
            )

        for prof in (p50, p20):
            for em in exec_modes:
                pm = simulate_portfolio_exit_mode(
                    assets_data=assets_data,
                    base_signals_by_sym=base_signals_by_sym,
                    exit_mode=exit_mode,
                    timeframe=timeframe,
                    profile=prof,
                    exec_mode=em,
                    tie_breaker="volume_24h",
                    atr_by_sym=atr_by_sym,
                    prefix_qvol_by_sym=qvol_by_sym,
                )
                port_rows.append(
                    {
                        "timeframe": timeframe,
                        "symbols_count": len(loaded_syms),
                        "arm_id": strat.arm_id,
                        "strategy_id": strat.strategy_id,
                        "family": strat.family,
                        "exit_mode": exit_mode.mode_id,
                        "exit_group": exit_mode.group,
                        "entry_signals_total": raw_signal_count,
                        **pm,
                    }
                )

    return strat.arm_id, agg_rows, port_rows, time.perf_counter() - t0


def _run_timeframe_study(
    *,
    timeframe: str,
    cache_dir: Path,
    symbols: tuple[str, ...],
    start_str: str,
    end_str: str,
    exec_modes: tuple[ExecMode, ...],
    max_workers: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    cache = MarketDataCache(cache_dir)
    client = BitgetPublicClient(cache=cache)
    contracts = {c.symbol.upper(): c for c in client.fetch_contracts(use_cache=True)}
    cfg = load_lab_config()
    prof_unc = cfg.get_profile("research_unconstrained")
    p20, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))

    start_ms, end_ms = _ms(start_str), _ms(end_str)
    assets_data: dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]] = {}
    macro_4h_by_sym: dict[str, tuple[OHLCVBar, ...]] = {}
    atr_by_sym: dict[str, list[float]] = {}
    qvol_by_sym: dict[str, list[float]] = {}
    split_rows: list[dict[str, Any]] = []

    for sym in symbols:
        if sym not in contracts:
            continue
        contract = contracts[sym]
        if timeframe == "2H":
            series, _ = _collect_symbol_series(
                client=client,
                symbol=sym,
                start_ms=start_ms,
                end_ms=end_ms,
                timeframes=("2H",),
            )
            bars_all = series["2H"]
            bars_4h = series["4H"]
        else:
            series, _ = _collect_ltf_symbol(
                client=client,
                symbol=sym,
                start_ms=start_ms,
                end_ms=end_ms,
                timeframes=("30m",),
                macro_warmup_days=45,
            )
            bars_all = series["30m"]
            bars_4h = series["4H"]

        sp = split_dataset_chronologically(bars_all, config=SPLIT_CONFIG_60_20_20)
        if not sp.holdout_is_untouched or sp.holdout_unlock_count != 0:
            raise RuntimeError(f"Holdout seal violated for {sym} {timeframe}!")
        cal_bars = sp.calibration_bars
        cut = cal_bars[-1].close_timestamp_ms
        macro_4h = tuple(b for b in bars_4h if b.close_timestamp_ms <= cut)

        assets_data[sym] = (contract, cal_bars)
        macro_4h_by_sym[sym] = macro_4h
        atr_by_sym[sym] = _compute_atr_filled(cal_bars, contract.tick_size, 14)
        pq = [0.0] * (len(cal_bars) + 1)
        for idx_b, b in enumerate(cal_bars):
            pq[idx_b + 1] = pq[idx_b] + max(0.0, b.volume * b.close)
        qvol_by_sym[sym] = pq

        split_rows.append(
            {
                "timeframe": timeframe,
                "symbol": sym,
                "total_bars": len(bars_all),
                "calibration_bars": len(cal_bars),
                "holdout_bars": sp.holdout_bars_count,
                "calibration_start_utc": iso_utc(cal_bars[0].timestamp_ms),
                "calibration_end_utc": iso_utc(cal_bars[-1].close_timestamp_ms),
                "holdout_start_utc": iso_utc(sp.holdout_start_timestamp_ms),
                "holdout_is_untouched": sp.holdout_is_untouched,
                "holdout_unlock_count": sp.holdout_unlock_count,
            }
        )

    loaded_syms = sorted(assets_data)
    ctx = {
        "timeframe": timeframe,
        "exec_modes": exec_modes,
        "assets_data": assets_data,
        "macro_4h_by_sym": macro_4h_by_sym,
        "atr_by_sym": atr_by_sym,
        "qvol_by_sym": qvol_by_sym,
        "prof_unc": prof_unc,
        "p50": p50,
        "p20": p20,
    }
    print(f"[{timeframe}] Loaded {len(loaded_syms)} symbols. Running with {max_workers} workers...",
          flush=True)

    agg_by_arm: dict[str, list[dict[str, Any]]] = {}
    port_by_arm: dict[str, list[dict[str, Any]]] = {}

    with ProcessPoolExecutor(
        max_workers=max_workers, initializer=_init_worker, initargs=(ctx,)
    ) as pool:
        futs = [pool.submit(_run_one_strategy, strat) for strat in BATCH11_STRATEGIES]
        for fut in as_completed(futs):
            arm_id, a_rows, p_rows, elapsed = fut.result()
            agg_by_arm[arm_id] = a_rows
            port_by_arm[arm_id] = p_rows
            print(f"[{timeframe}] Finished {arm_id} in {elapsed:.1f}s", flush=True)

    # Ordem determinística das estratégias
    agg_rows: list[dict[str, Any]] = []
    port_rows: list[dict[str, Any]] = []
    for strat in BATCH11_STRATEGIES:
        agg_rows.extend(agg_by_arm[strat.arm_id])
        port_rows.extend(port_by_arm[strat.arm_id])

    meta = {
        "timeframe": timeframe,
        "cache_dir": str(cache_dir),
        "symbols_count": len(loaded_syms),
        "symbols": loaded_syms,
        "window_start": start_str,
        "window_end": end_str,
        "exec_modes": list(exec_modes),
        "calibration_start_utc": split_rows[0]["calibration_start_utc"] if split_rows else "",
        "calibration_end_utc": split_rows[0]["calibration_end_utc"] if split_rows else "",
        "holdout_start_utc": split_rows[0]["holdout_start_utc"] if split_rows else "",
        "all_holdouts_untouched": all(r["holdout_is_untouched"] for r in split_rows),
        "max_holdout_unlock_count": max((r["holdout_unlock_count"] for r in split_rows), default=0),
    }
    return agg_rows, port_rows, split_rows, meta


def _build_delta_summary(
    port_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    base_idx: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for r in port_rows:
        if r["exit_mode"] == "fixed_2_0r":
            key = (r["timeframe"], r["arm_id"], r["profile_id"], r["exec_mode"])
            base_idx[key] = r
    summary: list[dict[str, Any]] = []
    for r in port_rows:
        key = (r["timeframe"], r["arm_id"], r["profile_id"], r["exec_mode"])
        b = base_idx.get(key)
        d_ret = round(r["net_return_pct"] - b["net_return_pct"], 2) if b else 0.0
        d_er = round(r["expectancy_r"] - b["expectancy_r"], 4) if b else 0.0
        d_dd = round(r["max_drawdown_pct"] - b["max_drawdown_pct"], 2) if b else 0.0
        d_st03 = round(r["stress_003_net_usdt"] - b["stress_003_net_usdt"], 4) if b else 0.0
        summary.append(
            {
                "timeframe": r["timeframe"],
                "arm_id": r["arm_id"],
                "profile_id": r["profile_id"],
                "exec_mode": r["exec_mode"],
                "exit_mode": r["exit_mode"],
                "trades_closed": r["trades_closed"],
                "win_rate_pct": r["win_rate_pct"],
                "net_return_pct": r["net_return_pct"],
                "delta_net_ret_pct_vs_2r": d_ret,
                "profit_factor": r["profit_factor"],
                "expectancy_r": r["expectancy_r"],
                "delta_exp_r_vs_2r": d_er,
                "max_drawdown_pct": r["max_drawdown_pct"],
                "delta_dd_pct_vs_2r": d_dd,
                "liquidations": r["liquidations"],
                "mfe_capture_pct": r["mfe_capture_pct"],
                "mean_mfe_r": r["mean_mfe_r"],
                "mean_mae_r": r["mean_mae_r"],
                "stress_001_net_usdt": r["stress_001_net_usdt"],
                "stress_003_net_usdt": r["stress_003_net_usdt"],
                "delta_st03_vs_2r": d_st03,
            }
        )
    return summary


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
        "--cache-30m",
        default="/home/antigravity/.gemini/jetski/brain/v1/default/"
        "jetski_remote_agents_3p_devbox/a2b7371d-3bd7-43fa-bfa9-3b551221672b/"
        "scratch/batch5_merged_cache",
    )
    ap.add_argument(
        "--universe-2h-csv", default="reports/lote_empirico_4_probe/eligible_universe_18m.csv"
    )
    ap.add_argument("--output-dir", default="reports/lote_empirico_11_saidas")
    ap.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 2))
    args = ap.parse_args()

    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    syms_2h = load_universe_symbols(args.universe_2h_csv)
    t_start = time.perf_counter()

    print(f"[2H] Running 6 strategies x 7 exit modes across {len(syms_2h)} coins...", flush=True)
    agg_2h, port_2h, splits_2h, meta_2h = _run_timeframe_study(
        timeframe="2H",
        cache_dir=Path(args.cache_2h),
        symbols=syms_2h,
        start_str="2025-07-01",
        end_str="2026-12-25",
        exec_modes=("taker_taker",),
        max_workers=args.workers,
    )

    print(
        f"[30m] Running 6 strategies x 7 exit modes x 2 exec modes across "
        f"{len(BATCH5_TOP12_SYMBOLS)} coins...",
        flush=True,
    )
    agg_30m, port_30m, splits_30m, meta_30m = _run_timeframe_study(
        timeframe="30m",
        cache_dir=Path(args.cache_30m),
        symbols=BATCH5_TOP12_SYMBOLS,
        start_str="2026-06-25",
        end_str="2026-12-25",
        exec_modes=("taker_taker", "maker_taker"),
        max_workers=args.workers,
    )

    delta_summary = _build_delta_summary([*port_2h, *port_30m])
    write_csv(out / "aggregate_2h.csv", agg_2h)
    write_csv(out / "aggregate_30m.csv", agg_30m)
    write_csv(out / "portfolio_2h.csv", port_2h)
    write_csv(out / "portfolio_30m.csv", port_30m)
    write_csv(out / "exit_comparison_summary.csv", delta_summary)
    write_csv(out / "split_audit.csv", [*splits_2h, *splits_30m])

    manifest = {
        "batch": "lote_empirico_11_estudo_saidas_2h_30m",
        "git_commit_sha": resolve_git_commit_sha(),
        "generated_at_utc": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "holdout_unlock_count": max(
            meta_2h["max_holdout_unlock_count"], meta_30m["max_holdout_unlock_count"]
        ),
        "all_holdouts_untouched": (
            meta_2h["all_holdouts_untouched"] and meta_30m["all_holdouts_untouched"]
        ),
        "macro_filter": "4H_EMA200_CAUSAL",
        "tie_breaker": "volume_24h",
        "max_simultaneous_positions": 2,
        "strategies": [
            {"arm_id": s.arm_id, "strategy_id": s.strategy_id, "family": s.family}
            for s in BATCH11_STRATEGIES
        ],
        "exit_modes": [
            {
                "mode_id": m.mode_id,
                "group": m.group,
                "label": m.label,
                "target_r_multiple": m.target_r_multiple,
                "partial_exit_r_multiple": m.partial_exit_r_multiple,
                "partial_exit_fraction": m.partial_exit_fraction,
                "trailing_atr_multiplier": m.trailing_atr_multiplier,
                "use_signal_exit": m.use_signal_exit,
                "use_time_stop": m.use_time_stop,
            }
            for m in BATCH11_EXIT_MODES
        ],
        "cost_model": {
            "taker_taker": {
                "entry_fee": 0.0006,
                "exit_fee": 0.0006,
                "one_way_slip_bps": 3.0,
            },
            "maker_taker": {
                "entry_fee": 0.0002,
                "entry_slip_bps": 0.0,
                "exit_fee_all_exits_including_stop": 0.0006,
                "exit_slip_bps": 3.0,
            },
        },
        "timeframes": {"2H": meta_2h, "30m": meta_30m},
        "scope_note": (
            "2H reutiliza cache completo de 50 moedas (eligible_universe_18m.csv, 18m). "
            "30m reutiliza cache existente do Lote 5 (12 moedas líquidas, 6m, Run 51977098324), "
            "sem chamadas novas à API da Bitget e com todos os holdouts 100% selados."
        ),
        "counts": {
            "aggregate_2h_rows": len(agg_2h),
            "aggregate_30m_rows": len(agg_30m),
            "portfolio_2h_rows": len(port_2h),
            "portfolio_30m_rows": len(port_30m),
            "split_audit_rows": len(splits_2h) + len(splits_30m),
        },
        "runtime_seconds": round(time.perf_counter() - t_start, 2),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Done in {manifest['runtime_seconds']}s! Reports exported to {out}", flush=True)


if __name__ == "__main__":
    main()
