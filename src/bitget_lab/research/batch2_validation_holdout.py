"""Pipeline único Lote 2: Etapa A (calibração 80%) -> Gate -> Etapa B (holdout 2026).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; somente endpoints públicos read-only (zero API keys).
- Etapa A roda estritamente na calibração (80%: 2024-01-01 a 2026-05-21) com holdout SELADO.
- Gate automático seleciona apenas os candidatos que passam nos 4 critérios objetivos.
- Etapa B desbloqueia o holdout de 2026 (2026-05-21 a 2026-12-24) UMA ÚNICA VEZ via
  `unlock_holdout_for_final_test()` e avalia somente os aprovados na Etapa A com parâmetros
  100% congelados, funding real da Bitget nos últimos 90 dias + estresse conservador antes,
  e comparativo de banca/alavancagem (20/50 USDT × 5x/10x) sem alterar os perfis originais.
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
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
    EntrySignal,
    ExecutionConfig,
    ExitSignal,
    FundingEvent,
    OHLCVBar,
    SimulatedExecutionEngine,
)
from bitget_lab.engine.types import OrderState, PositionState, SimulationResult
from bitget_lab.metrics import (
    PerformanceMetrics,
    RankingCandidateInput,
    RankingCriteriaConfig,
    SideBreakdownMetrics,
    analyze_parameter_sensitivity,
    bootstrap_positions_drawdown,
    compute_parameters_hash,
    compute_performance_metrics,
    compute_side_breakdown,
    rank_candidates,
    resolve_git_commit_sha,
    split_dataset_chronologically,
)
from bitget_lab.research.batch2_multiregime import apply_macro_regime_filter
from bitget_lab.research.robustness_batch1 import (
    EIGHT_HOURS_MS,
    _adverse_funding_stress_on_positions,
    _synthetic_8h_funding,
)
from bitget_lab.risk import ContractSpec, ExitManagementConfig, StopModelConfig
from bitget_lab.strategies import SideMode, generate_strategy_signals

DAY_MS = 86_400_000


@dataclass(frozen=True)
class Batch2Candidate:
    """Candidato congelado da Fase B do Lote 2 (com filtro causal 4H_EMA200)."""

    candidate_id: str
    symbol: str
    timeframe: str
    strategy_id: str
    side_mode: SideMode
    macro_ema_period: int = 200


# Os 5 candidatos executáveis da Fase B do Lote 2 (parâmetros 100% congelados)
BATCH2_CANDIDATES: tuple[Batch2Candidate, ...] = (
    Batch2Candidate(
        "BTCUSDT|4H|S59|LONG_AND_SHORT|4H_EMA200", "BTCUSDT", "4H", "S59", "LONG_AND_SHORT"
    ),
    Batch2Candidate(
        "BTCUSDT|4H|S22|LONG_AND_SHORT|4H_EMA200", "BTCUSDT", "4H", "S22", "LONG_AND_SHORT"
    ),
    Batch2Candidate("BTCUSDT|4H|C47|SHORT|4H_EMA200", "BTCUSDT", "4H", "C47", "SHORT"),
    Batch2Candidate("SOLUSDT|4H|C11|SHORT|4H_EMA200", "SOLUSDT", "4H", "C11", "SHORT"),
    Batch2Candidate("SOLUSDT|4H|C43|SHORT|4H_EMA200", "SOLUSDT", "4H", "C43", "SHORT"),
)

FROZEN_STOP = StopModelConfig(mode="atr", atr_multiplier=2.0)
FROZEN_EXIT = ExitManagementConfig(target_r_multiple=2.0)
FROZEN_EXEC = ExecutionConfig()

WF_NEIGHBORS: tuple[tuple[str, StopModelConfig, ExitManagementConfig], ...] = (
    (
        "atr2.0_tp2.0r",
        StopModelConfig(mode="atr", atr_multiplier=2.0),
        ExitManagementConfig(target_r_multiple=2.0),
    ),
    (
        "atr1.5_tp1.5r",
        StopModelConfig(mode="atr", atr_multiplier=1.5),
        ExitManagementConfig(target_r_multiple=1.5),
    ),
    (
        "atr2.5_tp2.5r",
        StopModelConfig(mode="atr", atr_multiplier=2.5),
        ExitManagementConfig(target_r_multiple=2.5),
    ),
    (
        "atr2.0_tp1.5r",
        StopModelConfig(mode="atr", atr_multiplier=2.0),
        ExitManagementConfig(target_r_multiple=1.5),
    ),
    (
        "atr2.0_tp3.0r",
        StopModelConfig(mode="atr", atr_multiplier=2.0),
        ExitManagementConfig(target_r_multiple=3.0),
    ),
)


@dataclass(frozen=True)
class Batch2ValidationHoldoutSettings:
    """Parâmetros reprodutíveis da rodada única Etapa A + Gate + Etapa B."""

    start_ms: int
    end_ms: int
    mc_simulations: int = 1000
    mc_seed: int = 42
    wf_train_bars: int = 1800
    wf_oos_bars: int = 600
    wf_step_bars: int = 600
    min_trades_calibration: int = 60
    min_trades_holdout: int = 30
    output_dir: str = "reports/lote_2_validacao_holdout_2026"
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


def _derive_bankroll_profiles(prof_ref: AccountProfile) -> tuple[AccountProfile, ...]:
    """Cria perfis comparativos em memória sem alterar configs/reference_baseline.json."""
    return (
        prof_ref,  # reference_baseline (US$ 20, 10x)
        prof_ref.model_copy(
            update={
                "id": "reference_20_5x",
                "label": "Reference 20 USDT 5x",
                "capital_usdt": 20.0,
                "initial_leverage": 5.0,
                "reference_margin_per_position_usdt": 2.0,
                "indicative_notional_per_position_usdt": 10.0,
            }
        ),
        prof_ref.model_copy(
            update={
                "id": "reference_50_10x",
                "label": "Reference 50 USDT 10x",
                "capital_usdt": 50.0,
                "initial_leverage": 10.0,
                "reference_margin_per_position_usdt": 5.0,
                "indicative_notional_per_position_usdt": 50.0,
            }
        ),
        prof_ref.model_copy(
            update={
                "id": "reference_50_5x",
                "label": "Reference 50 USDT 5x",
                "capital_usdt": 50.0,
                "initial_leverage": 5.0,
                "reference_margin_per_position_usdt": 5.0,
                "indicative_notional_per_position_usdt": 25.0,
            }
        ),
    )


def _simulate_macro_subwindow(
    *,
    cand: Batch2Candidate,
    prefix_bars: Sequence[OHLCVBar],
    window_start_idx: int,
    contract: ContractSpec,
    profile: AccountProfile,
    stop_config: StopModelConfig = FROZEN_STOP,
    exit_config: ExitManagementConfig = FROZEN_EXIT,
    funding_events: Sequence[FundingEvent] = (),
    min_trades: int = 30,
) -> tuple[SimulationResult, PerformanceMetrics, SideBreakdownMetrics]:
    """Simula `prefix_bars[window_start_idx:]` com warmup causal e filtro 4H_EMA200_CAUSAL."""
    end_idx = len(prefix_bars)
    win_bars = prefix_bars[window_start_idx:end_idx]

    entries, exits = generate_strategy_signals(
        strategy_id=cand.strategy_id,
        bars=prefix_bars,
        side_mode=cand.side_mode,
        stop_config=stop_config,
        exit_config=exit_config,
    )
    entries = apply_macro_regime_filter(
        entries, prefix_bars, prefix_bars, ema_period=cand.macro_ema_period
    )

    shifted_entries: list[EntrySignal] = [
        replace(s, signal_bar_index=s.signal_bar_index - window_start_idx)
        for s in entries
        if window_start_idx <= s.signal_bar_index < end_idx
    ]
    shifted_exits: list[ExitSignal] = [
        replace(x, signal_bar_index=x.signal_bar_index - window_start_idx)
        for x in exits
        if window_start_idx <= x.signal_bar_index < end_idx
    ]

    w_start_ts = win_bars[0].timestamp_ms
    w_end_ts = win_bars[-1].close_timestamp_ms
    win_fe = [f for f in funding_events if w_start_ts <= f.timestamp_ms < w_end_ts]

    engine = SimulatedExecutionEngine(contract=contract, profile=profile, config=FROZEN_EXEC)
    sim = engine.run(
        win_bars,
        entry_signals=shifted_entries,
        exit_signals=shifted_exits,
        funding_events=win_fe,
    )
    sf = None if cand.side_mode == "LONG_AND_SHORT" else cand.side_mode
    metrics = compute_performance_metrics(
        sim,
        timeframe=cand.timeframe,
        bars_count=len(win_bars),
        side_filter=sf,
        min_trades_threshold=min_trades,
    )
    bd = compute_side_breakdown(
        sim,
        timeframe=cand.timeframe,
        bars_count=len(win_bars),
        min_trades_threshold=min_trades,
    )
    return sim, metrics, bd


def _run_macro_walk_forward(
    *,
    cand: Batch2Candidate,
    cal_bars: Sequence[OHLCVBar],
    contract: ContractSpec,
    profile: AccountProfile,
    train_bars: int,
    oos_bars: int,
    step_bars: int,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Walk-forward causal em janelas móveis com filtro 4H_EMA200_CAUSAL (zero vazamento)."""
    n = len(cal_bars)
    windows: list[dict[str, Any]] = []
    pos_windows = 0
    selected_labels: list[str] = []
    oos_total_trades = 0
    oos_combined_net = 0.0
    criteria = RankingCriteriaConfig(min_trades=10)

    w_idx = 0
    start = 0
    while start + train_bars + oos_bars <= n:
        train_end = start + train_bars
        oos_end = train_end + oos_bars
        train_prefix = cal_bars[:train_end]

        # Seleciona melhor candidato estritamente na janela de treino passada
        c_inputs: list[RankingCandidateInput] = []
        c_map: dict[str, tuple[StopModelConfig, ExitManagementConfig, PerformanceMetrics]] = {}
        for lbl, s_cfg, e_cfg in WF_NEIGHBORS:
            _, m_tr, _ = _simulate_macro_subwindow(
                cand=cand,
                prefix_bars=train_prefix,
                window_start_idx=start,
                contract=contract,
                profile=profile,
                stop_config=s_cfg,
                exit_config=e_cfg,
                min_trades=10,
            )
            c_inputs.append(
                RankingCandidateInput(
                    candidate_id=lbl,
                    strategy_id=cand.strategy_id,
                    side_mode=cand.side_mode,
                    metrics=m_tr,
                )
            )
            c_map[lbl] = (s_cfg, e_cfg, m_tr)

        winner = rank_candidates(c_inputs, criteria)[0]
        w_stop, w_exit, w_tr_m = c_map[winner.candidate_id]
        selected_labels.append(winner.candidate_id)

        # Avalia vencedor na janela OOS seguinte (prefixo até oos_end apenas)
        _, m_oos, _ = _simulate_macro_subwindow(
            cand=cand,
            prefix_bars=cal_bars[:oos_end],
            window_start_idx=train_end,
            contract=contract,
            profile=profile,
            stop_config=w_stop,
            exit_config=w_exit,
            min_trades=10,
        )
        oos_total_trades += m_oos.trades_total
        oos_combined_net += m_oos.net_return_usdt
        if m_oos.net_return_usdt > 0.0:
            pos_windows += 1

        windows.append(
            {
                "candidate_id": cand.candidate_id,
                "profile_id": profile.id,
                "window_index": w_idx,
                "train_start_utc": _iso(cal_bars[start].timestamp_ms),
                "train_end_utc": _iso(cal_bars[train_end - 1].close_timestamp_ms),
                "oos_start_utc": _iso(cal_bars[train_end].timestamp_ms),
                "oos_end_utc": _iso(cal_bars[oos_end - 1].close_timestamp_ms),
                "selected_candidate": winner.candidate_id,
                "train_trades": w_tr_m.trades_total,
                "train_net_pct": round(w_tr_m.net_return_pct, 4),
                "oos_trades": m_oos.trades_total,
                "oos_net_usdt": round(m_oos.net_return_usdt, 4),
                "oos_net_pct": round(m_oos.net_return_pct, 4),
                "oos_pf": round(m_oos.profit_factor, 4)
                if m_oos.profit_factor is not None
                else None,
                "oos_dd_pct": round(m_oos.max_drawdown_pct, 4),
            }
        )
        w_idx += 1
        start += step_bars

    w_count = len(windows)
    most_common = Counter(selected_labels).most_common(1)[0][1] if selected_labels else 0
    summary = {
        "candidate_id": cand.candidate_id,
        "profile_id": profile.id,
        "windows_count": w_count,
        "oos_total_trades": oos_total_trades,
        "oos_combined_net_usdt": round(oos_combined_net, 4),
        "oos_combined_net_pct": round(100.0 * oos_combined_net / profile.capital_usdt, 4),
        "oos_positive_windows_ratio": round(pos_windows / w_count, 4) if w_count else 0.0,
        "parameter_stability_ratio": round(most_common / w_count, 4) if w_count else 0.0,
    }
    return summary, windows


def _eval_funding_stress_on_sim(
    *,
    cand: Batch2Candidate,
    sim: SimulationResult,
    prefix_bars: Sequence[OHLCVBar],
    window_start_idx: int,
    contract: ContractSpec,
    profile: AccountProfile,
    real_funding: Sequence[FundingEvent],
    adverse_rate_per_8h: float,
    min_trades: int,
) -> dict[str, Any]:
    """Aplica funding real disponível + estresse conservador `adverse_rate` no trecho sem dados."""
    win_bars = prefix_bars[window_start_idx:]
    win_start_ts = win_bars[0].timestamp_ms
    win_end_ts = win_bars[-1].close_timestamp_ms
    real_in_win = [f for f in real_funding if win_start_ts <= f.timestamp_ms < win_end_ts]
    real_start_ts = real_in_win[0].timestamp_ms if real_in_win else win_end_ts

    if cand.side_mode in ("LONG", "SHORT"):
        signed = +adverse_rate_per_8h if cand.side_mode == "LONG" else -adverse_rate_per_8h
        synth_gap = (
            _synthetic_8h_funding(win_start_ts, real_start_ts, signed)
            if real_start_ts > win_start_ts
            else ()
        )
        hybrid_fe = tuple(synth_gap) + tuple(real_in_win)
        _, m_st, _ = _simulate_macro_subwindow(
            cand=cand,
            prefix_bars=prefix_bars,
            window_start_idx=window_start_idx,
            contract=contract,
            profile=profile,
            funding_events=hybrid_fe,
            min_trades=min_trades,
        )
        return {
            "funding_pnl_usdt": round(m_st.total_funding_pnl_usdt, 4),
            "net_usdt": round(m_st.net_return_usdt, 4),
            "net_pct": round(m_st.net_return_pct, 4),
            "pf": round(m_st.profit_factor, 4) if m_st.profit_factor is not None else None,
            "dd_pct": round(m_st.max_drawdown_pct, 4),
            "survives": m_st.net_return_usdt > 0.0
            and (m_st.profit_factor is None or m_st.profit_factor > 1.0),
        }

    # Bidirecional (LONG_AND_SHORT): mantém funding real já aplicado em `sim` nos últimos 90d
    # e debita estresse conservador apenas nos timestamps de 8h ANTERIORES a `real_start_ts`
    if real_start_ts <= win_start_ts:
        m_real = compute_performance_metrics(
            sim,
            timeframe=cand.timeframe,
            bars_count=len(win_bars),
            min_trades_threshold=min_trades,
        )
        return {
            "funding_pnl_usdt": round(m_real.total_funding_pnl_usdt, 4),
            "net_usdt": round(m_real.net_return_usdt, 4),
            "net_pct": round(m_real.net_return_pct, 4),
            "pf": round(m_real.profit_factor, 4) if m_real.profit_factor is not None else None,
            "dd_pct": round(m_real.max_drawdown_pct, 4),
            "survives": m_real.net_return_usdt > 0.0
            and (m_real.profit_factor is None or m_real.profit_factor > 1.0),
        }

    if not real_in_win:
        st = _adverse_funding_stress_on_positions(
            sim=sim,
            bars=win_bars,
            adverse_rate_per_8h=adverse_rate_per_8h,
            initial_capital=profile.capital_usdt,
        )
        return {
            "funding_pnl_usdt": round(-st["adverse_funding_cost_usdt"], 4),
            "net_usdt": st["stressed_net_return_usdt"],
            "net_pct": st["stressed_net_return_pct"],
            "pf": st["stressed_profit_factor"],
            "dd_pct": st["stressed_closed_max_dd_pct"],
            "survives": st["survives_positive_net"],
        }

    # Híbrido bidirecional: subtrai custo adverso somente nos 8h anteriores a `real_start_ts`
    closed = [p for p in sim.positions if not p.is_open]
    extra_cost_total = 0.0
    stressed_pnls: list[float] = []
    for p in closed:
        exit_ts = min(p.exit_timestamp_ms or p.entry_timestamp_ms, real_start_ts)
        first = ((p.entry_timestamp_ms + EIGHT_HOURS_MS - 1) // EIGHT_HOURS_MS) * EIGHT_HOURS_MS
        ev_cnt = (1 + (exit_ts - 1 - first) // EIGHT_HOURS_MS) if exit_ts > first else 0
        exit_idx = p.exit_bar if p.exit_bar is not None else p.entry_bar
        exit_bar = win_bars[min(exit_idx, len(win_bars) - 1)]
        ref_px = 0.5 * (p.entry_price + (exit_bar.mark_close or exit_bar.close))
        cost = ev_cnt * p.initial_qty * ref_px * adverse_rate_per_8h
        extra_cost_total += cost
        stressed_pnls.append(p.net_pnl_usdt - cost)

    net = sum(stressed_pnls)
    wins = sum(x for x in stressed_pnls if x > 0)
    losses = abs(sum(x for x in stressed_pnls if x < 0))
    pf = (wins / losses) if losses > 0 else (None if wins == 0 else float("inf"))
    eq = profile.capital_usdt
    peak = eq
    max_dd = 0.0
    for pnl in stressed_pnls:
        eq += pnl
        peak = max(peak, eq)
        if peak > 0:
            max_dd = max(max_dd, 100.0 * (peak - eq) / peak)
    real_fpnl = sum(p.funding_pnl_usdt for p in closed)
    return {
        "funding_pnl_usdt": round(real_fpnl - extra_cost_total, 4),
        "net_usdt": round(net, 4),
        "net_pct": round(100.0 * net / profile.capital_usdt, 4),
        "pf": None if pf is None or pf == float("inf") else round(pf, 4),
        "dd_pct": round(max_dd, 4),
        "survives": net > 0.0 and (pf is None or pf > 1.0),
    }


def run_batch2_validation_and_holdout(
    settings: Batch2ValidationHoldoutSettings,
    *,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Executa Etapa A (holdout selado) -> Gate -> Etapa B (holdout 2026 uso único)."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("Live trading is permanently disabled.")

    out = Path(settings.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    cache = MarketDataCache(settings.cache_dir)
    client = client or BitgetPublicClient(cache=cache)
    lab = load_lab_config()
    prof_unc = lab.get_profile("research_unconstrained")
    prof_ref = lab.get_profile("reference_baseline")
    bankroll_profiles = _derive_bankroll_profiles(prof_ref)

    contracts = {c.symbol: c for c in client.fetch_contracts()}

    # Coleta 4H (market + mark) + funding real dos últimos 90d para BTCUSDT e SOLUSDT
    series_4h: dict[str, tuple[OHLCVBar, ...]] = {}
    real_funding: dict[str, tuple[FundingEvent, ...]] = {}
    funding_audit: list[dict[str, Any]] = []
    for sym in ("BTCUSDT", "SOLUSDT"):
        mkt, _ = client.fetch_candles(
            symbol=sym, timeframe="4H", start_ms=settings.start_ms, end_ms=settings.end_ms
        )
        mark, _ = client.fetch_candles(
            symbol=sym,
            timeframe="4H",
            start_ms=settings.start_ms,
            end_ms=settings.end_ms,
            is_mark_price=True,
        )
        series_4h[sym] = merge_mark_price_into_bars(mkt, mark)
        fe = client.fetch_funding_history(
            symbol=sym, start_ms=settings.end_ms - 95 * DAY_MS, end_ms=settings.end_ms
        )
        real_funding[sym] = fe
        funding_audit.append(
            {
                "symbol": sym,
                "real_funding_events": len(fe),
                "first_real_funding_utc": _iso(fe[0].timestamp_ms) if fe else None,
                "last_real_funding_utc": _iso(fe[-1].timestamp_ms) if fe else None,
            }
        )
    _write_json(out / "real_funding_audit.json", funding_audit)

    # Split cronológico 60/20/20 (holdout SELADO durante toda a Etapa A!)
    splits = {sym: split_dataset_chronologically(bars) for sym, bars in series_4h.items()}

    # ======================================================================================
    # ETAPA A — VALIDAÇÃO DE ROBUSTEZ NA CALIBRAÇÃO (80%), HOLDOUT 2026 100% SELADO
    # ======================================================================================
    wf_summaries: list[dict[str, Any]] = []
    wf_windows_all: list[dict[str, Any]] = []
    sens_rows: list[dict[str, Any]] = []
    mc_rows: list[dict[str, Any]] = []
    stress_a_rows: list[dict[str, Any]] = []
    side_a_rows: list[dict[str, Any]] = []
    gate_rows: list[dict[str, Any]] = []
    approved_candidates: list[Batch2Candidate] = []

    for cand in BATCH2_CANDIDATES:
        cal_bars = splits[cand.symbol].calibration_bars
        contract = contracts[cand.symbol]

        # Avalia em reference_baseline (critério principal do gate) e research_unconstrained
        ref_gate_metrics: dict[str, Any] = {}
        for prof in (prof_ref, prof_unc):
            sim, m_base, bd = _simulate_macro_subwindow(
                cand=cand,
                prefix_bars=cal_bars,
                window_start_idx=0,
                contract=contract,
                profile=prof,
                min_trades=settings.min_trades_calibration,
            )

            # Separação LONG/SHORT na Etapa A
            if cand.side_mode == "LONG_AND_SHORT":
                for sc, ms in (
                    ("COMBINED", bd.combined),
                    ("LONG", bd.long_only),
                    ("SHORT", bd.short_only),
                ):
                    side_a_rows.append(
                        {
                            "candidate_id": cand.candidate_id,
                            "profile_id": prof.id,
                            "scope": sc,
                            "trades_total": ms.trades_total,
                            "net_return_usdt": round(ms.net_return_usdt, 4),
                            "net_return_pct": round(ms.net_return_pct, 4),
                            "profit_factor": (
                                round(ms.profit_factor, 4) if ms.profit_factor is not None else None
                            ),
                            "expectancy_r": round(ms.expectancy_r, 4),
                            "win_rate_pct": round(ms.win_rate_pct, 2),
                            "max_drawdown_pct": round(ms.max_drawdown_pct, 4),
                            "insufficient_evidence": ms.insufficient_evidence,
                        }
                    )

            # Walk-forward causal na calibração (80%)
            wf_sum, wf_wins = _run_macro_walk_forward(
                cand=cand,
                cal_bars=cal_bars,
                contract=contract,
                profile=prof,
                train_bars=settings.wf_train_bars,
                oos_bars=settings.wf_oos_bars,
                step_bars=settings.wf_step_bars,
            )
            wf_summaries.append(wf_sum)
            wf_windows_all.extend(wf_wins)

            # Sensibilidade de parâmetros vizinhos (8 vizinhos 3x3)
            neighbors: list[tuple[str, PerformanceMetrics]] = []
            for am in (1.5, 2.0, 2.5):
                for tr in (1.5, 2.0, 2.5):
                    if am == 2.0 and tr == 2.0:
                        continue
                    _, m_nb, _ = _simulate_macro_subwindow(
                        cand=cand,
                        prefix_bars=cal_bars,
                        window_start_idx=0,
                        contract=contract,
                        profile=prof,
                        stop_config=StopModelConfig(mode="atr", atr_multiplier=am),
                        exit_config=ExitManagementConfig(target_r_multiple=tr),
                        min_trades=settings.min_trades_calibration,
                    )
                    neighbors.append((f"atr{am}_tp{tr}r", m_nb))
            sens = analyze_parameter_sensitivity(
                center_label="atr2.0_tp2.0r", center_metrics=m_base, neighbors=neighbors
            )
            sens_rows.append(
                {
                    "candidate_id": cand.candidate_id,
                    "profile_id": prof.id,
                    "center_net_pct": round(sens.center_net_return_pct, 4),
                    "positive_neighbors_ratio": round(sens.positive_neighbors_ratio, 4),
                    "neighbor_mean_expectancy_r": round(sens.neighbor_mean_expectancy_r, 4),
                    "stability_ratio": round(sens.stability_ratio, 4),
                    "is_isolated_peak": sens.is_isolated_peak,
                    "diagnosis": sens.diagnosis,
                }
            )

            # Monte Carlo de drawdown (1.000 simulações)
            mc_res = bootstrap_positions_drawdown(
                sim.positions,
                initial_capital_usdt=prof.capital_usdt,
                n_simulations=settings.mc_simulations,
                seed=settings.mc_seed,
                mode="resample_with_replacement",
                max_acceptable_drawdown_pct=25.0,
            )
            mc_rows.append(
                {
                    "candidate_id": cand.candidate_id,
                    "profile_id": prof.id,
                    "mode": mc_res.mode,
                    "simulations_count": mc_res.simulations_count,
                    "trades_sampled": mc_res.trades_count,
                    "dd_pct_p50": round(mc_res.dd_pct_p50, 4),
                    "dd_pct_p95": round(mc_res.dd_pct_p95, 4),
                    "dd_pct_p99": round(mc_res.dd_pct_p99, 4),
                    "dd_pct_worst": round(mc_res.dd_pct_worst, 4),
                    "breach_prob_dd_25pct": round(mc_res.breach_probability_pct, 4),
                    "ruin_prob_pct": round(mc_res.ruin_probability_pct, 4),
                    "net_return_p05_usdt": round(mc_res.net_return_p05_usdt, 4),
                    "net_return_p50_usdt": round(mc_res.net_return_p50_usdt, 4),
                }
            )

            # Estresse conservador de funding na calibração (0.01% e 0.03%/8h)
            st01 = _eval_funding_stress_on_sim(
                cand=cand,
                sim=sim,
                prefix_bars=cal_bars,
                window_start_idx=0,
                contract=contract,
                profile=prof,
                real_funding=(),
                adverse_rate_per_8h=0.0001,
                min_trades=settings.min_trades_calibration,
            )
            st03 = _eval_funding_stress_on_sim(
                cand=cand,
                sim=sim,
                prefix_bars=cal_bars,
                window_start_idx=0,
                contract=contract,
                profile=prof,
                real_funding=(),
                adverse_rate_per_8h=0.0003,
                min_trades=settings.min_trades_calibration,
            )
            stress_a_rows.append(
                {
                    "candidate_id": cand.candidate_id,
                    "profile_id": prof.id,
                    "base_net_usdt": round(m_base.net_return_usdt, 4),
                    "stress_001_net_usdt": st01["net_usdt"],
                    "stress_001_pf": st01["pf"],
                    "stress_003_net_usdt": st03["net_usdt"],
                    "stress_003_pf": st03["pf"],
                    "survives_both": st01["survives"] and st03["survives"],
                }
            )

            if prof.id == prof_ref.id:
                ref_gate_metrics = {
                    "survives_funding": st01["survives"] and st03["survives"],
                    "not_isolated_peak": not sens.is_isolated_peak,
                    "wf_pos_ratio": wf_sum["oos_positive_windows_ratio"],
                    "wf_ok": wf_sum["oos_positive_windows_ratio"] >= 0.50,
                    "mc_dd_p95": round(mc_res.dd_pct_p95, 4),
                    "mc_ok": mc_res.dd_pct_p95 <= 25.0,
                }

        # Avalia a trava automática (gate) no perfil realista reference_baseline
        reasons: list[str] = []
        if not ref_gate_metrics["survives_funding"]:
            reasons.append("FAIL_FUNDING_STRESS")
        if not ref_gate_metrics["not_isolated_peak"]:
            reasons.append("FAIL_ISOLATED_PEAK")
        if not ref_gate_metrics["wf_ok"]:
            reasons.append("FAIL_WALK_FORWARD_LT_50PCT")
        if not ref_gate_metrics["mc_ok"]:
            reasons.append("FAIL_MC_DD_P95_GT_25PCT")

        passed_gate = len(reasons) == 0
        if passed_gate:
            approved_candidates.append(cand)
        gate_rows.append(
            {
                "candidate_id": cand.candidate_id,
                "passed_stage_a_gate": passed_gate,
                "survives_funding_stress": ref_gate_metrics["survives_funding"],
                "not_isolated_peak": ref_gate_metrics["not_isolated_peak"],
                "wf_positive_windows_ratio": ref_gate_metrics["wf_pos_ratio"],
                "mc_dd_p95_pct": ref_gate_metrics["mc_dd_p95"],
                "gate_reasons": ",".join(reasons) if reasons else "APPROVED",
            }
        )

    # Garantia explícita: antes da Etapa B, holdout ainda 100% intocado!
    for sym, sp in splits.items():
        if not sp.holdout_is_untouched or sp.holdout_unlock_count != 0:
            raise RuntimeError(f"Holdout for {sym} was touched during Stage A!")

    _write_csv(out / "stage_a_walk_forward_summary.csv", wf_summaries)
    _write_csv(out / "stage_a_walk_forward_windows.csv", wf_windows_all)
    _write_csv(out / "stage_a_sensitivity.csv", sens_rows)
    _write_csv(out / "stage_a_monte_carlo.csv", mc_rows)
    _write_csv(out / "stage_a_funding_stress.csv", stress_a_rows)
    _write_csv(out / "stage_a_side_breakdown.csv", side_a_rows)
    _write_csv(out / "stage_a_gate.csv", gate_rows)

    # ======================================================================================
    # ETAPA B — DESBLOQUEIO ÚNICO DO HOLDOUT DE 2026 (SOMENTE APROVADOS NA ETAPA A)
    # ======================================================================================
    holdout_rows: list[dict[str, Any]] = []
    holdout_side_rows: list[dict[str, Any]] = []
    bankroll_rows: list[dict[str, Any]] = []
    unlock_audit: dict[str, Any] = {}

    if approved_candidates:
        needed_syms = sorted({c.symbol for c in approved_candidates})
        holdout_bars_map: dict[str, tuple[OHLCVBar, ...]] = {}
        for sym in needed_syms:
            sp = splits[sym]
            h_bars = sp.unlock_holdout_for_final_test()
            if sp.holdout_unlock_count != 1:
                raise RuntimeError(f"Expected single unlock == 1 for {sym}.")
            holdout_bars_map[sym] = h_bars
            unlock_audit[sym] = {
                "holdout_bars": len(h_bars),
                "holdout_start_utc": _iso(h_bars[0].timestamp_ms),
                "holdout_end_utc": _iso(h_bars[-1].close_timestamp_ms),
                "holdout_unlock_count": sp.holdout_unlock_count,
            }

        for cand in approved_candidates:
            cal_bars = splits[cand.symbol].calibration_bars
            h_bars = holdout_bars_map[cand.symbol]
            prefix = cal_bars + h_bars
            w_start = len(cal_bars)
            contract = contracts[cand.symbol]
            fe_real = real_funding[cand.symbol]

            # 1. Avaliação oficial em research_unconstrained e reference_baseline
            for prof in (prof_unc, prof_ref):
                sim, m, bd = _simulate_macro_subwindow(
                    cand=cand,
                    prefix_bars=prefix,
                    window_start_idx=w_start,
                    contract=contract,
                    profile=prof,
                    funding_events=fe_real,
                    min_trades=settings.min_trades_holdout,
                )
                rej = Counter(
                    (o.rejection_reason or "UNKNOWN")
                    for o in sim.orders
                    if o.state == OrderState.CANCELLED_RISK
                )
                liq = sum(1 for p in sim.positions if p.state == PositionState.CLOSED_LIQUIDATION)

                st01 = _eval_funding_stress_on_sim(
                    cand=cand,
                    sim=sim,
                    prefix_bars=prefix,
                    window_start_idx=w_start,
                    contract=contract,
                    profile=prof,
                    real_funding=fe_real,
                    adverse_rate_per_8h=0.0001,
                    min_trades=settings.min_trades_holdout,
                )
                st03 = _eval_funding_stress_on_sim(
                    cand=cand,
                    sim=sim,
                    prefix_bars=prefix,
                    window_start_idx=w_start,
                    contract=contract,
                    profile=prof,
                    real_funding=fe_real,
                    adverse_rate_per_8h=0.0003,
                    min_trades=settings.min_trades_holdout,
                )

                if m.trades_total == 0:
                    verdict = "REPROVADA_SEM_TRADES"
                elif liq > 0:
                    verdict = "REPROVADA_LIQUIDACAO"
                elif m.net_return_usdt <= 0.0 or (
                    m.profit_factor is not None and m.profit_factor <= 1.0
                ):
                    verdict = "REPROVADA_NEGATIVA_NO_HOLDOUT"
                elif m.max_drawdown_pct > 25.0:
                    verdict = "REPROVADA_DD_ACIMA_25PCT"
                elif not (st01["survives"] and st03["survives"]):
                    verdict = "NAO_SOBREVIVE_ESTRESSE_FUNDING"
                elif m.insufficient_evidence:
                    verdict = "POSITIVA_EVIDENCIA_INSUFICIENTE"
                else:
                    verdict = "APROVADA_APTA_PAPER_TRADING"

                holdout_rows.append(
                    {
                        "candidate_id": cand.candidate_id,
                        "profile_id": prof.id,
                        "orders_total": len(sim.orders),
                        "trades_total": m.trades_total,
                        "net_return_usdt": round(m.net_return_usdt, 4),
                        "net_return_pct": round(m.net_return_pct, 4),
                        "gross_return_usdt": round(m.gross_return_usdt, 4),
                        "fees_usdt": round(m.total_fees_usdt, 4),
                        "slippage_usdt": round(m.total_slippage_spread_usdt, 4),
                        "real_funding_pnl_usdt": round(m.total_funding_pnl_usdt, 4),
                        "profit_factor": (
                            round(m.profit_factor, 4) if m.profit_factor is not None else None
                        ),
                        "expectancy_usdt": round(m.expectancy_usdt, 4),
                        "expectancy_r": round(m.expectancy_r, 4),
                        "win_rate_pct": round(m.win_rate_pct, 2),
                        "max_drawdown_pct": round(m.max_drawdown_pct, 4),
                        "liquidations": liq,
                        "insufficient_evidence": m.insufficient_evidence,
                        "rejected_below_min_qty": rej.get("BELOW_MIN_QTY", 0),
                        "rejected_stop_beyond_liq": rej.get("STOP_BEYOND_LIQUIDATION", 0),
                        "rejected_max_positions": rej.get("MAX_POSITIONS_REACHED", 0),
                        "hybrid_001_net_usdt": st01["net_usdt"],
                        "hybrid_001_net_pct": st01["net_pct"],
                        "hybrid_001_pf": st01["pf"],
                        "hybrid_003_net_usdt": st03["net_usdt"],
                        "hybrid_003_net_pct": st03["net_pct"],
                        "hybrid_003_pf": st03["pf"],
                        "verdict": verdict,
                    }
                )

                if cand.side_mode == "LONG_AND_SHORT":
                    for sc, ms in (
                        ("COMBINED", bd.combined),
                        ("LONG", bd.long_only),
                        ("SHORT", bd.short_only),
                    ):
                        holdout_side_rows.append(
                            {
                                "candidate_id": cand.candidate_id,
                                "profile_id": prof.id,
                                "scope": sc,
                                "trades_total": ms.trades_total,
                                "net_return_usdt": round(ms.net_return_usdt, 4),
                                "net_return_pct": round(ms.net_return_pct, 4),
                                "profit_factor": (
                                    round(ms.profit_factor, 4)
                                    if ms.profit_factor is not None
                                    else None
                                ),
                                "expectancy_r": round(ms.expectancy_r, 4),
                                "win_rate_pct": round(ms.win_rate_pct, 2),
                                "max_drawdown_pct": round(ms.max_drawdown_pct, 4),
                                "insufficient_evidence": ms.insufficient_evidence,
                            }
                        )

            # 2. Comparativo extra de banca e alavancagem no holdout de 2026 (20/50 USDT x 5x/10x)
            for b_prof in bankroll_profiles:
                sim_b, m_b, _ = _simulate_macro_subwindow(
                    cand=cand,
                    prefix_bars=prefix,
                    window_start_idx=w_start,
                    contract=contract,
                    profile=b_prof,
                    funding_events=fe_real,
                    min_trades=settings.min_trades_holdout,
                )
                rej_b = Counter(
                    (o.rejection_reason or "UNKNOWN")
                    for o in sim_b.orders
                    if o.state == OrderState.CANCELLED_RISK
                )
                liq_b = sum(
                    1 for p in sim_b.positions if p.state == PositionState.CLOSED_LIQUIDATION
                )
                bankroll_rows.append(
                    {
                        "candidate_id": cand.candidate_id,
                        "profile_id": b_prof.id,
                        "capital_usdt": b_prof.capital_usdt,
                        "leverage": b_prof.initial_leverage,
                        "orders_total": len(sim_b.orders),
                        "trades_executed": m_b.trades_total,
                        "rejected_below_min_qty": rej_b.get("BELOW_MIN_QTY", 0),
                        "rejected_stop_beyond_liq": rej_b.get("STOP_BEYOND_LIQUIDATION", 0),
                        "rejected_max_positions": rej_b.get("MAX_POSITIONS_REACHED", 0),
                        "net_return_usdt": round(m_b.net_return_usdt, 4),
                        "net_return_pct": round(m_b.net_return_pct, 4),
                        "profit_factor": (
                            round(m_b.profit_factor, 4) if m_b.profit_factor is not None else None
                        ),
                        "max_drawdown_pct": round(m_b.max_drawdown_pct, 4),
                        "liquidations": liq_b,
                    }
                )

    _write_csv(out / "stage_b_holdout_2026_results.csv", holdout_rows)
    _write_json(out / "stage_b_holdout_2026_results.json", holdout_rows)
    _write_csv(out / "stage_b_holdout_side_breakdown.csv", holdout_side_rows)
    _write_csv(out / "stage_b_bankroll_comparison.csv", bankroll_rows)

    manifest = {
        "git_commit_sha": resolve_git_commit_sha(),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "parameters_frozen": True,
        "frozen_parameters_hash": compute_parameters_hash(
            {
                "candidates": [c.candidate_id for c in BATCH2_CANDIDATES],
                "stop": FROZEN_STOP.model_dump(mode="json"),
                "exit": FROZEN_EXIT.model_dump(mode="json"),
            }
        ),
        "window_utc": {"start": _iso(settings.start_ms), "end_exclusive": _iso(settings.end_ms)},
        "stage_a_candidates_tested": [c.candidate_id for c in BATCH2_CANDIDATES],
        "stage_a_approved_for_holdout": [c.candidate_id for c in approved_candidates],
        "stage_b_holdout_unlock_audit": unlock_audit,
        "funding_real_audit": funding_audit,
    }
    _write_json(out / "manifest.json", manifest)
    return manifest
