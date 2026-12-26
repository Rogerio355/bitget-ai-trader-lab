"""Fechamento do Lote 5: Validação de Robustez (Etapa A) + Holdout Final Uso Único (Etapa B).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; somente endpoints públicos read-only (zero API keys).
- Isolamento absoluto do bitget-ai-trader e do workflow de paper trading C43_SHORT_2R | 2H.
- Os 4 destaques de 30m (com filtro causal 4H_EMA200_CAUSAL e tie_breaker = "volume_24h"):
  * C43_SHORT_2R | 30m
  * S22_SHORT_ATR2R | 30m
  * S59_LONG_ATR2R | 30m
  * C34_LONG_2R | 30m
- Execução realista primária `maker_taker` comparada com `maker_maker` (e `taker_taker` como
  referência de delta na Etapa B).
- Etapa A roda estritamente na calibração (80%), mantendo o holdout final 100% SELADO:
  * Walk-forward causal (4 janelas OOS nos últimos 75% da calibração).
  * Sensibilidade de parâmetros vizinhos (`target_r_multiple = 1.5 / 2.0 / 2.5`).
  * Monte Carlo de drawdown (1.000 simulações, permutation bootstrap).
  * Avaliado no agregado das 12 moedas e na carteira (reference_20_5x e reference_50_5x, máx. 2).
- Etapa B desbloqueia o holdout final (~37 dias: 2026-11-18 a 2026-12-25 UTC) UMA ÚNICA VEZ
  via `unlock_holdout_for_final_test()` (`holdout_unlock_count == 1`), com funding rate real
  da Bitget e estresse conservador de 0,01% e 0,03%/8h.
"""

from __future__ import annotations

import csv
import json
import statistics
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import AccountProfile, load_lab_config
from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.engine import (
    EntrySignal,
    ExecutionConfig,
    FundingEvent,
    OHLCVBar,
    SimulatedExecutionEngine,
)
from bitget_lab.metrics import (
    bootstrap_trade_drawdown,
    compute_parameters_hash,
    resolve_git_commit_sha,
    split_dataset_chronologically,
)
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch4_market_wide import FixedStrategyArm
from bitget_lab.research.batch5_maker_taker import (
    BATCH5_FIXED_ARMS,
    BATCH5_TOP12_SYMBOLS,
    TAKER_FEE,
    ExecutionMode,
    _collect_ltf_symbol,
    _generate_batch5_signals,
    _reprice_closed_positions_for_mode,
    simulate_batch5_portfolio,
)
from bitget_lab.research.robustness_batch1 import EIGHT_HOURS_MS
from bitget_lab.risk import ContractSpec, CostModelConfig

DATA_SOURCE = "bitget_public_v2_real_top12_30m_batch5_val_holdout"
FUNDING_LOOKBACK_DAYS = 55  # Cobre 100% do holdout final (~37 dias: 2026-11-18..2026-12-25 UTC)
STAGE_A_MODES: tuple[ExecutionMode, ...] = ("maker_taker", "maker_maker")
STAGE_B_MODES: tuple[ExecutionMode, ...] = ("taker_taker", "maker_taker", "maker_maker")

_ARMS_BY_ID: dict[str, FixedStrategyArm] = {a.arm_id: a for a in BATCH5_FIXED_ARMS}
BATCH5_HIGHLIGHTS: tuple[tuple[FixedStrategyArm, str], ...] = (
    (_ARMS_BY_ID["C43_SHORT_2R"], "30m"),
    (_ARMS_BY_ID["S22_SHORT_ATR2R"], "30m"),
    (_ARMS_BY_ID["S59_LONG_ATR2R"], "30m"),
    (_ARMS_BY_ID["C34_LONG_2R"], "30m"),
)


@dataclass(frozen=True)
class Batch5ValHoldoutSettings:
    """Parâmetros reprodutíveis da validação (Etapa A) e holdout final (Etapa B) do Lote 5."""

    start_ms: int
    end_ms: int
    symbols: tuple[str, ...] = BATCH5_TOP12_SYMBOLS
    output_dir: Path = Path("reports/lote_5_validacao_holdout")
    cache_dir: Path = Path("data_cache")
    mc_simulations: int = 1000
    wf_folds: int = 4
    neighbor_r_multiples: tuple[float, ...] = (1.5, 2.0, 2.5)
    request_interval_seconds: float = 0.12
    macro_warmup_days: int = 45


def _ms_to_iso(ts_ms: int) -> str:
    return datetime.fromtimestamp(ts_ms / 1000.0, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_csv(path: Path, rows: Sequence[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fieldnames = list(rows[0].keys())
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _funding_window(settings: Batch5ValHoldoutSettings) -> tuple[int, int]:
    f_start = max(
        settings.start_ms,
        settings.end_ms - FUNDING_LOOKBACK_DAYS * 24 * 3_600_000,
    )
    return f_start, settings.end_ms


def _taker_cost_model() -> CostModelConfig:
    return CostModelConfig(
        maker_fee_rate=TAKER_FEE,
        taker_fee_rate=TAKER_FEE,
        slippage_bps=2.0,
        spread_bps=2.0,
        tp_uses_maker_fee=False,
    )


def collect_batch5_validation_shard(
    *,
    shard_index: int,
    num_shards: int,
    settings: Batch5ValHoldoutSettings,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Coleta/reutiliza cache de 30m (market+mark), 4H e baixa funding real para 1 shard."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")

    shard_syms = [s for idx, s in enumerate(settings.symbols) if idx % num_shards == shard_index]
    cache = MarketDataCache(settings.cache_dir)
    api = client or BitgetPublicClient(
        cache=cache, request_interval_seconds=settings.request_interval_seconds
    )

    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    f_start, f_end = _funding_window(settings)

    collected_funding: dict[str, int] = {}
    collected_bars: dict[str, int] = {}
    for sym in shard_syms:
        if sym not in contracts:
            continue
        series_map, _ = _collect_ltf_symbol(
            client=api,
            symbol=sym,
            start_ms=settings.start_ms,
            end_ms=settings.end_ms,
            timeframes=("30m",),
            macro_warmup_days=settings.macro_warmup_days,
        )
        collected_bars[sym] = len(series_map["30m"])
        evs = api.fetch_funding_history(symbol=sym, start_ms=f_start, end_ms=f_end, use_cache=True)
        collected_funding[sym] = len(evs)

    return {
        "shard_index": shard_index,
        "symbols_count": len(shard_syms),
        "bars_30m_by_symbol": collected_bars,
        "funding_events_by_symbol": collected_funding,
    }


def _slice_entries_for_subwindow(
    entries: Sequence[EntrySignal],
    full_bars: Sequence[OHLCVBar],
    start_idx: int,
    end_idx: int,
) -> tuple[tuple[OHLCVBar, ...], list[EntrySignal]]:
    """Recorta barras `[start_idx:end_idx]` preservando sinais causais dentro da fatia."""
    sub_bars = tuple(full_bars[start_idx:end_idx])
    sub_entries: list[EntrySignal] = []
    for sig in entries:
        if start_idx <= sig.signal_bar_index < end_idx:
            sub_entries.append(replace(sig, signal_bar_index=sig.signal_bar_index - start_idx))
    return sub_bars, sub_entries


def _evaluate_aggregate_slice_for_modes(
    *,
    arm: FixedStrategyArm,
    timeframe: str,
    profile_unc: AccountProfile,
    per_symbol_slice: dict[
        str,
        tuple[ContractSpec, tuple[OHLCVBar, ...], list[EntrySignal], Sequence[FundingEvent]],
    ],
    modes: Sequence[ExecutionMode],
    taker_cost: CostModelConfig,
    include_per_symbol: bool = False,
) -> tuple[dict[ExecutionMode, dict[str, Any]], list[dict[str, Any]]]:
    """Executa uma vez por símbolo em taker_taker e reprecifica para cada modo pedido."""
    acc: dict[ExecutionMode, dict[str, Any]] = {
        m: {
            "sym_rets": [],
            "sym_pos": 0,
            "sym_pos_st01": 0,
            "sym_pos_st03": 0,
            "sym_with_trades": 0,
            "total_trades": 0,
            "gross_wins": 0.0,
            "gross_losses": 0.0,
            "total_net_usdt": 0.0,
            "total_fees_usdt": 0.0,
            "total_slip_usdt": 0.0,
            "total_st01_usdt": 0.0,
            "total_st03_usdt": 0.0,
            "total_real_funding_usdt": 0.0,
            "pure_total_usdt": 0.0,
            "all_r_multiples": [],
            "all_trade_pnls": [],
            "symbols_with_funding": 0,
            "total_funding_events": 0,
        }
        for m in modes
    }
    per_symbol_rows: list[dict[str, Any]] = []
    n_syms = len(per_symbol_slice)

    for sym in sorted(per_symbol_slice):
        contract, bars, entries, f_events = per_symbol_slice[sym]
        engine = SimulatedExecutionEngine(
            contract=contract,
            profile=profile_unc,
            config=ExecutionConfig(cost_model=taker_cost),
        )
        entries_with_cfg = [replace(e, exit_config=arm.exit_config) for e in entries]
        sim = engine.run(
            bars=bars,
            entry_signals=entries_with_cfg,
            exit_signals=(),
            funding_events=f_events,
        )
        closed_pos = [p for p in sim.positions if not p.is_open]
        sym_real_funding = sum(p.funding_pnl_usdt for p in closed_pos)
        has_funding = bool(f_events)

        for mode in modes:
            bucket = acc[mode]
            if has_funding:
                bucket["symbols_with_funding"] += 1
                bucket["total_funding_events"] += len(f_events)

            pnls, r_mults, st01, st03, fees_u, slip_u = _reprice_closed_positions_for_mode(
                closed_pos, mode, pure_maker_exit=False
            )
            n_tr = len(pnls)
            net_u = sum(pnls)
            ret_pct = 100.0 * net_u / profile_unc.capital_usdt
            wins = sum(x for x in pnls if x > 0.0)
            losses = abs(sum(x for x in pnls if x < 0.0))
            st01_u = sum(st01)
            st03_u = sum(st03)

            pure_net_u: float | None = None
            if mode == "maker_maker":
                p_pnls, _, _, _, _, _ = _reprice_closed_positions_for_mode(
                    closed_pos, "maker_maker", pure_maker_exit=True
                )
                pure_net_u = sum(p_pnls)
                bucket["pure_total_usdt"] += pure_net_u

            if n_tr > 0:
                bucket["sym_with_trades"] += 1
            bucket["total_trades"] += n_tr
            bucket["sym_rets"].append(ret_pct)
            if net_u > 0.0:
                bucket["sym_pos"] += 1
            if st01_u > 0.0:
                bucket["sym_pos_st01"] += 1
            if st03_u > 0.0:
                bucket["sym_pos_st03"] += 1
            bucket["gross_wins"] += wins
            bucket["gross_losses"] += losses
            bucket["total_net_usdt"] += net_u
            bucket["total_fees_usdt"] += fees_u
            bucket["total_slip_usdt"] += slip_u
            bucket["total_st01_usdt"] += st01_u
            bucket["total_st03_usdt"] += st03_u
            bucket["total_real_funding_usdt"] += sym_real_funding
            bucket["all_r_multiples"].extend(r_mults)
            bucket["all_trade_pnls"].extend(pnls)

            if include_per_symbol:
                pf_sym = (wins / losses) if losses > 0.0 else None
                wr_sym = (100.0 * sum(1 for x in pnls if x > 0.0) / n_tr) if n_tr else 0.0
                exp_r_sym = (sum(r_mults) / n_tr) if n_tr else 0.0
                per_symbol_rows.append(
                    {
                        "symbol": sym,
                        "arm_id": arm.arm_id,
                        "side_mode": arm.side_mode,
                        "timeframe": timeframe,
                        "execution_mode": mode,
                        "trades": n_tr,
                        "net_return_usdt": round(net_u, 2),
                        "net_return_pct": round(ret_pct, 2),
                        "profit_factor": round(pf_sym, 4) if pf_sym is not None else None,
                        "expectancy_r": round(exp_r_sym, 4),
                        "win_rate_pct": round(wr_sym, 2),
                        "fees_usdt": round(fees_u, 2),
                        "slippage_usdt": round(slip_u, 2),
                        "real_funding_usdt": round(sym_real_funding, 2),
                        "stress_001_net_usdt": round(st01_u, 2),
                        "stress_003_net_usdt": round(st03_u, 2),
                        "maker_maker_pure_net_usdt": round(pure_net_u, 2)
                        if pure_net_u is not None
                        else None,
                        "insufficient_evidence": n_tr < 30,
                    }
                )

    out_by_mode: dict[ExecutionMode, dict[str, Any]] = {}
    for mode in modes:
        b = acc[mode]
        n_tr = b["total_trades"]
        agg_pf = (b["gross_wins"] / b["gross_losses"]) if b["gross_losses"] > 0.0 else None
        exp_r = (sum(b["all_r_multiples"]) / len(b["all_r_multiples"])) if n_tr else 0.0
        wr = (100.0 * sum(1 for x in b["all_trade_pnls"] if x > 0.0) / n_tr) if n_tr else 0.0
        out_by_mode[mode] = {
            "arm_id": arm.arm_id,
            "side_mode": arm.side_mode,
            "timeframe": timeframe,
            "execution_mode": mode,
            "symbols_evaluated": n_syms,
            "symbols_with_trades": b["sym_with_trades"],
            "symbols_positive": b["sym_pos"],
            "pct_symbols_positive": round(100.0 * b["sym_pos"] / max(1, n_syms), 2),
            "pct_symbols_positive_st01": round(100.0 * b["sym_pos_st01"] / max(1, n_syms), 2),
            "pct_symbols_positive_st03": round(100.0 * b["sym_pos_st03"] / max(1, n_syms), 2),
            "total_trades": n_tr,
            "mean_net_return_pct": round(
                statistics.fmean(b["sym_rets"]) if b["sym_rets"] else 0.0, 2
            ),
            "median_net_return_pct": round(
                statistics.median(b["sym_rets"]) if b["sym_rets"] else 0.0, 2
            ),
            "aggregate_profit_factor": round(agg_pf, 4) if agg_pf is not None else None,
            "expectancy_r": round(exp_r, 4),
            "win_rate_pct": round(wr, 2),
            "total_net_usdt": round(b["total_net_usdt"], 2),
            "total_fees_usdt": round(b["total_fees_usdt"], 2),
            "total_slippage_usdt": round(b["total_slip_usdt"], 2),
            "total_real_funding_usdt": round(b["total_real_funding_usdt"], 2),
            "symbols_with_real_funding": b["symbols_with_funding"],
            "real_funding_events_loaded": b["total_funding_events"],
            "stress_001_net_usdt": round(b["total_st01_usdt"], 2),
            "stress_003_net_usdt": round(b["total_st03_usdt"], 2),
            "maker_maker_pure_total_usdt": round(b["pure_total_usdt"], 2)
            if mode == "maker_maker"
            else None,
            "all_trade_pnls": b["all_trade_pnls"],
        }
    return out_by_mode, per_symbol_rows


def run_batch5_validation_and_holdout(
    *,
    settings: Batch5ValHoldoutSettings,
    highlights: Sequence[tuple[FixedStrategyArm, str]] = BATCH5_HIGHLIGHTS,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Executa Etapa A (calibração 80%, holdout selado) e Etapa B (holdout final uso único)."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")

    config = load_lab_config()
    profile_unc = config.account_profiles["research_unconstrained"]
    ref_20_5x, ref_50_5x = _derive_batch3_profiles(config.account_profiles["reference_baseline"])
    port_profiles = (ref_20_5x, ref_50_5x)
    taker_cost = _taker_cost_model()

    cache = MarketDataCache(settings.cache_dir)
    api = client or BitgetPublicClient(
        cache=cache, request_interval_seconds=settings.request_interval_seconds
    )
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    f_start, f_end = _funding_window(settings)

    # 1. Carrega séries 30m (market+mark), 4H e funding real por símbolo
    full_series: dict[str, dict[str, tuple[OHLCVBar, ...]]] = {}
    macro_4h_map: dict[str, tuple[OHLCVBar, ...]] = {}
    funding_map: dict[str, tuple[FundingEvent, ...]] = {}
    splits_map: dict[tuple[str, str], Any] = {}

    for sym in settings.symbols:
        if sym not in contracts:
            continue
        series_map, _ = _collect_ltf_symbol(
            client=api,
            symbol=sym,
            start_ms=settings.start_ms,
            end_ms=settings.end_ms,
            timeframes=("30m",),
            macro_warmup_days=settings.macro_warmup_days,
        )
        full_series[sym] = series_map
        macro_4h_map[sym] = series_map["4H"]
        funding_map[sym] = api.fetch_funding_history(
            symbol=sym, start_ms=f_start, end_ms=f_end, use_cache=True
        )
        split = split_dataset_chronologically(series_map["30m"])
        if not split.holdout_is_untouched or split.holdout_unlock_count != 0:
            raise RuntimeError(f"Holdout already unlocked before Stage A for {sym} 30m.")
        splits_map[(sym, "30m")] = split

    # =========================================================================
    # ETAPA A — CALIBRAÇÃO (80%), HOLDOUT FINAL 100% SELADO
    # =========================================================================
    cal_assets_30m: dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...], tuple[OHLCVBar, ...]]] = {}
    for sym in sorted(full_series):
        split = splits_map[(sym, "30m")]
        cal_assets_30m[sym] = (contracts[sym], split.calibration_bars, macro_4h_map[sym])

    stage_a_robustness: list[dict[str, Any]] = []
    stage_a_wf_folds: list[dict[str, Any]] = []
    stage_a_mode_comparison: list[dict[str, Any]] = []

    for arm, tf in highlights:
        cal_signals_map: dict[str, list[EntrySignal]] = {}
        full_cal_slice: dict[
            str,
            tuple[ContractSpec, tuple[OHLCVBar, ...], list[EntrySignal], Sequence[FundingEvent]],
        ] = {}
        for sym, (contract, cal_bars, macro_4h) in cal_assets_30m.items():
            entries, _ = _generate_batch5_signals(arm, cal_bars, macro_4h)
            cal_signals_map[sym] = entries
            full_cal_slice[sym] = (contract, cal_bars, entries, ())

        # Base agregada (12 moedas) na calibração para maker_taker e maker_maker
        agg_cal_by_mode, _ = _evaluate_aggregate_slice_for_modes(
            arm=arm,
            timeframe=tf,
            profile_unc=profile_unc,
            per_symbol_slice=full_cal_slice,
            modes=STAGE_A_MODES,
            taker_cost=taker_cost,
        )

        # Walk-forward causal (4 blocos OOS nos últimos 75% da calibração)
        wf_agg_pos: dict[ExecutionMode, int] = {m: 0 for m in STAGE_A_MODES}
        wf_agg_pfs: dict[ExecutionMode, list[float]] = {m: [] for m in STAGE_A_MODES}
        wf_port_pos: dict[tuple[ExecutionMode, str], int] = {
            (m, p.id): 0 for m in STAGE_A_MODES for p in port_profiles
        }
        wf_port_rets: dict[tuple[ExecutionMode, str], list[float]] = {
            (m, p.id): [] for m in STAGE_A_MODES for p in port_profiles
        }

        for fold_idx in range(settings.wf_folds):
            frac_s = 0.25 + 0.75 * (fold_idx / settings.wf_folds)
            frac_e = 0.25 + 0.75 * ((fold_idx + 1) / settings.wf_folds)
            fold_slice_agg: dict[
                str,
                tuple[
                    ContractSpec,
                    tuple[OHLCVBar, ...],
                    list[EntrySignal],
                    Sequence[FundingEvent],
                ],
            ] = {}
            fold_assets_port: dict[
                str, tuple[ContractSpec, tuple[OHLCVBar, ...], tuple[OHLCVBar, ...]]
            ] = {}
            for sym, (contract, cal_bars, macro_4h) in cal_assets_30m.items():
                n_b = len(cal_bars)
                i0 = int(n_b * frac_s)
                i1 = int(n_b * frac_e)
                sub_b, sub_e = _slice_entries_for_subwindow(cal_signals_map[sym], cal_bars, i0, i1)
                fold_slice_agg[sym] = (contract, sub_b, sub_e, ())
                fold_assets_port[sym] = (contract, sub_b, macro_4h)

            ref_sym = sorted(fold_assets_port)[0]
            ref_bars = fold_assets_port[ref_sym][1]
            fold_start_utc = _ms_to_iso(ref_bars[0].timestamp_ms)
            fold_end_utc = _ms_to_iso(ref_bars[-1].close_timestamp_ms)

            f_agg_by_mode, _ = _evaluate_aggregate_slice_for_modes(
                arm=arm,
                timeframe=tf,
                profile_unc=profile_unc,
                per_symbol_slice=fold_slice_agg,
                modes=STAGE_A_MODES,
                taker_cost=taker_cost,
            )
            for mode in STAGE_A_MODES:
                fa = f_agg_by_mode[mode]
                if fa["total_net_usdt"] > 0.0:
                    wf_agg_pos[mode] += 1
                if fa["aggregate_profit_factor"] is not None:
                    wf_agg_pfs[mode].append(float(fa["aggregate_profit_factor"]))
                stage_a_wf_folds.append(
                    {
                        "scope": f"aggregate_{len(cal_assets_30m)}",
                        "arm_id": arm.arm_id,
                        "timeframe": tf,
                        "execution_mode": mode,
                        "fold_index": fold_idx + 1,
                        "fold_start_utc": fold_start_utc,
                        "fold_end_utc": fold_end_utc,
                        "trades": fa["total_trades"],
                        "net_return_pct": fa["mean_net_return_pct"],
                        "net_return_usdt": fa["total_net_usdt"],
                        "profit_factor": fa["aggregate_profit_factor"],
                        "expectancy_r": fa["expectancy_r"],
                        "is_positive": fa["total_net_usdt"] > 0.0,
                    }
                )
                for prof in port_profiles:
                    f_port = simulate_batch5_portfolio(
                        arm=arm,
                        timeframe=tf,
                        profile=prof,
                        execution_mode=mode,
                        assets_data=fold_assets_port,
                    )
                    key = (mode, prof.id)
                    if f_port["net_return_usdt"] > 0.0:
                        wf_port_pos[key] += 1
                    wf_port_rets[key].append(float(f_port["net_return_pct"]))
                    stage_a_wf_folds.append(
                        {
                            "scope": prof.id,
                            "arm_id": arm.arm_id,
                            "timeframe": tf,
                            "execution_mode": mode,
                            "fold_index": fold_idx + 1,
                            "fold_start_utc": fold_start_utc,
                            "fold_end_utc": fold_end_utc,
                            "trades": f_port["trades_closed"],
                            "net_return_pct": f_port["net_return_pct"],
                            "net_return_usdt": f_port["net_return_usdt"],
                            "profit_factor": f_port["profit_factor"],
                            "expectancy_r": f_port["expectancy_r"],
                            "is_positive": f_port["net_return_usdt"] > 0.0,
                        }
                    )

        # Sensibilidade de vizinhos (target_r_multiple = 1.5, 2.0, 2.5)
        sens_agg: dict[tuple[ExecutionMode, float], float] = {}
        sens_port: dict[tuple[ExecutionMode, str, float], float] = {}
        for r_mult in settings.neighbor_r_multiples:
            n_arm = replace(arm, target_r_multiple=r_mult)
            n_agg_by_mode, _ = _evaluate_aggregate_slice_for_modes(
                arm=n_arm,
                timeframe=tf,
                profile_unc=profile_unc,
                per_symbol_slice=full_cal_slice,
                modes=STAGE_A_MODES,
                taker_cost=taker_cost,
            )
            for mode in STAGE_A_MODES:
                sens_agg[(mode, r_mult)] = float(n_agg_by_mode[mode]["mean_net_return_pct"])
                for prof in port_profiles:
                    n_port = simulate_batch5_portfolio(
                        arm=n_arm,
                        timeframe=tf,
                        profile=prof,
                        execution_mode=mode,
                        assets_data=cal_assets_30m,
                    )
                    sens_port[(mode, prof.id, r_mult)] = float(n_port["net_return_pct"])

        # Consolida linhas Etapa A + Monte Carlo (1.000 sims) por modo e escopo
        agg_scope_name = f"aggregate_{len(cal_assets_30m)}"
        mode_cal_summary: dict[tuple[ExecutionMode, str], dict[str, Any]] = {}

        for mode in STAGE_A_MODES:
            agg_cal = agg_cal_by_mode[mode]
            mc_agg = bootstrap_trade_drawdown(
                agg_cal["all_trade_pnls"],
                initial_capital_usdt=profile_unc.capital_usdt * max(1, len(cal_assets_30m)),
                n_simulations=settings.mc_simulations,
                mode="permutation",
                seed=42,
            )
            agg_isolated = sens_agg.get((mode, 2.0), 0.0) > 0.0 and all(
                sens_agg[(mode, r)] <= 0.0 for r in settings.neighbor_r_multiples if r != 2.0
            )
            agg_row = {
                "scope": agg_scope_name,
                "arm_id": arm.arm_id,
                "side_mode": arm.side_mode,
                "timeframe": tf,
                "execution_mode": mode,
                "tie_breaker": "unconstrained",
                "trades_cal": agg_cal["total_trades"],
                "pct_symbols_positive": agg_cal["pct_symbols_positive"],
                "cal_net_return_pct": agg_cal["mean_net_return_pct"],
                "cal_net_return_usdt": agg_cal["total_net_usdt"],
                "cal_pf": agg_cal["aggregate_profit_factor"],
                "cal_expectancy_r": agg_cal["expectancy_r"],
                "cal_win_rate_pct": agg_cal["win_rate_pct"],
                "cal_st01_net_usdt": agg_cal["stress_001_net_usdt"],
                "cal_st03_net_usdt": agg_cal["stress_003_net_usdt"],
                "wf_folds_positive": f"{wf_agg_pos[mode]}/{settings.wf_folds}",
                "wf_pct_positive": round(100.0 * wf_agg_pos[mode] / settings.wf_folds, 1),
                "wf_mean_pf_or_ret": round(statistics.fmean(wf_agg_pfs[mode]), 4)
                if wf_agg_pfs[mode]
                else None,
                "sens_1_5R_ret_pct": sens_agg.get((mode, 1.5)),
                "sens_2_0R_ret_pct": sens_agg.get((mode, 2.0)),
                "sens_2_5R_ret_pct": sens_agg.get((mode, 2.5)),
                "is_isolated_spike": agg_isolated,
                "mc_dd_p50_pct": round(mc_agg.dd_pct_p50, 2),
                "mc_dd_p95_pct": round(mc_agg.dd_pct_p95, 2),
                "mc_dd_p99_pct": round(mc_agg.dd_pct_p99, 2),
                "insufficient_evidence": agg_cal["total_trades"] < 30,
            }
            stage_a_robustness.append(agg_row)
            mode_cal_summary[(mode, agg_scope_name)] = agg_row

            for prof in port_profiles:
                p_cal = simulate_batch5_portfolio(
                    arm=arm,
                    timeframe=tf,
                    profile=prof,
                    execution_mode=mode,
                    assets_data=cal_assets_30m,
                    include_trade_pnls=True,
                )
                mc_p = bootstrap_trade_drawdown(
                    p_cal["closed_pnls"],
                    initial_capital_usdt=prof.capital_usdt,
                    n_simulations=settings.mc_simulations,
                    mode="permutation",
                    seed=42,
                )
                key = (mode, prof.id)
                p_isolated = sens_port.get((mode, prof.id, 2.0), 0.0) > 0.0 and all(
                    sens_port[(mode, prof.id, r)] <= 0.0
                    for r in settings.neighbor_r_multiples
                    if r != 2.0
                )
                p_row = {
                    "scope": prof.id,
                    "arm_id": arm.arm_id,
                    "side_mode": arm.side_mode,
                    "timeframe": tf,
                    "execution_mode": mode,
                    "tie_breaker": "volume_24h",
                    "trades_cal": p_cal["trades_closed"],
                    "pct_symbols_positive": None,
                    "cal_net_return_pct": p_cal["net_return_pct"],
                    "cal_net_return_usdt": p_cal["net_return_usdt"],
                    "cal_pf": p_cal["profit_factor"],
                    "cal_expectancy_r": p_cal["expectancy_r"],
                    "cal_win_rate_pct": p_cal["win_rate_pct"],
                    "cal_st01_net_usdt": p_cal["stress_001_net_usdt"],
                    "cal_st03_net_usdt": p_cal["stress_003_net_usdt"],
                    "wf_folds_positive": f"{wf_port_pos[key]}/{settings.wf_folds}",
                    "wf_pct_positive": round(100.0 * wf_port_pos[key] / settings.wf_folds, 1),
                    "wf_mean_pf_or_ret": round(statistics.fmean(wf_port_rets[key]), 2),
                    "sens_1_5R_ret_pct": sens_port.get((mode, prof.id, 1.5)),
                    "sens_2_0R_ret_pct": sens_port.get((mode, prof.id, 2.0)),
                    "sens_2_5R_ret_pct": sens_port.get((mode, prof.id, 2.5)),
                    "is_isolated_spike": p_isolated,
                    "mc_dd_p50_pct": round(mc_p.dd_pct_p50, 2),
                    "mc_dd_p95_pct": round(mc_p.dd_pct_p95, 2),
                    "mc_dd_p99_pct": round(mc_p.dd_pct_p99, 2),
                    "insufficient_evidence": p_cal["trades_closed"] < 30,
                }
                stage_a_robustness.append(p_row)
                mode_cal_summary[(mode, prof.id)] = p_row

        # Tabela direta de comparação maker_taker vs maker_maker na Etapa A
        for scope in (agg_scope_name, ref_20_5x.id, ref_50_5x.id):
            mt = mode_cal_summary[("maker_taker", scope)]
            mm = mode_cal_summary[("maker_maker", scope)]
            stage_a_mode_comparison.append(
                {
                    "scope": scope,
                    "arm_id": arm.arm_id,
                    "timeframe": tf,
                    "mt_trades": mt["trades_cal"],
                    "mm_trades": mm["trades_cal"],
                    "mt_net_return_pct": mt["cal_net_return_pct"],
                    "mm_net_return_pct": mm["cal_net_return_pct"],
                    "delta_mm_vs_mt_ret_pct": round(
                        mm["cal_net_return_pct"] - mt["cal_net_return_pct"], 2
                    ),
                    "mt_pf": mt["cal_pf"],
                    "mm_pf": mm["cal_pf"],
                    "mt_exp_r": mt["cal_expectancy_r"],
                    "mm_exp_r": mm["cal_expectancy_r"],
                    "mt_wf_folds_positive": mt["wf_folds_positive"],
                    "mm_wf_folds_positive": mm["wf_folds_positive"],
                    "mt_mc_dd_p95_pct": mt["mc_dd_p95_pct"],
                    "mm_mc_dd_p95_pct": mm["mc_dd_p95_pct"],
                    "mt_is_isolated_spike": mt["is_isolated_spike"],
                    "mm_is_isolated_spike": mm["is_isolated_spike"],
                }
            )

    # =========================================================================
    # ETAPA B — DESBLOQUEIO ÚNICO DO HOLDOUT FINAL (~37d) COM FUNDING REAL BITGET
    # =========================================================================
    holdout_audit_rows: list[dict[str, Any]] = []
    holdout_bars_30m: dict[str, tuple[OHLCVBar, ...]] = {}
    holdout_start_idx: dict[str, int] = {}

    for sym in sorted(full_series):
        split = splits_map[(sym, "30m")]
        if split.holdout_unlock_count != 0 or not split.holdout_is_untouched:
            raise RuntimeError(f"Holdout seal broken prior to single-use unlock: {sym} 30m")
        h_bars = split.unlock_holdout_for_final_test()
        if split.holdout_unlock_count != 1:
            raise RuntimeError(f"Expected holdout_unlock_count == 1 for {sym} 30m")
        holdout_bars_30m[sym] = h_bars
        holdout_start_idx[sym] = len(split.calibration_bars)

        h_start_ms = h_bars[0].timestamp_ms
        h_end_ms = h_bars[-1].close_timestamp_ms
        h_funding = [
            e for e in funding_map.get(sym, ()) if h_start_ms <= e.timestamp_ms <= h_end_ms
        ]
        expected_8h = max(1, (h_end_ms - h_start_ms) // EIGHT_HOURS_MS)
        cov_pct = min(100.0, round(100.0 * len(h_funding) / expected_8h, 2))
        holdout_audit_rows.append(
            {
                "symbol": sym,
                "timeframe": "30m",
                "holdout_bars": len(h_bars),
                "holdout_start_utc": _ms_to_iso(h_start_ms),
                "holdout_end_utc": _ms_to_iso(h_end_ms),
                "holdout_unlock_count": split.holdout_unlock_count,
                "real_funding_events": len(h_funding),
                "real_funding_coverage_pct": cov_pct,
            }
        )

    stage_b_aggregate: list[dict[str, Any]] = []
    stage_b_per_symbol: list[dict[str, Any]] = []
    stage_b_portfolio: list[dict[str, Any]] = []

    for arm, tf in highlights:
        holdout_slice_agg: dict[
            str,
            tuple[ContractSpec, tuple[OHLCVBar, ...], list[EntrySignal], Sequence[FundingEvent]],
        ] = {}
        holdout_assets_port: dict[
            str, tuple[ContractSpec, tuple[OHLCVBar, ...], tuple[OHLCVBar, ...]]
        ] = {}
        holdout_funding_by_sym: dict[str, Sequence[FundingEvent]] = {}

        for sym in sorted(full_series):
            full_bars = full_series[sym][tf]
            macro_4h = macro_4h_map[sym]
            h_idx = holdout_start_idx[sym]
            full_entries, _ = _generate_batch5_signals(arm, full_bars, macro_4h)
            h_bars, h_entries = _slice_entries_for_subwindow(
                full_entries, full_bars, h_idx, len(full_bars)
            )
            h_start_ms = h_bars[0].timestamp_ms
            h_end_ms = h_bars[-1].close_timestamp_ms
            h_funding = tuple(
                e for e in funding_map.get(sym, ()) if h_start_ms <= e.timestamp_ms <= h_end_ms
            )
            holdout_slice_agg[sym] = (contracts[sym], h_bars, h_entries, h_funding)
            holdout_assets_port[sym] = (contracts[sym], h_bars, macro_4h)
            holdout_funding_by_sym[sym] = h_funding

        agg_h_by_mode, per_sym_h = _evaluate_aggregate_slice_for_modes(
            arm=arm,
            timeframe=tf,
            profile_unc=profile_unc,
            per_symbol_slice=holdout_slice_agg,
            modes=STAGE_B_MODES,
            taker_cost=taker_cost,
            include_per_symbol=True,
        )
        stage_b_per_symbol.extend(per_sym_h)

        for mode in STAGE_B_MODES:
            agg_clean = {k: v for k, v in agg_h_by_mode[mode].items() if k != "all_trade_pnls"}
            agg_clean["insufficient_evidence"] = agg_clean["total_trades"] < 30
            stage_b_aggregate.append(agg_clean)

            for prof in port_profiles:
                p_h = simulate_batch5_portfolio(
                    arm=arm,
                    timeframe=tf,
                    profile=prof,
                    execution_mode=mode,
                    assets_data=holdout_assets_port,
                    funding_events_by_symbol=holdout_funding_by_sym,
                )
                p_h["insufficient_evidence"] = p_h["trades_closed"] < 30
                stage_b_portfolio.append(p_h)

    # Exporta CSV/JSON reproduzíveis
    out_dir = settings.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_csv(out_dir / "stage_a_walkforward_sensitivity_mc.csv", stage_a_robustness)
    (out_dir / "stage_a_walkforward_sensitivity_mc.json").write_text(
        json.dumps(stage_a_robustness, indent=2), encoding="utf-8"
    )
    _write_csv(out_dir / "stage_a_walkforward_folds.csv", stage_a_wf_folds)
    (out_dir / "stage_a_walkforward_folds.json").write_text(
        json.dumps(stage_a_wf_folds, indent=2), encoding="utf-8"
    )
    _write_csv(out_dir / "stage_a_mode_comparison.csv", stage_a_mode_comparison)
    (out_dir / "stage_a_mode_comparison.json").write_text(
        json.dumps(stage_a_mode_comparison, indent=2), encoding="utf-8"
    )
    _write_csv(out_dir / "stage_b_holdout_aggregate.csv", stage_b_aggregate)
    (out_dir / "stage_b_holdout_aggregate.json").write_text(
        json.dumps(stage_b_aggregate, indent=2), encoding="utf-8"
    )
    _write_csv(out_dir / "stage_b_holdout_per_symbol.csv", stage_b_per_symbol)
    _write_csv(out_dir / "stage_b_holdout_portfolio.csv", stage_b_portfolio)
    (out_dir / "stage_b_holdout_portfolio.json").write_text(
        json.dumps(stage_b_portfolio, indent=2), encoding="utf-8"
    )
    _write_csv(out_dir / "holdout_single_use_audit.csv", holdout_audit_rows)

    all_single_use_ok = all(r["holdout_unlock_count"] == 1 for r in holdout_audit_rows)
    mean_funding_cov = (
        round(
            statistics.fmean(float(r["real_funding_coverage_pct"]) for r in holdout_audit_rows),
            2,
        )
        if holdout_audit_rows
        else 0.0
    )

    manifest = {
        "data_source": DATA_SOURCE,
        "git_commit_sha": resolve_git_commit_sha(),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "symbols_count": len(full_series),
        "symbols": sorted(full_series),
        "highlights": [f"{a.arm_id}|{tf}" for a, tf in highlights],
        "macro_regime_filter": "4H_EMA200_CAUSAL",
        "tie_breaker": "volume_24h",
        "primary_execution_mode": "maker_taker",
        "stage_a_execution_modes": list(STAGE_A_MODES),
        "stage_b_execution_modes": list(STAGE_B_MODES),
        "window_utc": {
            "start": _ms_to_iso(settings.start_ms),
            "end_exclusive": _ms_to_iso(settings.end_ms),
        },
        "holdout_window_utc": {
            "start": holdout_audit_rows[0]["holdout_start_utc"] if holdout_audit_rows else "",
            "end": holdout_audit_rows[0]["holdout_end_utc"] if holdout_audit_rows else "",
        },
        "holdout_single_use_verified": all_single_use_ok,
        "holdout_series_unlocked": len(holdout_audit_rows),
        "holdout_mean_real_funding_coverage_pct": mean_funding_cov,
        "mc_simulations": settings.mc_simulations,
        "wf_folds": settings.wf_folds,
        "neighbor_r_multiples": list(settings.neighbor_r_multiples),
        "parameters_hash": compute_parameters_hash(
            {
                "symbols": sorted(full_series),
                "highlights": [f"{a.arm_id}|{tf}" for a, tf in highlights],
                "stage_a_modes": list(STAGE_A_MODES),
                "stage_b_modes": list(STAGE_B_MODES),
                "tie_breaker": "volume_24h",
                "neighbor_r_multiples": list(settings.neighbor_r_multiples),
                "mc_simulations": settings.mc_simulations,
                "wf_folds": settings.wf_folds,
            }
        ),
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
    )

    return {
        "manifest": manifest,
        "stage_a_robustness": stage_a_robustness,
        "stage_a_wf_folds": stage_a_wf_folds,
        "stage_a_mode_comparison": stage_a_mode_comparison,
        "stage_b_aggregate": stage_b_aggregate,
        "stage_b_per_symbol": stage_b_per_symbol,
        "stage_b_portfolio": stage_b_portfolio,
        "holdout_audit_rows": holdout_audit_rows,
    }
