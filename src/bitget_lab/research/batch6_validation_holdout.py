"""Fechamento do Lote 6: Validação Etapa A (holdout selado) + Holdout Uso Único (Etapa B).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; somente endpoints públicos read-only (zero API keys).
- Isolamento absoluto do bitget-ai-trader; zero alteração em paper_c43_short_2h_scanner.yml
  nem na branch paper-state/c43-short-2h.
- Parâmetros congelados (4H_EMA200_CAUSAL, tie_breaker = "volume_24h", ATR 2.0x / TP 2.0R)
  para os 4 finalistas que passaram tanto no agregado das 50 moedas quanto no scanner real de
  2 slots (reference_20_5x e reference_50_5x):
    * S53_SHORT_ATR2R | 2H
    * C09_SHORT_2R | 2H
    * S43_SHORT_ATR2R | 2H
    * S53_SHORT_ATR2R | 1H
- Etapa A (calibração 80%, holdout 100% SELADO):
    * Walk-forward causal (4 folds OOS nos últimos 75% da calibração).
    * Sensibilidade de vizinhos: target_r_multiple = (1.5, 2.0, 2.5) e
      atr_multiplier = (1.5, 2.0, 2.5).
    * Monte Carlo de drawdown (1.000 simulações) no agregado das 50 moedas e nas 2 carteiras.
- Etapa B (uso único):
    * Desbloqueia o holdout final de 20% (~2026-09-07 a 2026-12-25 UTC) UMA ÚNICA VEZ via
      `unlock_holdout_for_final_test()` (`holdout_unlock_count == 1`), usando funding real da
      Bitget + estresse conservador de 0,01% e 0,03%/8h.
"""

from __future__ import annotations

import json
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import AccountProfile, load_lab_config
from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.engine import EntrySignal, FundingEvent, OHLCVBar
from bitget_lab.metrics import (
    bootstrap_trade_drawdown,
    compute_parameters_hash,
    resolve_git_commit_sha,
    split_dataset_chronologically,
)
from bitget_lab.research.batch3_altcoins import _collect_symbol_series, _derive_batch3_profiles
from bitget_lab.research.batch4_market_wide import (
    FixedStrategyArm,
    TieBreakerMode,
    _generate_filtered_signals,
    load_universe_symbols,
    simulate_multi_asset_portfolio,
)
from bitget_lab.research.batch4_validation_holdout import (
    Batch4ValHoldoutSettings,
    _evaluate_market_wide_slice,
    _funding_window,
    _ms_to_iso,
    _slice_entries_for_subwindow,
    _write_csv,
    collect_batch4_validation_shard,
)
from bitget_lab.research.batch6_new_templates import BATCH6_STRATEGIES, SPLIT_CONFIG_60_20_20
from bitget_lab.research.robustness_batch1 import EIGHT_HOURS_MS
from bitget_lab.risk import ContractSpec, CostModelConfig, StopModelConfig

DATA_SOURCE = "bitget_public_v2_real_50_universe_batch6_val_holdout"
FROZEN_TIE_BREAKER: TieBreakerMode = "volume_24h"
_ARMS_BY_ID: dict[str, FixedStrategyArm] = {a.arm_id: a for a in BATCH6_STRATEGIES}

BATCH6_FINALISTS: tuple[tuple[FixedStrategyArm, str], ...] = (
    (_ARMS_BY_ID["S53_SHORT_ATR2R"], "2H"),
    (_ARMS_BY_ID["C09_SHORT_2R"], "2H"),
    (_ARMS_BY_ID["S43_SHORT_ATR2R"], "2H"),
    (_ARMS_BY_ID["S53_SHORT_ATR2R"], "1H"),
)


@dataclass(frozen=True)
class _NeighborArm(FixedStrategyArm):
    """Braço auxiliar para testar vizinhos de ATR multiplier sem alterar FixedStrategyArm."""

    atr_multiplier: float = 2.0

    @property
    def stop_config(self) -> StopModelConfig:
        if self.stop_mode == "structural":
            return StopModelConfig(mode="structural", structural_buffer_atr=0.10)
        return StopModelConfig(mode="atr", atr_multiplier=self.atr_multiplier)


@dataclass(frozen=True)
class Batch6ValHoldoutSettings:
    """Parâmetros da rodada de fechamento (Etapa A + Etapa B) do Lote 6."""

    start_ms: int
    end_ms: int
    universe_csv: Path = Path("reports/lote_empirico_4_probe/eligible_universe_18m.csv")
    output_dir: Path = Path("reports/lote_6_validacao_holdout")
    cache_dir: Path = Path("data_cache")
    tie_breaker: TieBreakerMode = FROZEN_TIE_BREAKER
    mc_simulations: int = 1000
    wf_folds: int = 4
    neighbor_r_multiples: tuple[float, ...] = (1.5, 2.0, 2.5)
    neighbor_atr_multipliers: tuple[float, ...] = (1.5, 2.0, 2.5)
    request_interval_seconds: float = 0.12

    def as_batch4_settings(self) -> Batch4ValHoldoutSettings:
        return Batch4ValHoldoutSettings(
            start_ms=self.start_ms,
            end_ms=self.end_ms,
            universe_csv=self.universe_csv,
            output_dir=self.output_dir,
            cache_dir=self.cache_dir,
            mc_simulations=self.mc_simulations,
            wf_folds=self.wf_folds,
            neighbor_r_multiples=self.neighbor_r_multiples,
            request_interval_seconds=self.request_interval_seconds,
        )


def collect_batch6_validation_shard(
    *,
    shard_index: int,
    num_shards: int,
    settings: Batch6ValHoldoutSettings,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Reutiliza coleta pública read-only (1H, 4H market+mark, contratos, funding real 130d)."""
    return collect_batch4_validation_shard(
        shard_index=shard_index,
        num_shards=num_shards,
        settings=settings.as_batch4_settings(),
        client=client,
    )


def _neighbor_arm(base: FixedStrategyArm, *, target_r: float, atr_mult: float) -> _NeighborArm:
    return _NeighborArm(
        arm_id=base.arm_id,
        strategy_id=base.strategy_id,
        side_mode=base.side_mode,
        stop_mode=base.stop_mode,
        macro_ema_period=base.macro_ema_period,
        target_r_multiple=target_r,
        atr_multiplier=atr_mult,
    )


def run_batch6_validation_and_holdout(
    *,
    settings: Batch6ValHoldoutSettings,
    finalists: Sequence[tuple[FixedStrategyArm, str]] = BATCH6_FINALISTS,
    client: BitgetPublicClient | None = None,
    data_source: str = DATA_SOURCE,
    timeframes: tuple[str, ...] = ("1H", "2H"),
    port_profiles_override: Sequence[AccountProfile] | None = None,
) -> dict[str, Any]:
    """Executa Etapa A (calibração 80%, holdout selado) e Etapa B (holdout 20% uso único)."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")

    config = load_lab_config()
    profile_unc = config.account_profiles["research_unconstrained"]
    ref_20_5x, ref_50_5x = _derive_batch3_profiles(config.account_profiles["reference_baseline"])
    port_profiles = (
        tuple(port_profiles_override)
        if port_profiles_override is not None
        else (ref_20_5x, ref_50_5x)
    )
    cost_model = CostModelConfig()
    tb = settings.tie_breaker

    cache = MarketDataCache(settings.cache_dir)
    api = client or BitgetPublicClient(
        cache=cache, request_interval_seconds=settings.request_interval_seconds
    )
    all_symbols = load_universe_symbols(settings.universe_csv)
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    f_start, f_end = _funding_window(settings.as_batch4_settings())

    # 1. Carrega séries 1H, 2H (agregado 1H UTC), 4H e funding real por símbolo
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
            timeframes=timeframes,
        )
        full_series[sym] = series_map
        macro_4h_map[sym] = series_map["4H"]
        funding_map[sym] = api.fetch_funding_history(
            symbol=sym, start_ms=f_start, end_ms=f_end, use_cache=True
        )
        for tf in timeframes:
            split = split_dataset_chronologically(series_map[tf], config=SPLIT_CONFIG_60_20_20)
            if not split.holdout_is_untouched or split.holdout_unlock_count != 0:
                raise RuntimeError(f"Holdout already unlocked before Stage A for {sym} {tf}.")
            splits_map[(sym, tf)] = split

    # =========================================================================
    # ETAPA A — CALIBRAÇÃO (80%), HOLDOUT 100% SELADO
    # =========================================================================
    cal_assets_by_tf: dict[
        str, dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...], tuple[OHLCVBar, ...]]]
    ] = {tf: {} for tf in timeframes}
    for sym in sorted(full_series):
        for tf in timeframes:
            cal_bars = splits_map[(sym, tf)].calibration_bars
            cut = cal_bars[-1].close_timestamp_ms
            macro_cal = tuple(b for b in macro_4h_map[sym] if b.close_timestamp_ms <= cut)
            cal_assets_by_tf[tf][sym] = (contracts[sym], cal_bars, macro_cal)

    stage_a_wf_folds: list[dict[str, Any]] = []
    stage_a_sensitivity: list[dict[str, Any]] = []
    stage_a_robustness: list[dict[str, Any]] = []

    for arm, tf in finalists:
        assets_cal = cal_assets_by_tf[tf]
        cal_signals_map: dict[str, list[EntrySignal]] = {}
        full_cal_slice: dict[
            str,
            tuple[ContractSpec, tuple[OHLCVBar, ...], list[EntrySignal], Sequence[FundingEvent]],
        ] = {}
        for sym, (contract, cal_bars, macro_cal) in assets_cal.items():
            entries, _ = _generate_filtered_signals(arm, cal_bars, macro_cal)
            cal_signals_map[sym] = entries
            full_cal_slice[sym] = (contract, cal_bars, entries, ())

        # Base market-wide na calibração + Monte Carlo (1.000 simulações)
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

        # Walk-forward causal (4 folds OOS nos últimos 75% da calibração)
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
            for sym, (contract, cal_bars, macro_cal) in assets_cal.items():
                n_b = len(cal_bars)
                i0 = int(n_b * frac_s)
                i1 = int(n_b * frac_e)
                sub_b, sub_e = _slice_entries_for_subwindow(cal_signals_map[sym], cal_bars, i0, i1)
                fold_slice_mw[sym] = (contract, sub_b, sub_e, ())
                fold_assets_port[sym] = (contract, sub_b, macro_cal)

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
            stage_a_wf_folds.append(
                {
                    "scope": "market_wide_50",
                    "arm_id": arm.arm_id,
                    "timeframe": tf,
                    "fold": fold_idx + 1,
                    "frac_start": round(frac_s, 4),
                    "frac_end": round(frac_e, 4),
                    "trades": f_mw["total_trades"],
                    "pct_symbols_positive": f_mw["pct_symbols_positive"],
                    "net_return_pct": f_mw["mean_net_return_pct"],
                    "profit_factor": f_mw["aggregate_profit_factor"],
                    "expectancy_r": f_mw["expectancy_r"],
                    "total_net_usdt": f_mw["total_net_usdt"],
                }
            )

            for prof in port_profiles:
                f_port = simulate_multi_asset_portfolio(
                    arm=arm,
                    timeframe=tf,
                    profile=prof,
                    assets_data=fold_assets_port,
                    cost_model=cost_model,
                    tie_breaker=tb,
                )
                if f_port["net_return_usdt"] > 0.0:
                    wf_port_pos[prof.id] += 1
                wf_port_rets[prof.id].append(float(f_port["net_return_pct"]))
                stage_a_wf_folds.append(
                    {
                        "scope": prof.id,
                        "arm_id": arm.arm_id,
                        "timeframe": tf,
                        "fold": fold_idx + 1,
                        "frac_start": round(frac_s, 4),
                        "frac_end": round(frac_e, 4),
                        "trades": f_port["trades_closed"],
                        "pct_symbols_positive": None,
                        "net_return_pct": f_port["net_return_pct"],
                        "profit_factor": f_port["profit_factor"],
                        "expectancy_r": f_port["expectancy_r"],
                        "total_net_usdt": f_port["net_return_usdt"],
                    }
                )

        # Sensibilidade de vizinhos: eixo R (ATR fixo 2.0x) e eixo ATR (R fixo 2.0)
        neighbor_configs: list[tuple[str, float, float]] = []
        for r_mult in settings.neighbor_r_multiples:
            neighbor_configs.append(("target_r", r_mult, 2.0))
        for atr_mult in settings.neighbor_atr_multipliers:
            if atr_mult != 2.0:
                neighbor_configs.append(("atr_mult", 2.0, atr_mult))

        sens_mw_r: dict[float, float] = {}
        sens_mw_atr: dict[float, float] = {}
        sens_port_r: dict[str, dict[float, float]] = {p.id: {} for p in port_profiles}
        sens_port_atr: dict[str, dict[float, float]] = {p.id: {} for p in port_profiles}

        for axis, r_mult, atr_mult in neighbor_configs:
            n_arm = _neighbor_arm(arm, target_r=r_mult, atr_mult=atr_mult)
            n_mw = _evaluate_market_wide_slice(
                arm=n_arm,
                timeframe=tf,
                profile_unc=profile_unc,
                per_symbol_slice=full_cal_slice,
                cost_model=cost_model,
            )
            if axis == "target_r":
                sens_mw_r[r_mult] = float(n_mw["mean_net_return_pct"])
            if r_mult == 2.0:
                sens_mw_atr[atr_mult] = float(n_mw["mean_net_return_pct"])
            stage_a_sensitivity.append(
                {
                    "scope": "market_wide_50",
                    "arm_id": arm.arm_id,
                    "timeframe": tf,
                    "axis": axis,
                    "target_r_multiple": r_mult,
                    "atr_multiplier": atr_mult,
                    "trades": n_mw["total_trades"],
                    "pct_symbols_positive": n_mw["pct_symbols_positive"],
                    "net_return_pct": n_mw["mean_net_return_pct"],
                    "profit_factor": n_mw["aggregate_profit_factor"],
                    "expectancy_r": n_mw["expectancy_r"],
                }
            )
            for prof in port_profiles:
                n_port = simulate_multi_asset_portfolio(
                    arm=n_arm,
                    timeframe=tf,
                    profile=prof,
                    assets_data=assets_cal,
                    cost_model=cost_model,
                    tie_breaker=tb,
                )
                if axis == "target_r":
                    sens_port_r[prof.id][r_mult] = float(n_port["net_return_pct"])
                if r_mult == 2.0:
                    sens_port_atr[prof.id][atr_mult] = float(n_port["net_return_pct"])
                stage_a_sensitivity.append(
                    {
                        "scope": prof.id,
                        "arm_id": arm.arm_id,
                        "timeframe": tf,
                        "axis": axis,
                        "target_r_multiple": r_mult,
                        "atr_multiplier": atr_mult,
                        "trades": n_port["trades_closed"],
                        "pct_symbols_positive": None,
                        "net_return_pct": n_port["net_return_pct"],
                        "profit_factor": n_port["profit_factor"],
                        "expectancy_r": n_port["expectancy_r"],
                    }
                )

        mw_isolated = sens_mw_r.get(2.0, 0.0) > 0.0 and all(
            sens_mw_r[r] <= 0.0 for r in settings.neighbor_r_multiples if r != 2.0
        )
        stage_a_robustness.append(
            {
                "scope": "market_wide_50",
                "arm_id": arm.arm_id,
                "timeframe": tf,
                "tie_breaker": "unconstrained",
                "trades_cal": mw_cal["total_trades"],
                "cal_pct_symbols_positive": mw_cal["pct_symbols_positive"],
                "cal_net_return_pct": mw_cal["mean_net_return_pct"],
                "cal_pf": mw_cal["aggregate_profit_factor"],
                "cal_expectancy_r": mw_cal["expectancy_r"],
                "wf_folds_positive": f"{wf_mw_pos}/{settings.wf_folds}",
                "wf_pct_positive": round(100.0 * wf_mw_pos / settings.wf_folds, 1),
                "wf_mean_pf_or_ret": round(statistics.fmean(wf_mw_pfs), 4) if wf_mw_pfs else None,
                "sens_1_5R_ret_pct": sens_mw_r.get(1.5),
                "sens_2_0R_ret_pct": sens_mw_r.get(2.0),
                "sens_2_5R_ret_pct": sens_mw_r.get(2.5),
                "sens_atr_1_5_ret_pct": sens_mw_atr.get(1.5),
                "sens_atr_2_5_ret_pct": sens_mw_atr.get(2.5),
                "is_isolated_spike": mw_isolated,
                "mc_dd_p50_pct": round(mc_mw.dd_pct_p50, 2),
                "mc_dd_p95_pct": round(mc_mw.dd_pct_p95, 2),
                "mc_dd_p99_pct": round(mc_mw.dd_pct_p99, 2),
            }
        )

        # Carteiras reais (reference_20_5x e reference_50_5x) + Monte Carlo
        for prof in port_profiles:
            p_cal = simulate_multi_asset_portfolio(
                arm=arm,
                timeframe=tf,
                profile=prof,
                assets_data=assets_cal,
                cost_model=cost_model,
                tie_breaker=tb,
                include_trade_pnls=True,
            )
            mc_p = bootstrap_trade_drawdown(
                p_cal["closed_pnls"],
                initial_capital_usdt=prof.capital_usdt,
                n_simulations=settings.mc_simulations,
                mode="permutation",
                seed=42,
            )
            sp_r = sens_port_r[prof.id]
            sp_a = sens_port_atr[prof.id]
            p_isolated = sp_r.get(2.0, 0.0) > 0.0 and all(
                sp_r[r] <= 0.0 for r in settings.neighbor_r_multiples if r != 2.0
            )
            stage_a_robustness.append(
                {
                    "scope": prof.id,
                    "arm_id": arm.arm_id,
                    "timeframe": tf,
                    "tie_breaker": tb,
                    "trades_cal": p_cal["trades_closed"],
                    "cal_pct_symbols_positive": None,
                    "cal_net_return_pct": p_cal["net_return_pct"],
                    "cal_pf": p_cal["profit_factor"],
                    "cal_expectancy_r": p_cal["expectancy_r"],
                    "wf_folds_positive": f"{wf_port_pos[prof.id]}/{settings.wf_folds}",
                    "wf_pct_positive": round(100.0 * wf_port_pos[prof.id] / settings.wf_folds, 1),
                    "wf_mean_pf_or_ret": round(statistics.fmean(wf_port_rets[prof.id]), 2),
                    "sens_1_5R_ret_pct": sp_r.get(1.5),
                    "sens_2_0R_ret_pct": sp_r.get(2.0),
                    "sens_2_5R_ret_pct": sp_r.get(2.5),
                    "sens_atr_1_5_ret_pct": sp_a.get(1.5),
                    "sens_atr_2_5_ret_pct": sp_a.get(2.5),
                    "is_isolated_spike": p_isolated,
                    "mc_dd_p50_pct": round(mc_p.dd_pct_p50, 2),
                    "mc_dd_p95_pct": round(mc_p.dd_pct_p95, 2),
                    "mc_dd_p99_pct": round(mc_p.dd_pct_p99, 2),
                }
            )

    # =========================================================================
    # ETAPA B — DESBLOQUEIO ÚNICO DO HOLDOUT FINAL (20%) COM FUNDING REAL BITGET
    # =========================================================================
    holdout_audit_rows: list[dict[str, Any]] = []
    holdout_start_idx_by_tf: dict[str, dict[str, int]] = {tf: {} for tf in timeframes}

    for sym in sorted(full_series):
        for tf in timeframes:
            split = splits_map[(sym, tf)]
            if split.holdout_unlock_count != 0 or not split.holdout_is_untouched:
                raise RuntimeError(f"Holdout seal broken prior to single-use unlock: {sym} {tf}")
            holdout_bars = split.unlock_holdout_for_final_test()
            if split.holdout_unlock_count != 1:
                raise RuntimeError(f"Expected holdout_unlock_count == 1 for {sym} {tf}")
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
                tie_breaker=tb,
                funding_events_by_symbol=holdout_funding_by_sym,
            )
            p_h["insufficient_evidence"] = p_h["trades_closed"] < 30
            stage_b_portfolio.append(p_h)

    # Exporta CSV/JSON reproduzíveis
    out_dir = settings.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    for fname, data in (
        ("stage_a_walkforward_folds", stage_a_wf_folds),
        ("stage_a_sensitivity", stage_a_sensitivity),
        ("stage_a_walkforward_sensitivity_mc", stage_a_robustness),
        ("stage_b_holdout_market_wide", stage_b_market_wide),
        ("stage_b_holdout_portfolio", stage_b_portfolio),
    ):
        _write_csv(out_dir / f"{fname}.csv", data)
        (out_dir / f"{fname}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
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
        "data_source": data_source,
        "git_commit_sha": resolve_git_commit_sha(),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "symbols_count": len(full_series),
        "finalists": [f"{a.arm_id}|{tf}" for a, tf in finalists],
        "macro_regime_filter": "4H_EMA200_CAUSAL",
        "tie_breaker": tb,
        "split_ratios": {"train": 0.60, "validation": 0.20, "holdout": 0.20},
        "window_utc": {
            "start": _ms_to_iso(settings.start_ms),
            "end_exclusive": _ms_to_iso(settings.end_ms),
        },
        "holdout_single_use_verified": all_single_use_ok,
        "holdout_series_unlocked": len(holdout_audit_rows),
        "holdout_mean_real_funding_coverage_pct": mean_funding_cov,
        "mc_simulations": settings.mc_simulations,
        "wf_folds": settings.wf_folds,
        "neighbor_r_multiples": list(settings.neighbor_r_multiples),
        "neighbor_atr_multipliers": list(settings.neighbor_atr_multipliers),
        "parameters_hash": compute_parameters_hash(
            {
                "finalists": [f"{a.arm_id}|{tf}" for a, tf in finalists],
                "tie_breaker": tb,
                "neighbor_r_multiples": list(settings.neighbor_r_multiples),
                "neighbor_atr_multipliers": list(settings.neighbor_atr_multipliers),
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
        "stage_a_wf_folds": stage_a_wf_folds,
        "stage_a_sensitivity": stage_a_sensitivity,
        "stage_a_robustness": stage_a_robustness,
        "stage_b_market_wide": stage_b_market_wide,
        "stage_b_portfolio": stage_b_portfolio,
        "holdout_audit_rows": holdout_audit_rows,
    }
