"""Lote Empírico 6: 12 novos templates inéditos + C43_LONG_2R em 50 moedas (1H/2H).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; somente endpoints públicos read-only (zero API keys).
- Isolamento absoluto do bitget-ai-trader e sem tocar no scanner C43_SHORT_2R | 2H nem em
  paper-state/c43-short-2h.
- Zero recalibração por moeda: 13 braços direcionais (7 LONG + 6 SHORT) com parâmetros congelados
  (ATR 2.0x / TP 2.0R) em todo o universo de 50 moedas de eligible_universe_18m.csv.
- 2H é agregado exclusivamente de candles 1H fechados em UTC; filtro causal 4H_EMA200_CAUSAL e
  braço MTF S69 usam exclusivamente candles 4H já fechados (zero look-ahead).
- Desempate causal de carteira congelado em tie_breaker = "volume_24h".
- Split cronológico 60% / 20% / 20% mantendo o holdout final (~2026-09-07 a 2026-12-25) 100%
  SELADO (holdout_is_untouched == True, holdout_unlock_count == 0).
"""

from __future__ import annotations

import json
import statistics
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import load_lab_config
from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.engine import ExecutionConfig, OHLCVBar, SimulatedExecutionEngine
from bitget_lab.metrics import (
    ChronologicalSplitConfig,
    compute_parameters_hash,
    compute_performance_metrics,
    resolve_git_commit_sha,
    split_dataset_chronologically,
)
from bitget_lab.research.batch3_altcoins import _collect_symbol_series, _derive_batch3_profiles
from bitget_lab.research.batch4_market_wide import (
    FixedStrategyArm,
    _generate_filtered_signals,
    _iso,
    _write_csv,
    _write_json,
    simulate_multi_asset_portfolio,
)
from bitget_lab.research.robustness_batch1 import _synthetic_8h_funding
from bitget_lab.risk import ContractSpec

DATA_SOURCE = "bitget_public_v2_real_50_universe_batch6"
BATCH6_TIMEFRAMES: tuple[str, ...] = ("1H", "2H")
BATCH6_TIE_BREAKER = "volume_24h"
SPLIT_CONFIG_60_20_20 = ChronologicalSplitConfig(
    train_ratio=0.60,
    validation_ratio=0.20,
    test_ratio=0.20,
    lock_holdout_single_use=True,
)

# 12 novos templates aprovados no PLANO_LOTE_EMPIRICO_6.md + C43_LONG_2R (controle simétrico)
BATCH6_STRATEGIES: tuple[FixedStrategyArm, ...] = (
    # Bloco A — Médias / Rompimento / MTF (LONG)
    FixedStrategyArm("S19_LONG_ATR2R", "S19", "LONG", "native_atr"),
    FixedStrategyArm("S56_LONG_ATR2R", "S56", "LONG", "native_atr"),
    FixedStrategyArm("S69_LONG_ATR2R", "S69", "LONG", "native_atr"),
    # Bloco B — Candles / Price Action (LONG)
    FixedStrategyArm("C08_LONG_2R", "C08", "LONG", "native_atr"),
    FixedStrategyArm("C50_LONG_2R", "C50", "LONG", "native_atr"),
    FixedStrategyArm("C46_LONG_2R", "C46", "LONG", "native_atr"),
    # Controle simétrico ao campeão C43_SHORT_2R | 2H
    FixedStrategyArm("C43_LONG_2R", "C43", "LONG", "native_atr"),
    # Bloco A — RSI / Volatilidade / Volume (SHORT)
    FixedStrategyArm("S43_SHORT_ATR2R", "S43", "SHORT", "native_atr"),
    FixedStrategyArm("S53_SHORT_ATR2R", "S53", "SHORT", "native_atr"),
    FixedStrategyArm("S65_SHORT_ATR2R", "S65", "SHORT", "native_atr"),
    # Bloco B — Candles / Price Action (SHORT)
    FixedStrategyArm("C21_SHORT_2R", "C21", "SHORT", "native_atr"),
    FixedStrategyArm("C42_SHORT_2R", "C42", "SHORT", "native_atr"),
    FixedStrategyArm("C09_SHORT_2R", "C09", "SHORT", "native_atr"),
)


@dataclass(frozen=True)
class Batch6Settings:
    """Parâmetros reprodutíveis do Lote Empírico 6."""

    start_ms: int
    end_ms: int
    symbols: tuple[str, ...]
    timeframes: tuple[str, ...] = BATCH6_TIMEFRAMES
    tie_breaker: str = BATCH6_TIE_BREAKER
    output_dir: str = "reports/lote_empirico_6"
    cache_dir: str = "data_cache"


def _trade_r_sum(closed_positions: Sequence[Any]) -> float:
    total = 0.0
    for pos in closed_positions:
        if getattr(pos, "initial_risk_usdt", 0.0) and pos.initial_risk_usdt > 0.0:
            total += pos.net_pnl_usdt / pos.initial_risk_usdt
    return total


def run_batch6_shard(
    *,
    shard_index: int,
    num_shards: int,
    settings: Batch6Settings,
    strategies: Sequence[FixedStrategyArm] = BATCH6_STRATEGIES,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Coleta + qualidade + split 60/20/20 (holdout selado) + avaliação dos 13 braços por shard."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("Live trading is permanently disabled.")

    shard_syms = tuple(
        sym for idx, sym in enumerate(settings.symbols) if idx % num_shards == shard_index
    )
    shard_out = Path(settings.output_dir) / "shards" / f"shard_{shard_index}"
    shard_out.mkdir(parents=True, exist_ok=True)

    cache = MarketDataCache(settings.cache_dir)
    client = client or BitgetPublicClient(cache=cache)
    prof_unc = load_lab_config().get_profile("research_unconstrained")
    contracts = {c.symbol: c for c in client.fetch_contracts()}

    quality_rows: list[dict[str, Any]] = []
    split_rows: list[dict[str, Any]] = []
    eval_rows: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    contracts_used: dict[str, dict[str, Any]] = {}
    planned = executed = failed = discarded = 0

    for sym in shard_syms:
        if sym not in contracts:
            for _tf in settings.timeframes:
                for _arm in strategies:
                    planned += 1
                    failed += 1
            errors.append({"symbol": sym, "timeframe": "ALL", "arm_id": "ALL", "error": "missing"})
            continue
        contract = contracts[sym]
        contracts_used[sym] = contract.model_dump(mode="json")

        series, q_rows = _collect_symbol_series(
            client=client,
            symbol=sym,
            start_ms=settings.start_ms,
            end_ms=settings.end_ms,
            timeframes=settings.timeframes,
        )
        quality_rows.extend(q_rows)

        for tf in settings.timeframes:
            bars_all = series[tf]
            if len(bars_all) < 100:
                for _arm in strategies:
                    planned += 1
                    discarded += 1
                continue

            sp = split_dataset_chronologically(bars_all, config=SPLIT_CONFIG_60_20_20)
            if not sp.holdout_is_untouched or sp.holdout_unlock_count != 0:
                raise RuntimeError(f"Holdout touched for {sym} {tf}!")
            cal_bars = sp.calibration_bars
            split_rows.append(
                {
                    "symbol": sym,
                    "timeframe": tf,
                    "total_bars": len(bars_all),
                    "train_bars": len(sp.train_bars),
                    "train_start_utc": _iso(sp.train_bars[0].timestamp_ms),
                    "train_end_utc": _iso(sp.train_bars[-1].close_timestamp_ms),
                    "validation_bars": len(sp.validation_bars),
                    "validation_start_utc": _iso(sp.validation_bars[0].timestamp_ms),
                    "validation_end_utc": _iso(sp.validation_bars[-1].close_timestamp_ms),
                    "calibration_bars": len(cal_bars),
                    "calibration_start_utc": _iso(cal_bars[0].timestamp_ms),
                    "calibration_end_utc": _iso(cal_bars[-1].close_timestamp_ms),
                    "holdout_bars": sp.holdout_bars_count,
                    "holdout_start_utc": _iso(sp.holdout_start_timestamp_ms),
                    "holdout_end_utc": _iso(bars_all[-1].close_timestamp_ms),
                    "holdout_is_untouched": sp.holdout_is_untouched,
                    "holdout_unlock_count": sp.holdout_unlock_count,
                }
            )

            cut = cal_bars[-1].close_timestamp_ms
            macro_4h = tuple(b for b in series["4H"] if b.close_timestamp_ms <= cut)
            engine = SimulatedExecutionEngine(
                contract=contract, profile=prof_unc, config=ExecutionConfig()
            )

            for arm in strategies:
                planned += 1
                try:
                    entries, exits = _generate_filtered_signals(arm, cal_bars, macro_4h)
                    sim = engine.run(cal_bars, entry_signals=entries, exit_signals=exits)
                    sf = None if arm.side_mode == "LONG_AND_SHORT" else arm.side_mode
                    m = compute_performance_metrics(
                        sim,
                        timeframe=tf,
                        bars_count=len(cal_bars),
                        side_filter=sf,
                        min_trades_threshold=30,
                    )

                    # Estresse conservador de funding (0.01% e 0.03%/8h)
                    st01_net = st03_net = m.net_return_usdt
                    for rate, is_001 in ((0.0001, True), (0.0003, False)):
                        signed = +rate if arm.side_mode == "LONG" else -rate
                        fe_st = _synthetic_8h_funding(
                            cal_bars[0].timestamp_ms, cal_bars[-1].close_timestamp_ms, signed
                        )
                        sim_st = engine.run(
                            cal_bars,
                            entry_signals=entries,
                            exit_signals=exits,
                            funding_events=fe_st,
                        )
                        m_st = compute_performance_metrics(
                            sim_st,
                            timeframe=tf,
                            bars_count=len(cal_bars),
                            side_filter=sf,
                            min_trades_threshold=30,
                        )
                        if is_001:
                            st01_net = m_st.net_return_usdt
                        else:
                            st03_net = m_st.net_return_usdt

                    closed_pos = [
                        p for p in sim.positions if not p.is_open and (sf is None or p.side == sf)
                    ]
                    gross_wins = sum(p.net_pnl_usdt for p in closed_pos if p.net_pnl_usdt > 0)
                    gross_losses = abs(
                        sum(p.net_pnl_usdt for p in closed_pos if p.net_pnl_usdt < 0)
                    )
                    r_sum = _trade_r_sum(closed_pos)

                    eval_rows.append(
                        {
                            "symbol": sym,
                            "timeframe": tf,
                            "arm_id": arm.arm_id,
                            "strategy_id": arm.strategy_id,
                            "side_mode": arm.side_mode,
                            "is_control_arm": arm.arm_id == "C43_LONG_2R",
                            "trades_total": m.trades_total,
                            "winning_trades": m.winning_trades,
                            "net_return_usdt": round(m.net_return_usdt, 4),
                            "net_return_pct": round(m.net_return_pct, 4),
                            "gross_return_usdt": round(m.gross_return_usdt, 4),
                            "fees_usdt": round(m.total_fees_usdt, 4),
                            "slippage_usdt": round(m.total_slippage_spread_usdt, 4),
                            "net_wins_sum_usdt": round(gross_wins, 4),
                            "net_losses_sum_usdt": round(gross_losses, 4),
                            "r_sum": round(r_sum, 6),
                            "profit_factor": (
                                round(m.profit_factor, 4) if m.profit_factor is not None else None
                            ),
                            "expectancy_r": round(m.expectancy_r, 4),
                            "win_rate_pct": round(m.win_rate_pct, 2),
                            "max_drawdown_pct": round(m.max_drawdown_pct, 4),
                            "stress_001_net_usdt": round(st01_net, 4),
                            "stress_003_net_usdt": round(st03_net, 4),
                        }
                    )
                    executed += 1
                except Exception as exc:
                    failed += 1
                    errors.append(
                        {"symbol": sym, "timeframe": tf, "arm_id": arm.arm_id, "error": str(exc)}
                    )

    assert planned == executed + failed + discarded
    payload = {
        "shard_index": shard_index,
        "symbols": list(shard_syms),
        "contracts": contracts_used,
        "counts": {
            "planned": planned,
            "executed": executed,
            "failed": failed,
            "discarded": discarded,
        },
        "errors": errors,
        "quality_rows": quality_rows,
        "split_rows": split_rows,
        "eval_rows": eval_rows,
    }
    _write_json(shard_out / "shard_result.json", payload)
    return payload


def run_batch6_aggregate_and_portfolio(
    *,
    num_shards: int,
    settings: Batch6Settings,
    strategies: Sequence[FixedStrategyArm] = BATCH6_STRATEGIES,
    client: BitgetPublicClient | None = None,
    data_source: str = DATA_SOURCE,
    control_arms: Sequence[str] = ("C43_LONG_2R",),
) -> dict[str, Any]:
    """Consolida os shards das 50 moedas e roda a simulação de carteira (volume_24h causal)."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("Live trading is permanently disabled.")

    out = Path(settings.output_dir)
    shards_dir = out / "shards"
    cache = MarketDataCache(settings.cache_dir)
    client = client or BitgetPublicClient(cache=cache)
    prof_ref = load_lab_config().get_profile("reference_baseline")
    p20, p50 = _derive_batch3_profiles(prof_ref)

    all_quality: list[dict[str, Any]] = []
    all_splits: list[dict[str, Any]] = []
    all_eval: list[dict[str, Any]] = []
    all_errors: list[dict[str, str]] = []
    contracts_map: dict[str, ContractSpec] = {}
    totals: Counter[str] = Counter()
    accounting_rows: list[dict[str, Any]] = []

    for idx in range(num_shards):
        p = shards_dir / f"shard_{idx}" / "shard_result.json"
        if not p.exists():
            raise FileNotFoundError(f"Missing shard artifact: {p}")
        data = json.loads(p.read_text(encoding="utf-8"))
        accounting_rows.append({"shard": f"shard_{idx}", **data["counts"]})
        totals.update(data["counts"])
        all_errors.extend(data.get("errors", []))
        all_quality.extend(data["quality_rows"])
        all_splits.extend(data["split_rows"])
        all_eval.extend(data["eval_rows"])
        for sym, c_dict in data["contracts"].items():
            contracts_map[sym] = ContractSpec.model_validate(c_dict)

    if any(
        not bool(r["holdout_is_untouched"]) or int(r["holdout_unlock_count"]) != 0
        for r in all_splits
    ):
        raise RuntimeError("Holdout invariant violated in shard split rows!")

    _write_csv(
        out / "data_quality_report.csv",
        [{k: v for k, v in q.items() if k != "gaps"} for q in all_quality],
    )
    _write_json(out / "data_quality_report.json", all_quality)
    _write_csv(out / "chronological_split.csv", all_splits)
    _write_csv(out / "accounting.csv", accounting_rows)
    _write_csv(out / "per_symbol_results.csv", all_eval)
    if all_errors:
        _write_json(out / "shard_errors.json", all_errors)

    # 1. Resumo agregado do mercado inteiro (research_unconstrained) por estratégia/TF
    market_summary: list[dict[str, Any]] = []
    for arm in strategies:
        for tf in settings.timeframes:
            sub = [r for r in all_eval if r["arm_id"] == arm.arm_id and r["timeframe"] == tf]
            if not sub:
                continue
            with_trades = [r for r in sub if r["trades_total"] > 0]
            pos_coins = sum(1 for r in with_trades if r["net_return_usdt"] > 0.0)
            pos_st01 = sum(1 for r in with_trades if r["stress_001_net_usdt"] > 0.0)
            pos_st03 = sum(1 for r in with_trades if r["stress_003_net_usdt"] > 0.0)
            tot_trades = sum(r["trades_total"] for r in sub)
            tot_wins_n = sum(r["winning_trades"] for r in sub)
            tot_wins_usdt = sum(r["net_wins_sum_usdt"] for r in sub)
            tot_losses_usdt = sum(r["net_losses_sum_usdt"] for r in sub)
            agg_pf = round(tot_wins_usdt / tot_losses_usdt, 4) if tot_losses_usdt > 0 else None
            # Expectativa em R ponderada por trade (fallback usa expectancy_r * trades se r_sum=0)
            tot_r = sum(float(r.get("r_sum", 0.0)) for r in sub)
            if tot_r == 0.0 and tot_trades > 0:
                tot_r = sum(float(r["expectancy_r"]) * int(r["trades_total"]) for r in sub)
            agg_exp_r = round(tot_r / tot_trades, 4) if tot_trades > 0 else 0.0
            rets = [r["net_return_pct"] for r in with_trades] or [0.0]
            per_coin_er = [float(r["expectancy_r"]) for r in with_trades] or [0.0]
            market_summary.append(
                {
                    "arm_id": arm.arm_id,
                    "strategy_id": arm.strategy_id,
                    "side_mode": arm.side_mode,
                    "is_control_arm": arm.arm_id == "C43_LONG_2R",
                    "timeframe": tf,
                    "symbols_evaluated": len(sub),
                    "symbols_with_trades": len(with_trades),
                    "pct_symbols_positive": round(100.0 * pos_coins / max(1, len(with_trades)), 1),
                    "pct_symbols_positive_st01": round(
                        100.0 * pos_st01 / max(1, len(with_trades)), 1
                    ),
                    "pct_symbols_positive_st03": round(
                        100.0 * pos_st03 / max(1, len(with_trades)), 1
                    ),
                    "total_trades_market": tot_trades,
                    "win_rate_pct": round(100.0 * tot_wins_n / max(1, tot_trades), 2),
                    "mean_net_return_pct": round(statistics.mean(rets), 2),
                    "median_net_return_pct": round(statistics.median(rets), 2),
                    "aggregate_profit_factor": agg_pf,
                    "expectancy_r": agg_exp_r,
                    "mean_expectancy_r_per_coin": round(statistics.mean(per_coin_er), 4),
                    "total_fees_usdt_unc": round(sum(r["fees_usdt"] for r in sub), 2),
                    "total_slippage_usdt_unc": round(sum(r["slippage_usdt"] for r in sub), 2),
                    "total_net_usdt_unc": round(sum(r["net_return_usdt"] for r in sub), 2),
                    "total_st01_usdt_unc": round(sum(r["stress_001_net_usdt"] for r in sub), 2),
                    "total_st03_usdt_unc": round(sum(r["stress_003_net_usdt"] for r in sub), 2),
                }
            )
    market_summary.sort(
        key=lambda r: (-r["pct_symbols_positive"], -(r["aggregate_profit_factor"] or 0.0))
    )
    _write_csv(out / "market_wide_summary.csv", market_summary)
    _write_json(out / "market_wide_summary.json", market_summary)

    # Breakdown LONG vs SHORT por TF (todos os 7 braços LONG vs 6 braços SHORT)
    side_summary: list[dict[str, Any]] = []
    for tf in settings.timeframes:
        for side in ("LONG", "SHORT"):
            sub = [r for r in market_summary if r["timeframe"] == tf and r["side_mode"] == side]
            if not sub:
                continue
            side_summary.append(
                {
                    "timeframe": tf,
                    "side_mode": side,
                    "arms_count": len(sub),
                    "positive_arms_pct_gt50": sum(
                        1 for r in sub if r["pct_symbols_positive"] > 50.0
                    ),
                    "mean_pct_symbols_positive": round(
                        statistics.mean(r["pct_symbols_positive"] for r in sub), 1
                    ),
                    "mean_aggregate_pf": round(
                        statistics.mean(
                            r["aggregate_profit_factor"]
                            for r in sub
                            if r["aggregate_profit_factor"] is not None
                        )
                        if any(r["aggregate_profit_factor"] is not None for r in sub)
                        else 0.0,
                        4,
                    ),
                    "mean_expectancy_r": round(statistics.mean(r["expectancy_r"] for r in sub), 4),
                    "total_trades_across_arms": sum(r["total_trades_market"] for r in sub),
                    "total_net_usdt_unc": round(sum(r["total_net_usdt_unc"] for r in sub), 2),
                }
            )
    _write_csv(out / "market_wide_side_breakdown.csv", side_summary)

    # 2. Carrega séries cacheadas da calibração (holdout 100% SELADO!) para carteira multi-ativo
    assets_by_tf: dict[
        str, dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...], tuple[OHLCVBar, ...]]]
    ] = {tf: {} for tf in settings.timeframes}
    for sym, contract in sorted(contracts_map.items()):
        series, _ = _collect_symbol_series(
            client=client,
            symbol=sym,
            start_ms=settings.start_ms,
            end_ms=settings.end_ms,
            timeframes=settings.timeframes,
        )
        for tf in settings.timeframes:
            bars_all = series[tf]
            if len(bars_all) < 100:
                continue
            sp = split_dataset_chronologically(bars_all, config=SPLIT_CONFIG_60_20_20)
            if not sp.holdout_is_untouched or sp.holdout_unlock_count != 0:
                raise RuntimeError("Holdout must remain sealed during Batch 6 portfolio sim!")
            cb = sp.calibration_bars
            cut = cb[-1].close_timestamp_ms
            macro_4h = tuple(b for b in series["4H"] if b.close_timestamp_ms <= cut)
            assets_by_tf[tf][sym] = (contract, cb, macro_4h)

    portfolio_rows: list[dict[str, Any]] = []
    for arm in strategies:
        for tf in settings.timeframes:
            for prof in (p20, p50):
                portfolio_rows.append(
                    simulate_multi_asset_portfolio(
                        arm=arm,
                        timeframe=tf,
                        profile=prof,
                        assets_data=assets_by_tf[tf],
                        tie_breaker=settings.tie_breaker,  # type: ignore[arg-type]
                    )
                )
    _write_csv(out / "portfolio_scanner_simulation.csv", portfolio_rows)
    _write_json(out / "portfolio_scanner_simulation.json", portfolio_rows)

    manifest = {
        "git_commit_sha": resolve_git_commit_sha(),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "data_source": data_source,
        "window_utc": {"start": _iso(settings.start_ms), "end_exclusive": _iso(settings.end_ms)},
        "split_ratios": {"train": 0.60, "validation": 0.20, "holdout": 0.20},
        "symbols_count": len(settings.symbols),
        "timeframes": list(settings.timeframes),
        "tie_breaker": settings.tie_breaker,
        "fixed_strategies": [a.arm_id for a in strategies],
        "long_arms_count": sum(1 for a in strategies if a.side_mode == "LONG"),
        "short_arms_count": sum(1 for a in strategies if a.side_mode == "SHORT"),
        "control_arms": list(control_arms),
        "macro_regime_filter": "4H_EMA200_CAUSAL",
        "holdout_final_unlocked": False,
        "holdout_all_untouched": all(bool(r["holdout_is_untouched"]) for r in all_splits),
        "accounting_totals": dict(totals),
        "accounting_ok": totals["planned"]
        == totals["executed"] + totals["failed"] + totals["discarded"],
        "parameters_hash": compute_parameters_hash(
            {
                "symbols": list(settings.symbols),
                "strategies": [a.arm_id for a in strategies],
                "timeframes": list(settings.timeframes),
                "tie_breaker": settings.tie_breaker,
                "split": "60/20/20",
            }
        ),
    }
    _write_json(out / "manifest.json", manifest)
    return manifest
