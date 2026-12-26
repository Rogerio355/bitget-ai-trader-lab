"""Fechamento do Lote 4: Validação de Robustez (Etapa A) + Holdout 2026 Uso Único (Etapa B).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; somente endpoints públicos read-only (zero API keys).
- Parâmetros congelados para os dois finalistas do scanner de carteira:
  * C43_SHORT_2R | 2H (com 4H_EMA200_CAUSAL)
  * C34_LONG_2R | 1H (com 4H_EMA200_CAUSAL)
- Etapa A roda estritamente na fatia de calibração (80%), mantendo o holdout 100% SELADO:
  * Comparativo de 3 critérios causais de desempate (alphabetical, volume_24h, atr_pct).
  * Seleção automática do desempate causal padrão sem olhar o holdout.
  * Walk-forward causal (4 janelas OOS dentro da calibração), sensibilidade de vizinhos
    (target_r_multiple = 1.5 / 2.0 / 2.5) e Monte Carlo de drawdown (1.000 simulações)
    no agregado das 50 moedas e no scanner de carteira (US$ 20 5x e US$ 50 5x).
- Etapa B desbloqueia o holdout final de 20% (~2026-09-07 a 2026-12-25 UTC) UMA ÚNICA VEZ
  via `unlock_holdout_for_final_test()` (auditoria `holdout_unlock_count == 1`), avaliando
  ambos os finalistas com funding rate real da Bitget + estresse conservador de 0,01% e 0,03%/8h.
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
    compute_performance_metrics,
    resolve_git_commit_sha,
    split_dataset_chronologically,
)
from bitget_lab.research.batch3_altcoins import _collect_symbol_series, _derive_batch3_profiles
from bitget_lab.research.batch4_market_wide import (
    BATCH4_FIXED_STRATEGIES,
    FixedStrategyArm,
    TieBreakerMode,
    _generate_filtered_signals,
    load_universe_symbols,
    simulate_multi_asset_portfolio,
)
from bitget_lab.research.robustness_batch1 import (
    EIGHT_HOURS_MS,
    _adverse_funding_stress_on_positions,
)
from bitget_lab.risk import ContractSpec, CostModelConfig

DATA_SOURCE = "bitget_public_v2_real_50_universe_batch4_val_holdout"
TIE_BREAKERS: tuple[TieBreakerMode, ...] = ("alphabetical", "volume_24h", "atr_pct")
FUNDING_LOOKBACK_DAYS = 130  # Cobre 100% da janela do holdout (~109 dias: 2026-09-07..2026-12-25)

_ARMS_BY_ID: dict[str, FixedStrategyArm] = {a.arm_id: a for a in BATCH4_FIXED_STRATEGIES}
BATCH4_FINALISTS: tuple[tuple[FixedStrategyArm, str], ...] = (
    (_ARMS_BY_ID["C43_SHORT_2R"], "2H"),
    (_ARMS_BY_ID["C34_LONG_2R"], "1H"),
)


@dataclass(frozen=True)
class Batch4ValHoldoutSettings:
    """Parâmetros da rodada de fechamento (Etapa A + Etapa B) do Lote 4."""

    start_ms: int
    end_ms: int
    universe_csv: Path = Path("reports/lote_empirico_4_probe/eligible_universe_18m.csv")
    output_dir: Path = Path("reports/lote_4_validacao_holdout_2026")
    cache_dir: Path = Path("data_cache")
    mc_simulations: int = 1000
    wf_folds: int = 4
    neighbor_r_multiples: tuple[float, ...] = (1.5, 2.0, 2.5)
    request_interval_seconds: float = 0.12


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


def _funding_window(settings: Batch4ValHoldoutSettings) -> tuple[int, int]:
    f_start = max(
        settings.start_ms,
        settings.end_ms - FUNDING_LOOKBACK_DAYS * 24 * 3_600_000,
    )
    return f_start, settings.end_ms


def collect_batch4_validation_shard(
    *,
    shard_index: int,
    num_shards: int,
    settings: Batch4ValHoldoutSettings,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Baixa e cacheia 1H, 4H (market + mark), contratos e funding real para 1/5 do universo."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")

    all_symbols = load_universe_symbols(settings.universe_csv)
    shard_syms = [s for idx, s in enumerate(all_symbols) if idx % num_shards == shard_index]
    cache = MarketDataCache(settings.cache_dir)
    api = client or BitgetPublicClient(
        cache=cache, request_interval_seconds=settings.request_interval_seconds
    )

    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    f_start, f_end = _funding_window(settings)

    collected_funding: dict[str, int] = {}
    for sym in shard_syms:
        if sym not in contracts:
            continue
        _collect_symbol_series(
            client=api,
            symbol=sym,
            start_ms=settings.start_ms,
            end_ms=settings.end_ms,
            timeframes=("1H", "2H"),
        )
        evs = api.fetch_funding_history(symbol=sym, start_ms=f_start, end_ms=f_end, use_cache=True)
        collected_funding[sym] = len(evs)

    return {
        "shard_index": shard_index,
        "symbols_count": len(shard_syms),
        "funding_events_by_symbol": collected_funding,
    }


def _slice_entries_for_subwindow(
    entries: Sequence[EntrySignal],
    full_bars: Sequence[OHLCVBar],
    start_idx: int,
    end_idx: int,
) -> tuple[tuple[OHLCVBar, ...], list[EntrySignal]]:
    """Recorta barras `[start_idx:end_idx]` preservando sinais causais gerados dentro da fatia."""
    sub_bars = tuple(full_bars[start_idx:end_idx])
    sub_entries: list[EntrySignal] = []
    for sig in entries:
        if start_idx <= sig.signal_bar_index < end_idx:
            sub_entries.append(replace(sig, signal_bar_index=sig.signal_bar_index - start_idx))
    return sub_bars, sub_entries


def _evaluate_market_wide_slice(
    *,
    arm: FixedStrategyArm,
    timeframe: str,
    profile_unc: AccountProfile,
    per_symbol_slice: dict[
        str,
        tuple[
            ContractSpec,
            tuple[OHLCVBar, ...],
            list[EntrySignal],
            Sequence[FundingEvent],
        ],
    ],
    cost_model: CostModelConfig,
) -> dict[str, Any]:
    """Avalia o agregado das 50 moedas em uma fatia (calibração, fold WF ou holdout)."""
    sym_rets: list[float] = []
    sym_pos = 0
    sym_pos_st01 = 0
    sym_pos_st03 = 0
    sym_with_trades = 0
    total_trades = 0
    gross_wins = 0.0
    gross_losses = 0.0
    total_net_usdt = 0.0
    total_st01_usdt = 0.0
    total_st03_usdt = 0.0
    total_real_funding_usdt = 0.0
    all_r_multiples: list[float] = []
    all_trade_pnls: list[float] = []
    symbols_with_funding = 0
    total_funding_events = 0

    for sym in sorted(per_symbol_slice):
        contract, bars, entries, f_events = per_symbol_slice[sym]
        if f_events:
            symbols_with_funding += 1
            total_funding_events += len(f_events)
        exec_cfg = ExecutionConfig(cost_model=cost_model)
        engine = SimulatedExecutionEngine(
            contract=contract,
            profile=profile_unc,
            config=exec_cfg,
        )
        entries_with_cfg = [
            replace(e, stop_config=arm.stop_config, exit_config=arm.exit_config) for e in entries
        ]
        res = engine.run(
            bars=bars,
            entry_signals=entries_with_cfg,
            exit_signals=(),
            funding_events=f_events,
        )
        m = compute_performance_metrics(res, timeframe=timeframe, bars_count=len(bars))
        if m.trades_total > 0:
            sym_with_trades += 1
        total_trades += m.trades_total
        sym_rets.append(m.net_return_pct)
        if m.net_return_usdt > 0.0:
            sym_pos += 1
        total_net_usdt += m.net_return_usdt
        total_real_funding_usdt += m.total_funding_pnl_usdt

        # Estresse conservador de funding (0.01% e 0.03%/8h)
        st01 = _adverse_funding_stress_on_positions(
            sim=res,
            bars=bars,
            adverse_rate_per_8h=0.0001,
            initial_capital=profile_unc.capital_usdt,
        )
        st03 = _adverse_funding_stress_on_positions(
            sim=res,
            bars=bars,
            adverse_rate_per_8h=0.0003,
            initial_capital=profile_unc.capital_usdt,
        )
        st01_net = float(st01["stressed_net_return_usdt"])
        st03_net = float(st03["stressed_net_return_usdt"])
        total_st01_usdt += st01_net
        total_st03_usdt += st03_net
        if st01_net > 0.0:
            sym_pos_st01 += 1
        if st03_net > 0.0:
            sym_pos_st03 += 1

        closed_pos = [p for p in res.positions if not p.is_open]
        for pos in closed_pos:
            all_trade_pnls.append(pos.net_pnl_usdt)
            if pos.initial_risk_usdt > 0.0:
                all_r_multiples.append(pos.net_pnl_usdt / pos.initial_risk_usdt)
            if pos.net_pnl_usdt > 0.0:
                gross_wins += pos.net_pnl_usdt
            elif pos.net_pnl_usdt < 0.0:
                gross_losses += abs(pos.net_pnl_usdt)

    n_syms = len(per_symbol_slice)
    agg_pf = (gross_wins / gross_losses) if gross_losses > 0.0 else None
    exp_r = (sum(all_r_multiples) / len(all_r_multiples)) if all_r_multiples else 0.0
    wr = (
        (100.0 * sum(1 for x in all_trade_pnls if x > 0.0) / len(all_trade_pnls))
        if all_trade_pnls
        else 0.0
    )

    return {
        "arm_id": arm.arm_id,
        "timeframe": timeframe,
        "symbols_evaluated": n_syms,
        "symbols_with_trades": sym_with_trades,
        "symbols_positive": sym_pos,
        "pct_symbols_positive": round(100.0 * sym_pos / max(1, n_syms), 2),
        "pct_symbols_positive_st01": round(100.0 * sym_pos_st01 / max(1, n_syms), 2),
        "pct_symbols_positive_st03": round(100.0 * sym_pos_st03 / max(1, n_syms), 2),
        "total_trades": total_trades,
        "mean_net_return_pct": round(statistics.fmean(sym_rets) if sym_rets else 0.0, 2),
        "median_net_return_pct": round(statistics.median(sym_rets) if sym_rets else 0.0, 2),
        "aggregate_profit_factor": round(agg_pf, 4) if agg_pf is not None else None,
        "expectancy_r": round(exp_r, 4),
        "win_rate_pct": round(wr, 2),
        "total_net_usdt": round(total_net_usdt, 2),
        "total_real_funding_usdt": round(total_real_funding_usdt, 2),
        "symbols_with_real_funding": symbols_with_funding,
        "real_funding_events_loaded": total_funding_events,
        "stress_001_net_usdt": round(total_st01_usdt, 2),
        "stress_003_net_usdt": round(total_st03_usdt, 2),
        "all_trade_pnls": all_trade_pnls,
    }


def _select_causal_tie_breaker(tb_rows: Sequence[dict[str, Any]]) -> tuple[TieBreakerMode, str]:
    """Seleciona automaticamente o melhor desempate causal na Etapa A (sem olhar holdout)."""
    scores: dict[TieBreakerMode, float] = {}
    for tb in TIE_BREAKERS:
        sub = [r for r in tb_rows if r["tie_breaker"] == tb]
        if not sub:
            scores[tb] = -1e9
            continue
        # Score multi-critério: PF sob estresse 0.01% - penalidade de DD - penalidade concentração
        pf_avg = statistics.fmean(
            float(r["stress_001_pf"]) if r["stress_001_pf"] is not None else 0.0 for r in sub
        )
        dd_avg = statistics.fmean(float(r["max_drawdown_pct"]) for r in sub)
        top1_avg = statistics.fmean(float(r["top1_symbol_share_pct"]) for r in sub)
        scores[tb] = pf_avg - 0.005 * dd_avg - 0.002 * top1_avg

    # Prioriza critérios causais orientados a mercado (volume_24h / atr_pct)
    best_causal = max(("volume_24h", "atr_pct"), key=lambda k: scores[k])
    chosen: TieBreakerMode = best_causal
    rationale = (
        f"Scores Etapa A (PF_st01 - 0.005*DD - 0.002*top1): "
        f"volume_24h={scores['volume_24h']:.4f}, atr_pct={scores['atr_pct']:.4f}, "
        f"alphabetical={scores['alphabetical']:.4f}. Congelado causal: {chosen}."
    )
    return chosen, rationale


def run_batch4_validation_and_holdout(
    *,
    settings: Batch4ValHoldoutSettings,
    finalists: Sequence[tuple[FixedStrategyArm, str]] = BATCH4_FINALISTS,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Executa Etapa A (calibração 80%, holdout selado) e Etapa B (holdout 2026 uso único)."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")

    config = load_lab_config()
    profile_unc = config.account_profiles["research_unconstrained"]
    ref_20_5x, ref_50_5x = _derive_batch3_profiles(config.account_profiles["reference_baseline"])
    port_profiles = (ref_20_5x, ref_50_5x)
    cost_model = CostModelConfig()

    cache = MarketDataCache(settings.cache_dir)
    api = client or BitgetPublicClient(
        cache=cache, request_interval_seconds=settings.request_interval_seconds
    )
    all_symbols = load_universe_symbols(settings.universe_csv)
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    f_start, f_end = _funding_window(settings)

    # 1. Carrega séries 1H, 2H (agregado de 1H UTC), 4H e funding real por símbolo
    full_series: dict[str, dict[str, tuple[OHLCVBar, ...]]] = {}
    macro_4h_map: dict[str, tuple[OHLCVBar, ...]] = {}
    funding_map: dict[str, tuple[FundingEvent, ...]] = {}
    splits_map: dict[tuple[str, str], Any] = {}

    for sym in all_symbols:
        if sym not in contracts:
            continue
        series_map, _ = _collect_symbol_series(
            client=api,
            symbol=sym,
            start_ms=settings.start_ms,
            end_ms=settings.end_ms,
            timeframes=("1H", "2H"),
        )
        full_series[sym] = series_map
        macro_4h_map[sym] = series_map["4H"]
        funding_map[sym] = api.fetch_funding_history(
            symbol=sym, start_ms=f_start, end_ms=f_end, use_cache=True
        )
        for tf in ("1H", "2H"):
            split = split_dataset_chronologically(series_map[tf])
            if not split.holdout_is_untouched or split.holdout_unlock_count != 0:
                raise RuntimeError(f"Holdout already unlocked before Stage A for {sym} {tf}.")
            splits_map[(sym, tf)] = split

    # =========================================================================
    # ETAPA A — CALIBRAÇÃO (80%), HOLDOUT 100% SELADO
    # =========================================================================
    stage_a_tie_breakers: list[dict[str, Any]] = []
    cal_assets_by_tf: dict[
        str, dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...], tuple[OHLCVBar, ...]]]
    ] = {"1H": {}, "2H": {}}
    for sym in sorted(full_series):
        for tf in ("1H", "2H"):
            split = splits_map[(sym, tf)]
            cal_bars = split.calibration_bars
            cal_assets_by_tf[tf][sym] = (contracts[sym], cal_bars, macro_4h_map[sym])

    # A.1 Comparativo dos 3 critérios de desempate no scanner de carteira
    for arm, tf in finalists:
        for tb in TIE_BREAKERS:
            for prof in port_profiles:
                row = simulate_multi_asset_portfolio(
                    arm=arm,
                    timeframe=tf,
                    profile=prof,
                    assets_data=cal_assets_by_tf[tf],
                    cost_model=cost_model,
                    tie_breaker=tb,
                )
                stage_a_tie_breakers.append(row)

    selected_tb, tb_rationale = _select_causal_tie_breaker(stage_a_tie_breakers)

    # A.2 Walk-Forward Causal (4 folds OOS), Sensibilidade de Vizinhos e Monte Carlo (1000 sims)
    stage_a_robustness: list[dict[str, Any]] = []
    for arm, tf in finalists:
        assets_cal = cal_assets_by_tf[tf]
        # Pré-gera sinais na calibração uma vez por moeda
        cal_signals_map: dict[str, list[EntrySignal]] = {}
        full_cal_slice: dict[
            str,
            tuple[ContractSpec, tuple[OHLCVBar, ...], list[EntrySignal], Sequence[FundingEvent]],
        ] = {}
        for sym, (contract, cal_bars, macro_4h) in assets_cal.items():
            entries, _ = _generate_filtered_signals(arm, cal_bars, macro_4h)
            cal_signals_map[sym] = entries
            full_cal_slice[sym] = (contract, cal_bars, entries, ())

        # Base market-wide na calibração + Monte Carlo (1000 sims)
        mw_cal = _evaluate_market_wide_slice(
            arm=arm,
            timeframe=tf,
            profile_unc=profile_unc,
            per_symbol_slice=full_cal_slice,
            cost_model=cost_model,
        )
        mc_mw = bootstrap_trade_drawdown(
            mw_cal["all_trade_pnls"],
            initial_capital_usdt=profile_unc.capital_usdt * max(1, len(assets_cal)),
            n_simulations=settings.mc_simulations,
            mode="permutation",
            seed=42,
        )

        # Walk-forward causal (4 blocos OOS nos últimos 75% da calibração)
        wf_mw_pos = 0
        wf_mw_pfs: list[float] = []
        wf_port_pos: dict[str, int] = {p.id: 0 for p in port_profiles}
        wf_port_rets: dict[str, list[float]] = {p.id: [] for p in port_profiles}

        for fold_idx in range(settings.wf_folds):
            frac_s = 0.25 + 0.75 * (fold_idx / settings.wf_folds)
            frac_e = 0.25 + 0.75 * ((fold_idx + 1) / settings.wf_folds)
            fold_slice_mw: dict[
                str,
                tuple[
                    ContractSpec, tuple[OHLCVBar, ...], list[EntrySignal], Sequence[FundingEvent]
                ],
            ] = {}
            fold_assets_port: dict[
                str, tuple[ContractSpec, tuple[OHLCVBar, ...], tuple[OHLCVBar, ...]]
            ] = {}
            for sym, (contract, cal_bars, macro_4h) in assets_cal.items():
                n_b = len(cal_bars)
                i0 = int(n_b * frac_s)
                i1 = int(n_b * frac_e)
                sub_b, sub_e = _slice_entries_for_subwindow(cal_signals_map[sym], cal_bars, i0, i1)
                fold_slice_mw[sym] = (contract, sub_b, sub_e, ())
                fold_assets_port[sym] = (contract, sub_b, macro_4h)

            f_mw = _evaluate_market_wide_slice(
                arm=arm,
                timeframe=tf,
                profile_unc=profile_unc,
                per_symbol_slice=fold_slice_mw,
                cost_model=cost_model,
            )
            if f_mw["total_net_usdt"] > 0.0:
                wf_mw_pos += 1
            if f_mw["aggregate_profit_factor"] is not None:
                wf_mw_pfs.append(float(f_mw["aggregate_profit_factor"]))

            for prof in port_profiles:
                f_port = simulate_multi_asset_portfolio(
                    arm=arm,
                    timeframe=tf,
                    profile=prof,
                    assets_data=fold_assets_port,
                    cost_model=cost_model,
                    tie_breaker=selected_tb,
                )
                if f_port["net_return_usdt"] > 0.0:
                    wf_port_pos[prof.id] += 1
                wf_port_rets[prof.id].append(float(f_port["net_return_pct"]))

        # Sensibilidade de vizinhos (target_r_multiple = 1.5, 2.0, 2.5)
        sens_mw: dict[float, float] = {}
        sens_port: dict[str, dict[float, float]] = {p.id: {} for p in port_profiles}
        for r_mult in settings.neighbor_r_multiples:
            n_arm = replace(arm, target_r_multiple=r_mult)
            n_mw = _evaluate_market_wide_slice(
                arm=n_arm,
                timeframe=tf,
                profile_unc=profile_unc,
                per_symbol_slice=full_cal_slice,
                cost_model=cost_model,
            )
            sens_mw[r_mult] = float(n_mw["mean_net_return_pct"])
            for prof in port_profiles:
                n_port = simulate_multi_asset_portfolio(
                    arm=n_arm,
                    timeframe=tf,
                    profile=prof,
                    assets_data=assets_cal,
                    cost_model=cost_model,
                    tie_breaker=selected_tb,
                )
                sens_port[prof.id][r_mult] = float(n_port["net_return_pct"])

        mw_isolated = sens_mw.get(2.0, 0.0) > 0.0 and all(
            sens_mw[r] <= 0.0 for r in settings.neighbor_r_multiples if r != 2.0
        )
        stage_a_robustness.append(
            {
                "scope": "market_wide_50",
                "arm_id": arm.arm_id,
                "timeframe": tf,
                "tie_breaker": "unconstrained",
                "trades_cal": mw_cal["total_trades"],
                "cal_net_return_pct": mw_cal["mean_net_return_pct"],
                "cal_pf": mw_cal["aggregate_profit_factor"],
                "wf_folds_positive": f"{wf_mw_pos}/{settings.wf_folds}",
                "wf_pct_positive": round(100.0 * wf_mw_pos / settings.wf_folds, 1),
                "wf_mean_pf_or_ret": round(statistics.fmean(wf_mw_pfs), 4) if wf_mw_pfs else None,
                "sens_1_5R_ret_pct": sens_mw.get(1.5),
                "sens_2_0R_ret_pct": sens_mw.get(2.0),
                "sens_2_5R_ret_pct": sens_mw.get(2.5),
                "is_isolated_spike": mw_isolated,
                "mc_dd_p50_pct": round(mc_mw.dd_pct_p50, 2),
                "mc_dd_p95_pct": round(mc_mw.dd_pct_p95, 2),
                "mc_dd_p99_pct": round(mc_mw.dd_pct_p99, 2),
            }
        )

        # Carteira (reference_20_5x e reference_50_5x) com tie_breaker congelado + Monte Carlo
        for prof in port_profiles:
            p_cal = simulate_multi_asset_portfolio(
                arm=arm,
                timeframe=tf,
                profile=prof,
                assets_data=assets_cal,
                cost_model=cost_model,
                tie_breaker=selected_tb,
                include_trade_pnls=True,
            )
            mc_p = bootstrap_trade_drawdown(
                p_cal["closed_pnls"],
                initial_capital_usdt=prof.capital_usdt,
                n_simulations=settings.mc_simulations,
                mode="permutation",
                seed=42,
            )
            sp = sens_port[prof.id]
            p_isolated = sp.get(2.0, 0.0) > 0.0 and all(
                sp[r] <= 0.0 for r in settings.neighbor_r_multiples if r != 2.0
            )
            stage_a_robustness.append(
                {
                    "scope": prof.id,
                    "arm_id": arm.arm_id,
                    "timeframe": tf,
                    "tie_breaker": selected_tb,
                    "trades_cal": p_cal["trades_closed"],
                    "cal_net_return_pct": p_cal["net_return_pct"],
                    "cal_pf": p_cal["profit_factor"],
                    "wf_folds_positive": f"{wf_port_pos[prof.id]}/{settings.wf_folds}",
                    "wf_pct_positive": round(100.0 * wf_port_pos[prof.id] / settings.wf_folds, 1),
                    "wf_mean_pf_or_ret": round(statistics.fmean(wf_port_rets[prof.id]), 2),
                    "sens_1_5R_ret_pct": sp.get(1.5),
                    "sens_2_0R_ret_pct": sp.get(2.0),
                    "sens_2_5R_ret_pct": sp.get(2.5),
                    "is_isolated_spike": p_isolated,
                    "mc_dd_p50_pct": round(mc_p.dd_pct_p50, 2),
                    "mc_dd_p95_pct": round(mc_p.dd_pct_p95, 2),
                    "mc_dd_p99_pct": round(mc_p.dd_pct_p99, 2),
                }
            )

    # =========================================================================
    # ETAPA B — DESBLOQUEIO ÚNICO DO HOLDOUT 2026 (20%) COM FUNDING REAL BITGET
    # =========================================================================
    holdout_audit_rows: list[dict[str, Any]] = []
    holdout_bars_by_tf: dict[str, dict[str, tuple[OHLCVBar, ...]]] = {"1H": {}, "2H": {}}
    holdout_start_idx_by_tf: dict[str, dict[str, int]] = {"1H": {}, "2H": {}}

    for sym in sorted(full_series):
        for tf in ("1H", "2H"):
            split = splits_map[(sym, tf)]
            if split.holdout_unlock_count != 0 or not split.holdout_is_untouched:
                raise RuntimeError(f"Holdout seal broken prior to single-use unlock: {sym} {tf}")
            holdout_bars = split.unlock_holdout_for_final_test()
            if split.holdout_unlock_count != 1:
                raise RuntimeError(f"Expected holdout_unlock_count == 1 for {sym} {tf}")
            holdout_bars_by_tf[tf][sym] = holdout_bars
            holdout_start_idx_by_tf[tf][sym] = len(split.calibration_bars)

            h_start_ms = holdout_bars[0].timestamp_ms
            h_end_ms = holdout_bars[-1].timestamp_ms
            h_funding = [
                e for e in funding_map.get(sym, ()) if h_start_ms <= e.timestamp_ms <= h_end_ms
            ]
            expected_8h = max(1, (h_end_ms - h_start_ms) // EIGHT_HOURS_MS)
            cov_pct = min(100.0, round(100.0 * len(h_funding) / expected_8h, 2))
            holdout_audit_rows.append(
                {
                    "symbol": sym,
                    "timeframe": tf,
                    "holdout_bars": len(holdout_bars),
                    "holdout_start_utc": _ms_to_iso(h_start_ms),
                    "holdout_end_utc": _ms_to_iso(h_end_ms),
                    "holdout_unlock_count": split.holdout_unlock_count,
                    "real_funding_events": len(h_funding),
                    "real_funding_coverage_pct": cov_pct,
                }
            )

    stage_b_market_wide: list[dict[str, Any]] = []
    stage_b_portfolio: list[dict[str, Any]] = []

    for arm, tf in finalists:
        # Gera sinais causais com warmup da série completa e recorta estritamente para o holdout
        holdout_slice_mw: dict[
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
            h_idx = holdout_start_idx_by_tf[tf][sym]
            full_entries, _ = _generate_filtered_signals(arm, full_bars, macro_4h)
            h_bars, h_entries = _slice_entries_for_subwindow(
                full_entries, full_bars, h_idx, len(full_bars)
            )
            h_start_ms = h_bars[0].timestamp_ms
            h_end_ms = h_bars[-1].timestamp_ms
            h_funding = tuple(
                e for e in funding_map.get(sym, ()) if h_start_ms <= e.timestamp_ms <= h_end_ms
            )
            holdout_slice_mw[sym] = (contracts[sym], h_bars, h_entries, h_funding)
            # Para o simulador de carteira, passamos as barras do holdout (warmup 4H preservado)
            holdout_assets_port[sym] = (contracts[sym], h_bars, macro_4h)
            holdout_funding_by_sym[sym] = h_funding

        mw_h = _evaluate_market_wide_slice(
            arm=arm,
            timeframe=tf,
            profile_unc=profile_unc,
            per_symbol_slice=holdout_slice_mw,
            cost_model=cost_model,
        )
        mw_h_clean = {k: v for k, v in mw_h.items() if k != "all_trade_pnls"}
        mw_h_clean["insufficient_evidence"] = mw_h_clean["total_trades"] < 30
        stage_b_market_wide.append(mw_h_clean)

        for prof in port_profiles:
            p_h = simulate_multi_asset_portfolio(
                arm=arm,
                timeframe=tf,
                profile=prof,
                assets_data=holdout_assets_port,
                cost_model=cost_model,
                tie_breaker=selected_tb,
                funding_events_by_symbol=holdout_funding_by_sym,
            )
            p_h["insufficient_evidence"] = p_h["trades_closed"] < 30
            stage_b_portfolio.append(p_h)

    # Exporta relatórios CSV e JSON reproduzíveis
    out_dir = settings.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_csv(out_dir / "stage_a_tie_breakers.csv", stage_a_tie_breakers)
    (out_dir / "stage_a_tie_breakers.json").write_text(
        json.dumps(stage_a_tie_breakers, indent=2), encoding="utf-8"
    )
    _write_csv(out_dir / "stage_a_walkforward_sensitivity_mc.csv", stage_a_robustness)
    (out_dir / "stage_a_walkforward_sensitivity_mc.json").write_text(
        json.dumps(stage_a_robustness, indent=2), encoding="utf-8"
    )
    _write_csv(out_dir / "stage_b_holdout_market_wide.csv", stage_b_market_wide)
    (out_dir / "stage_b_holdout_market_wide.json").write_text(
        json.dumps(stage_b_market_wide, indent=2), encoding="utf-8"
    )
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
        "finalists": [f"{a.arm_id}|{tf}" for a, tf in finalists],
        "macro_regime_filter": "4H_EMA200_CAUSAL",
        "window_utc": {
            "start": _ms_to_iso(settings.start_ms),
            "end_exclusive": _ms_to_iso(settings.end_ms),
        },
        "selected_causal_tie_breaker": selected_tb,
        "tie_breaker_selection_rationale": tb_rationale,
        "holdout_single_use_verified": all_single_use_ok,
        "holdout_series_unlocked": len(holdout_audit_rows),
        "holdout_mean_real_funding_coverage_pct": mean_funding_cov,
        "mc_simulations": settings.mc_simulations,
        "wf_folds": settings.wf_folds,
        "parameters_hash": compute_parameters_hash(
            {
                "finalists": [f"{a.arm_id}|{tf}" for a, tf in finalists],
                "tie_breakers": list(TIE_BREAKERS),
                "selected_tie_breaker": selected_tb,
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
        "stage_a_tie_breakers": stage_a_tie_breakers,
        "stage_a_robustness": stage_a_robustness,
        "stage_b_market_wide": stage_b_market_wide,
        "stage_b_portfolio": stage_b_portfolio,
        "holdout_audit_rows": holdout_audit_rows,
    }
