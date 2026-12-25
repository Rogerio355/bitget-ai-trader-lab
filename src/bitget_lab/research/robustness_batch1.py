"""Rodada de validação de robustez do Lote Empírico 1 (holdout final de 20% SELADO).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; somente endpoints públicos read-only (zero API keys).
- Holdout final (20%) NUNCA é desbloqueado (`holdout_is_untouched == True`).
- Sem produto cartesiano: StagedOptimizer testa estritamente 1 filtro causal por vez.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import AccountProfile, load_lab_config
from bitget_lab.data import (
    BitgetPublicClient,
    MarketDataCache,
    merge_mark_price_into_bars,
)
from bitget_lab.engine import (
    ExecutionConfig,
    FundingEvent,
    OHLCVBar,
    SimulatedExecutionEngine,
)
from bitget_lab.metrics import (
    PerformanceMetrics,
    RankingCriteriaConfig,
    analyze_parameter_sensitivity,
    bootstrap_positions_drawdown,
    compute_performance_metrics,
    compute_side_breakdown,
    resolve_git_commit_sha,
    split_dataset_chronologically,
)
from bitget_lab.risk import ContractSpec, ExitManagementConfig, StopModelConfig
from bitget_lab.strategies import (
    ALL_SINGLE_FILTERS,
    StagedOptimizationConfig,
    StagedOptimizer,
    StopExitCandidate,
    WalkForwardCandidate,
    WalkForwardConfig,
    WalkForwardRunner,
    apply_confluence_filters,
    generate_strategy_signals,
)

EIGHT_HOURS_MS = 8 * 3_600_000
DAY_MS = 86_400_000
TARGET_CANDIDATES: tuple[tuple[str, str], ...] = (
    ("S59", "LONG_AND_SHORT"),
    ("S04", "LONG_AND_SHORT"),
    ("C44", "LONG"),
)


@dataclass(frozen=True)
class RobustnessSettings:
    """Parâmetros reprodutíveis da rodada de validação de robustez."""

    start_ms: int
    end_ms: int
    probe_now_ms: int
    probe_days: int = 90
    mc_simulations: int = 1000
    mc_seed: int = 42
    wf_train_bars: int = 720
    wf_oos_bars: int = 240
    wf_step_bars: int = 240
    output_dir: str = "reports/validacao_lote_1"
    cache_dir: str = "data_cache"


def _iso(ms: int | None) -> str | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True, default=str), encoding="utf-8")


def _write_csv(path: Path, rows: Sequence[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fields: list[str] = []
    for r in rows:
        for k in r:
            if k not in fields:
                fields.append(k)
    with path.open("w", encoding="utf-8", newline="") as fp:
        w = csv.DictWriter(fp, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def _run_sim(
    *,
    strategy_id: str,
    side_mode: str,
    timeframe: str,
    bars: Sequence[OHLCVBar],
    contract: ContractSpec,
    profile: AccountProfile,
    stop_config: StopModelConfig | None = None,
    exit_config: ExitManagementConfig | None = None,
    funding_events: Sequence[FundingEvent] = (),
    filters: Sequence[str] = (),
) -> tuple[Any, PerformanceMetrics]:
    s_cfg = stop_config or StopModelConfig()
    e_cfg = exit_config or ExitManagementConfig()
    entry_sigs, exit_sigs = generate_strategy_signals(
        strategy_id=strategy_id,
        bars=bars,
        side_mode=side_mode,  # type: ignore[arg-type]
        stop_config=s_cfg,
        exit_config=e_cfg,
    )
    if filters:
        entry_sigs = apply_confluence_filters(entry_sigs, bars, filters)  # type: ignore[arg-type]
    engine = SimulatedExecutionEngine(contract=contract, profile=profile, config=ExecutionConfig())
    sim = engine.run(
        bars,
        entry_signals=entry_sigs,
        exit_signals=exit_sigs,
        funding_events=funding_events,
    )
    side_filter = None if side_mode == "LONG_AND_SHORT" else side_mode
    metrics = compute_performance_metrics(
        sim,
        timeframe=timeframe,
        bars_count=len(bars),
        side_filter=side_filter,  # type: ignore[arg-type]
        min_trades_threshold=30,
    )
    return sim, metrics


def _synthetic_8h_funding(
    start_ms: int, end_ms: int, signed_rate: float
) -> tuple[FundingEvent, ...]:
    """Gera liquidações determinísticas a cada 8h UTC (00:00, 08:00, 16:00)."""
    first = ((start_ms + EIGHT_HOURS_MS - 1) // EIGHT_HOURS_MS) * EIGHT_HOURS_MS
    return tuple(
        FundingEvent(timestamp_ms=ts, rate=signed_rate)
        for ts in range(first, end_ms, EIGHT_HOURS_MS)
    )


def _adverse_funding_stress_on_positions(
    *,
    sim: Any,
    bars: Sequence[OHLCVBar],
    adverse_rate_per_8h: float,
    initial_capital: float,
) -> dict[str, Any]:
    """Estresse 100% conservador: debita `adverse_rate_per_8h` em cada 8h UTC aberta."""
    closed = [p for p in sim.positions if not p.is_open]
    total_events = 0
    total_cost = 0.0
    stressed_pnls: list[float] = []
    for p in closed:
        exit_ts = p.exit_timestamp_ms or p.entry_timestamp_ms
        first = ((p.entry_timestamp_ms + EIGHT_HOURS_MS - 1) // EIGHT_HOURS_MS) * EIGHT_HOURS_MS
        events_count = 0
        if exit_ts > first:
            events_count = 1 + (exit_ts - 1 - first) // EIGHT_HOURS_MS
        # Preço de referência conservador: média entre entrada e preço de fechamento na saída
        exit_bar_idx = p.exit_bar if p.exit_bar is not None else p.entry_bar
        exit_px = (
            bars[min(exit_bar_idx, len(bars) - 1)].mark_close
            or bars[min(exit_bar_idx, len(bars) - 1)].close
        )
        ref_px = 0.5 * (p.entry_price + exit_px)
        cost = events_count * p.initial_qty * ref_px * adverse_rate_per_8h
        total_events += events_count
        total_cost += cost
        stressed_pnls.append(p.net_pnl_usdt - cost)

    net = sum(stressed_pnls)
    wins = sum(x for x in stressed_pnls if x > 0)
    losses = abs(sum(x for x in stressed_pnls if x < 0))
    pf = (wins / losses) if losses > 0 else (None if wins == 0 else float("inf"))
    # Drawdown sobre curva de saldo fechado pós-estresse
    eq = initial_capital
    peak = eq
    max_dd_pct = 0.0
    for pnl in stressed_pnls:
        eq += pnl
        peak = max(peak, eq)
        if peak > 0:
            max_dd_pct = max(max_dd_pct, 100.0 * (peak - eq) / peak)
    return {
        "trades_total": len(closed),
        "funding_settlements_hit": total_events,
        "adverse_funding_cost_usdt": round(total_cost, 6),
        "stressed_net_return_usdt": round(net, 6),
        "stressed_net_return_pct": round(100.0 * net / initial_capital, 4),
        "stressed_profit_factor": None if pf is None or pf == float("inf") else round(pf, 4),
        "stressed_expectancy_usdt": round(net / len(closed), 6) if closed else 0.0,
        "stressed_closed_max_dd_pct": round(max_dd_pct, 4),
        "survives_positive_net": net > 0.0 and (pf is None or pf > 1.0),
    }


def _probe_recent_funding(
    client: BitgetPublicClient,
    symbols: Sequence[str],
    *,
    now_ms: int,
    probe_days: int,
) -> list[dict[str, Any]]:
    """Sonda curta dos últimos N dias para confirmar janela real do endpoint de funding."""
    start_ms = now_ms - probe_days * DAY_MS
    rows: list[dict[str, Any]] = []
    for sym in symbols:
        events = client.fetch_funding_history(
            symbol=sym, start_ms=start_ms, end_ms=now_ms, use_cache=False
        )
        abs_rates = [abs(e.rate) for e in events]
        cut_30 = now_ms - 30 * DAY_MS
        cut_60 = now_ms - 60 * DAY_MS
        rows.append(
            {
                "symbol": sym,
                "probe_start_utc": _iso(start_ms),
                "probe_end_utc": _iso(now_ms),
                "events_90d": len(events),
                "events_60d": sum(1 for e in events if e.timestamp_ms >= cut_60),
                "events_30d": sum(1 for e in events if e.timestamp_ms >= cut_30),
                "oldest_event_utc": _iso(events[0].timestamp_ms) if events else None,
                "newest_event_utc": _iso(events[-1].timestamp_ms) if events else None,
                "mean_rate_pct": (
                    round(100.0 * sum(e.rate for e in events) / len(events), 6) if events else None
                ),
                "mean_abs_rate_pct": (
                    round(100.0 * sum(abs_rates) / len(abs_rates), 6) if abs_rates else None
                ),
                "max_abs_rate_pct": round(100.0 * max(abs_rates), 6) if abs_rates else None,
            }
        )
    return rows


def run_robustness_validation(
    settings: RobustnessSettings,
    *,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Executa toda a rodada de validação de robustez do Lote 1 (holdout 20% selado)."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("Live trading is permanently disabled.")

    out = Path(settings.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    cache = MarketDataCache(settings.cache_dir)
    client = client or BitgetPublicClient(cache=cache)
    lab = load_lab_config()
    prof_ref = lab.get_profile("reference_baseline")
    prof_unc = lab.get_profile("research_unconstrained")

    contracts = {c.symbol: c for c in client.fetch_contracts()}
    btc_mkt, _ = client.fetch_candles(
        symbol="BTCUSDT", timeframe="4H", start_ms=settings.start_ms, end_ms=settings.end_ms
    )
    btc_mark, _ = client.fetch_candles(
        symbol="BTCUSDT",
        timeframe="4H",
        start_ms=settings.start_ms,
        end_ms=settings.end_ms,
        is_mark_price=True,
    )
    btc_4h = merge_mark_price_into_bars(btc_mkt, btc_mark)

    sol_mkt, _ = client.fetch_candles(
        symbol="SOLUSDT", timeframe="1H", start_ms=settings.start_ms, end_ms=settings.end_ms
    )
    sol_mark, _ = client.fetch_candles(
        symbol="SOLUSDT",
        timeframe="1H",
        start_ms=settings.start_ms,
        end_ms=settings.end_ms,
        is_mark_price=True,
    )
    sol_1h = merge_mark_price_into_bars(sol_mkt, sol_mark)

    # Split 60/20/20 estrito — NUNCA chamar unlock_holdout_for_final_test()
    btc_split = split_dataset_chronologically(btc_4h)
    sol_split = split_dataset_chronologically(sol_1h)
    btc_cal = btc_split.calibration_bars
    sol_cal = sol_split.calibration_bars

    # 1. Sonda curta de funding real (últimos 60–90 dias)
    funding_probe = _probe_recent_funding(
        client,
        ("BTCUSDT", "ETHUSDT", "SOLUSDT"),
        now_ms=settings.probe_now_ms,
        probe_days=settings.probe_days,
    )
    _write_json(out / "funding_window_probe.json", funding_probe)
    _write_csv(out / "funding_window_probe.csv", funding_probe)

    # 2. Breakdown LONG / SHORT + Walk-Forward + Sensibilidade + Monte Carlo + Funding Stress
    side_rows: list[dict[str, Any]] = []
    wf_summary_rows: list[dict[str, Any]] = []
    wf_window_rows: list[dict[str, Any]] = []
    sens_rows: list[dict[str, Any]] = []
    mc_rows: list[dict[str, Any]] = []
    stress_rows: list[dict[str, Any]] = []

    wf_candidates = (
        WalkForwardCandidate(
            label="atr2.0_tp2.0r",
            stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
            exit_config=ExitManagementConfig(target_r_multiple=2.0),
        ),
        WalkForwardCandidate(
            label="atr1.5_tp1.5r",
            stop_config=StopModelConfig(mode="atr", atr_multiplier=1.5),
            exit_config=ExitManagementConfig(target_r_multiple=1.5),
        ),
        WalkForwardCandidate(
            label="atr2.5_tp2.5r",
            stop_config=StopModelConfig(mode="atr", atr_multiplier=2.5),
            exit_config=ExitManagementConfig(target_r_multiple=2.5),
        ),
        WalkForwardCandidate(
            label="atr2.0_tp1.5r",
            stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
            exit_config=ExitManagementConfig(target_r_multiple=1.5),
        ),
        WalkForwardCandidate(
            label="atr2.0_tp3.0r",
            stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
            exit_config=ExitManagementConfig(target_r_multiple=3.0),
        ),
    )

    wf_runner = WalkForwardRunner()
    btc_contract = contracts["BTCUSDT"]

    for sid, side_mode in TARGET_CANDIDATES:
        for prof in (prof_ref, prof_unc):
            sim, m_base = _run_sim(
                strategy_id=sid,
                side_mode=side_mode,
                timeframe="4H",
                bars=btc_cal,
                contract=btc_contract,
                profile=prof,
            )
            # 2a. Separação explícita LONG / SHORT
            bd = compute_side_breakdown(sim, timeframe="4H", bars_count=len(btc_cal))
            for scope_name, m_scope in (
                ("COMBINED_FROM_RUN", bd.combined),
                ("LONG_SLICE", bd.long_only),
                ("SHORT_SLICE", bd.short_only),
            ):
                if side_mode == "LONG" and scope_name == "SHORT_SLICE":
                    continue
                side_rows.append(
                    {
                        "candidate": f"BTCUSDT|4H|{sid}|{side_mode}",
                        "profile_id": prof.id,
                        "scope": scope_name,
                        "trades_total": m_scope.trades_total,
                        "net_return_usdt": round(m_scope.net_return_usdt, 4),
                        "net_return_pct": round(m_scope.net_return_pct, 4),
                        "gross_return_usdt": round(m_scope.gross_return_usdt, 4),
                        "fees_usdt": round(m_scope.total_fees_usdt, 4),
                        "slippage_usdt": round(m_scope.total_slippage_spread_usdt, 4),
                        "profit_factor": (
                            round(m_scope.profit_factor, 4)
                            if m_scope.profit_factor is not None
                            else None
                        ),
                        "expectancy_usdt": round(m_scope.expectancy_usdt, 4),
                        "expectancy_r": round(m_scope.expectancy_r, 4),
                        "win_rate_pct": round(m_scope.win_rate_pct, 2),
                        "max_drawdown_pct": round(m_scope.max_drawdown_pct, 4),
                        "insufficient_evidence": m_scope.insufficient_evidence,
                    }
                )

            # 2b. Walk-forward causal na calibração (80%)
            wf_cfg = WalkForwardConfig(
                strategy_id=sid,
                side_mode=side_mode,  # type: ignore[arg-type]
                timeframe="4H",
                train_bars=settings.wf_train_bars,
                oos_bars=settings.wf_oos_bars,
                step_bars=settings.wf_step_bars,
                anchored=False,
                candidates=wf_candidates,
                ranking_criteria=RankingCriteriaConfig(min_trades=10),
            )
            wf_rep = wf_runner.run(
                config=wf_cfg,
                bars=btc_cal,
                contract=btc_contract,
                profile=prof,
            )
            wf_summary_rows.append(
                {
                    "candidate": f"BTCUSDT|4H|{sid}|{side_mode}",
                    "profile_id": prof.id,
                    "windows_count": len(wf_rep.windows),
                    "oos_total_trades": wf_rep.oos_total_trades,
                    "oos_combined_net_return_usdt": round(wf_rep.oos_combined_net_return_usdt, 4),
                    "oos_combined_net_return_pct": round(wf_rep.oos_combined_net_return_pct, 4),
                    "oos_positive_windows_ratio": round(wf_rep.oos_positive_windows_ratio, 4),
                    "parameter_stability_ratio": round(wf_rep.parameter_stability_ratio, 4),
                }
            )
            for w in wf_rep.windows:
                wf_window_rows.append(
                    {
                        "candidate": f"BTCUSDT|4H|{sid}|{side_mode}",
                        "profile_id": prof.id,
                        "window_index": w.window_index,
                        "train_start_utc": _iso(w.train_start_ts_ms),
                        "train_end_utc": _iso(w.train_end_ts_ms),
                        "oos_start_utc": _iso(w.oos_start_ts_ms),
                        "oos_end_utc": _iso(w.oos_end_ts_ms),
                        "selected_candidate": w.selected_candidate_label,
                        "train_trades": w.train_metrics.trades_total,
                        "train_net_pct": round(w.train_metrics.net_return_pct, 4),
                        "oos_trades": w.oos_metrics.trades_total,
                        "oos_net_usdt": round(w.oos_metrics.net_return_usdt, 4),
                        "oos_net_pct": round(w.oos_metrics.net_return_pct, 4),
                        "oos_pf": (
                            round(w.oos_metrics.profit_factor, 4)
                            if w.oos_metrics.profit_factor is not None
                            else None
                        ),
                        "oos_dd_pct": round(w.oos_metrics.max_drawdown_pct, 4),
                    }
                )

            # 2c. Sensibilidade de parâmetros vizinhos (grade 3x3 em torno de atr=2.0, tp=2.0R)
            neighbors: list[tuple[str, PerformanceMetrics]] = []
            for am in (1.5, 2.0, 2.5):
                for tr in (1.5, 2.0, 2.5):
                    if am == 2.0 and tr == 2.0:
                        continue
                    _, m_nb = _run_sim(
                        strategy_id=sid,
                        side_mode=side_mode,
                        timeframe="4H",
                        bars=btc_cal,
                        contract=btc_contract,
                        profile=prof,
                        stop_config=StopModelConfig(mode="atr", atr_multiplier=am),
                        exit_config=ExitManagementConfig(target_r_multiple=tr),
                    )
                    neighbors.append((f"atr{am}_tp{tr}r", m_nb))
            sens = analyze_parameter_sensitivity(
                center_label="atr2.0_tp2.0r",
                center_metrics=m_base,
                neighbors=neighbors,
            )
            sens_rows.append(
                {
                    "candidate": f"BTCUSDT|4H|{sid}|{side_mode}",
                    "profile_id": prof.id,
                    "center_net_pct": round(sens.center_net_return_pct, 4),
                    "center_expectancy_r": round(sens.center_expectancy_r, 4),
                    "neighbors_count": sens.neighbors_count,
                    "positive_neighbors_ratio": round(sens.positive_neighbors_ratio, 4),
                    "neighbor_mean_expectancy_r": round(sens.neighbor_mean_expectancy_r, 4),
                    "neighbor_min_expectancy_r": round(sens.neighbor_min_expectancy_r, 4),
                    "neighbor_mean_net_return_pct": round(sens.neighbor_mean_net_return_pct, 4),
                    "stability_ratio": round(sens.stability_ratio, 4),
                    "is_isolated_peak": sens.is_isolated_peak,
                    "diagnosis": sens.diagnosis,
                }
            )

            # 2d. Bootstrap / Monte Carlo de drawdown (1.000 simulações)
            for mc_mode in ("resample_with_replacement", "permutation"):
                mc = bootstrap_positions_drawdown(
                    sim.positions,
                    initial_capital_usdt=prof.capital_usdt,
                    n_simulations=settings.mc_simulations,
                    seed=settings.mc_seed,
                    mode=mc_mode,  # type: ignore[arg-type]
                    max_acceptable_drawdown_pct=25.0,
                )
                mc_rows.append(
                    {
                        "candidate": f"BTCUSDT|4H|{sid}|{side_mode}",
                        "profile_id": prof.id,
                        "mode": mc.mode,
                        "simulations_count": mc.simulations_count,
                        "trades_sampled": mc.trades_count,
                        "dd_pct_mean": round(mc.dd_pct_mean, 4),
                        "dd_pct_p50": round(mc.dd_pct_p50, 4),
                        "dd_pct_p90": round(mc.dd_pct_p90, 4),
                        "dd_pct_p95": round(mc.dd_pct_p95, 4),
                        "dd_pct_p99": round(mc.dd_pct_p99, 4),
                        "dd_pct_worst": round(mc.dd_pct_worst, 4),
                        "breach_prob_dd_25pct": round(mc.breach_probability_pct, 4),
                        "ruin_prob_pct": round(mc.ruin_probability_pct, 4),
                        "net_return_p05_usdt": round(mc.net_return_p05_usdt, 4),
                        "net_return_p50_usdt": round(mc.net_return_p50_usdt, 4),
                    }
                )

            # 2e. Estresse conservador de funding (0.01% e 0.03% a cada 8h contra a posição)
            for rate in (0.0001, 0.0003):
                if side_mode == "LONG":
                    fe = _synthetic_8h_funding(
                        btc_cal[0].timestamp_ms, btc_cal[-1].close_timestamp_ms, +rate
                    )
                    _, m_st = _run_sim(
                        strategy_id=sid,
                        side_mode="LONG",
                        timeframe="4H",
                        bars=btc_cal,
                        contract=btc_contract,
                        profile=prof,
                        funding_events=fe,
                    )
                    stress_rows.append(
                        {
                            "candidate": f"BTCUSDT|4H|{sid}|{side_mode}",
                            "profile_id": prof.id,
                            "method": "engine_native_adverse_funding",
                            "adverse_rate_per_8h_pct": round(rate * 100.0, 4),
                            "base_net_usdt": round(m_base.net_return_usdt, 4),
                            "adverse_funding_cost_usdt": round(-m_st.total_funding_pnl_usdt, 4),
                            "stressed_net_usdt": round(m_st.net_return_usdt, 4),
                            "stressed_net_pct": round(m_st.net_return_pct, 4),
                            "stressed_pf": (
                                round(m_st.profit_factor, 4)
                                if m_st.profit_factor is not None
                                else None
                            ),
                            "stressed_dd_pct": round(m_st.max_drawdown_pct, 4),
                            "survives_positive_net": m_st.net_return_usdt > 0.0
                            and (m_st.profit_factor is None or m_st.profit_factor > 1.0),
                        }
                    )
                else:
                    st = _adverse_funding_stress_on_positions(
                        sim=sim,
                        bars=btc_cal,
                        adverse_rate_per_8h=rate,
                        initial_capital=prof.capital_usdt,
                    )
                    stress_rows.append(
                        {
                            "candidate": f"BTCUSDT|4H|{sid}|{side_mode}",
                            "profile_id": prof.id,
                            "method": "conservative_both_sides_pay_8h",
                            "adverse_rate_per_8h_pct": round(rate * 100.0, 4),
                            "base_net_usdt": round(m_base.net_return_usdt, 4),
                            "adverse_funding_cost_usdt": st["adverse_funding_cost_usdt"],
                            "stressed_net_usdt": st["stressed_net_return_usdt"],
                            "stressed_net_pct": st["stressed_net_return_pct"],
                            "stressed_pf": st["stressed_profit_factor"],
                            "stressed_dd_pct": st["stressed_closed_max_dd_pct"],
                            "survives_positive_net": st["survives_positive_net"],
                        }
                    )

    _write_csv(out / "side_breakdown.csv", side_rows)
    _write_csv(out / "walk_forward_summary.csv", wf_summary_rows)
    _write_csv(out / "walk_forward_windows.csv", wf_window_rows)
    _write_csv(out / "sensitivity_analysis.csv", sens_rows)
    _write_csv(out / "monte_carlo_drawdown.csv", mc_rows)
    _write_csv(out / "funding_stress.csv", stress_rows)

    # 3. StagedOptimizer (1 filtro causal por vez, sem produto cartesiano) em SOLUSDT 1H C24 LONG
    sol_contract = contracts["SOLUSDT"]
    opt_cfg = StagedOptimizationConfig(
        strategy_id="C24",
        side_mode="LONG",
        timeframe="1H",
        isolated_filters=ALL_SINGLE_FILTERS,
        max_promoted_filters_for_pairs=0,  # Estritamente 1 filtro por vez
        stop_exit_candidates=(
            StopExitCandidate(
                label="baseline_atr2.0_tp2.0r",
                stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                exit_config=ExitManagementConfig(target_r_multiple=2.0),
            ),
        ),
        ranking_criteria=RankingCriteriaConfig(min_trades=30, max_allowed_drawdown_pct=25.0),
    )
    opt_report = StagedOptimizer().optimize(
        config=opt_cfg,
        split=sol_split,
        contract=sol_contract,
        profile=prof_unc,
    )
    if opt_report.holdout_touched_during_optimization:
        raise RuntimeError("Holdout must never be touched during optimization.")

    c24_rows: list[dict[str, Any]] = []
    for arm in (opt_report.baseline_arm, *opt_report.isolated_filter_arms):
        # Também avalia na calibração completa (80%) para comparação direta com os 608 trades
        _, m_cal_unc = _run_sim(
            strategy_id="C24",
            side_mode="LONG",
            timeframe="1H",
            bars=sol_cal,
            contract=sol_contract,
            profile=prof_unc,
            filters=arm.filters,
        )
        _, m_cal_ref = _run_sim(
            strategy_id="C24",
            side_mode="LONG",
            timeframe="1H",
            bars=sol_cal,
            contract=sol_contract,
            profile=prof_ref,
            filters=arm.filters,
        )
        c24_rows.append(
            {
                "arm_id": arm.arm_id,
                "filter": ",".join(arm.filters) if arm.filters else "NONE",
                "train_trades": arm.train_metrics.trades_total,
                "train_net_pct": round(arm.train_metrics.net_return_pct, 4),
                "train_dd_pct": round(arm.train_metrics.max_drawdown_pct, 4),
                "val_trades": arm.validation_metrics.trades_total,
                "val_net_pct": round(arm.validation_metrics.net_return_pct, 4),
                "val_pf": (
                    round(arm.validation_metrics.profit_factor, 4)
                    if arm.validation_metrics.profit_factor is not None
                    else None
                ),
                "val_dd_pct": round(arm.validation_metrics.max_drawdown_pct, 4),
                "val_score": round(arm.validation_score, 4),
                "delta_score_vs_baseline": round(arm.delta_score_vs_baseline, 4),
                "added_net_value": arm.added_net_value,
                "cal80_unc_trades": m_cal_unc.trades_total,
                "cal80_unc_net_usdt": round(m_cal_unc.net_return_usdt, 2),
                "cal80_unc_net_pct": round(m_cal_unc.net_return_pct, 2),
                "cal80_unc_pf": (
                    round(m_cal_unc.profit_factor, 4)
                    if m_cal_unc.profit_factor is not None
                    else None
                ),
                "cal80_unc_exp_r": round(m_cal_unc.expectancy_r, 4),
                "cal80_unc_dd_pct": round(m_cal_unc.max_drawdown_pct, 2),
                "cal80_unc_dd_below_25": m_cal_unc.max_drawdown_pct < 25.0,
                "cal80_ref20_trades": m_cal_ref.trades_total,
                "cal80_ref20_net_usdt": round(m_cal_ref.net_return_usdt, 4),
                "cal80_ref20_dd_pct": round(m_cal_ref.max_drawdown_pct, 2),
            }
        )
    _write_csv(out / "c24_isolated_filters.csv", c24_rows)
    _write_json(out / "c24_isolated_filters.json", c24_rows)

    # Garantia final: holdout permanece 100% intocado
    if not (btc_split.holdout_is_untouched and sol_split.holdout_is_untouched):
        raise RuntimeError("Holdout integrity violation!")

    manifest = {
        "git_commit_sha": resolve_git_commit_sha(),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "window_utc": {"start": _iso(settings.start_ms), "end_exclusive": _iso(settings.end_ms)},
        "btc_4h_split": {
            "total_bars": len(btc_4h),
            "calibration_bars": len(btc_cal),
            "holdout_bars": btc_split.holdout_bars_count,
            "holdout_is_untouched": btc_split.holdout_is_untouched,
            "holdout_unlock_count": btc_split.holdout_unlock_count,
        },
        "sol_1h_split": {
            "total_bars": len(sol_1h),
            "calibration_bars": len(sol_cal),
            "holdout_bars": sol_split.holdout_bars_count,
            "holdout_is_untouched": sol_split.holdout_is_untouched,
            "holdout_unlock_count": sol_split.holdout_unlock_count,
        },
        "c24_optimizer_counts": opt_report.counts.model_dump(),
        "c24_selected_filter_arm": opt_report.selected_filter_arm.arm_id,
        "mc_simulations": settings.mc_simulations,
        "mc_seed": settings.mc_seed,
        "funding_probe_summary": funding_probe,
    }
    _write_json(out / "manifest.json", manifest)
    return manifest
