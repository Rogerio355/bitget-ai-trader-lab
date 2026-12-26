"""Pipeline único Lote 3: Etapa A (calibração 80%) -> Gate -> Etapa B (holdout 2026).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; somente endpoints públicos read-only (zero API keys).
- Etapa A roda estritamente na calibração (80%: 2025-01-01 a ~2026-08-02) com holdout SELADO.
- Gate automático seleciona apenas candidatos aprovados nos 4 critérios objetivos.
- Etapa B desbloqueia o holdout de 2026 (~2026-08-02 a 2026-12-24) UMA ÚNICA VEZ via
  `unlock_holdout_for_final_test()` apenas para pares/TFs com aprovados na Etapa A,
  avaliando em reference_20_5x, reference_50_5x e research_unconstrained com funding real
  dos últimos 90 dias + estresse conservador de 0,01%/0,03%/8h no trecho sem histórico.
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
from bitget_lab.data import BitgetPublicClient, MarketDataCache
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
from bitget_lab.research.batch3_altcoins import (
    _collect_symbol_series,
    _derive_batch3_profiles,
    ensure_causal_structural_stop_levels,
)
from bitget_lab.research.robustness_batch1 import (
    EIGHT_HOURS_MS,
    _adverse_funding_stress_on_positions,
    _synthetic_8h_funding,
)
from bitget_lab.risk import ContractSpec, ExitManagementConfig, StopModelConfig
from bitget_lab.strategies import SideMode, generate_strategy_signals

DAY_MS = 86_400_000
FROZEN_EXEC = ExecutionConfig()


@dataclass(frozen=True)
class Batch3FrozenCandidate:
    """Candidato congelado do Lote 3 para Etapa A + Gate + Etapa B."""

    candidate_id: str
    symbol: str
    timeframe: str
    strategy_id: str
    side_mode: SideMode
    stop_mode: str  # "native_atr" ou "structural"
    macro_ema_period: int = 200

    @property
    def stop_config(self) -> StopModelConfig:
        if self.stop_mode == "structural":
            return StopModelConfig(mode="structural", structural_buffer_atr=0.10)
        return StopModelConfig(mode="atr", atr_multiplier=2.0)

    @property
    def exit_config(self) -> ExitManagementConfig:
        return ExitManagementConfig(target_r_multiple=2.0)


# Os 6 candidatos diversificados aprovados pelo usuário (parâmetros 100% congelados)
BATCH3_CANDIDATES: tuple[Batch3FrozenCandidate, ...] = (
    Batch3FrozenCandidate(
        "SUPERUSDT|2H|C21|SHORT|4H_EMA200", "SUPERUSDT", "2H", "C21", "SHORT", "native_atr"
    ),
    Batch3FrozenCandidate(
        "ENAUSDT|2H|C43|SHORT|4H_EMA200", "ENAUSDT", "2H", "C43", "SHORT", "native_atr"
    ),
    Batch3FrozenCandidate(
        "STRKUSDT|2H|S36|LONG_AND_SHORT|4H_EMA200|STRUCTURAL_2.0R",
        "STRKUSDT",
        "2H",
        "S36",
        "LONG_AND_SHORT",
        "structural",
    ),
    Batch3FrozenCandidate(
        "WLDUSDT|2H|S04|SHORT|4H_EMA200|STRUCTURAL_2.0R",
        "WLDUSDT",
        "2H",
        "S04",
        "SHORT",
        "structural",
    ),
    Batch3FrozenCandidate(
        "STRKUSDT|1H|C43|SHORT|4H_EMA200", "STRKUSDT", "1H", "C43", "SHORT", "native_atr"
    ),
    Batch3FrozenCandidate(
        "SUIUSDT|15m|C34|LONG|4H_EMA200", "SUIUSDT", "15m", "C34", "LONG", "native_atr"
    ),
)


@dataclass(frozen=True)
class Batch3ValidationHoldoutSettings:
    """Parâmetros reprodutíveis da rodada única do Lote 3."""

    start_ms: int
    end_ms: int
    mc_simulations: int = 1000
    mc_seed: int = 42
    min_trades_calibration: int = 50
    min_trades_holdout: int = 30
    wf_windows_target: int = 5
    output_dir: str = "reports/lote_3_validacao_holdout_2026"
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


def _neighbors_for_candidate(
    cand: Batch3FrozenCandidate,
) -> list[tuple[str, StopModelConfig, ExitManagementConfig]]:
    """Retorna vizinhos reais que efetivamente variam o comportamento de candles ou indicadores."""
    if cand.stop_mode == "structural":
        out = []
        for buf in (0.05, 0.10, 0.20):
            for tp in (1.5, 2.0, 2.5):
                if buf == 0.10 and tp == 2.0:
                    continue
                out.append(
                    (
                        f"struct_buf{buf}_tp{tp}r",
                        StopModelConfig(mode="structural", structural_buffer_atr=buf),
                        ExitManagementConfig(target_r_multiple=tp),
                    )
                )
        return out
    # Para padrões de candles (stop nativo), varia target_r_multiple e time_stop_bars
    out = []
    for tp in (1.5, 1.75, 2.25, 2.5):
        out.append(
            (
                f"tp{tp}r_notime",
                cand.stop_config,
                ExitManagementConfig(target_r_multiple=tp),
            )
        )
    for tp in (1.5, 2.0, 2.5):
        out.append(
            (
                f"tp{tp}r_ts48",
                cand.stop_config,
                ExitManagementConfig(target_r_multiple=tp, time_stop_bars=48),
            )
        )
    return out


def _wf_arms_for_candidate(
    cand: Batch3FrozenCandidate,
) -> list[tuple[str, StopModelConfig, ExitManagementConfig]]:
    if cand.stop_mode == "structural":
        return [
            ("struct_0.10_2.0R", cand.stop_config, ExitManagementConfig(target_r_multiple=2.0)),
            (
                "struct_0.05_1.5R",
                StopModelConfig(mode="structural", structural_buffer_atr=0.05),
                ExitManagementConfig(target_r_multiple=1.5),
            ),
            (
                "struct_0.20_2.5R",
                StopModelConfig(mode="structural", structural_buffer_atr=0.20),
                ExitManagementConfig(target_r_multiple=2.5),
            ),
            ("struct_0.10_1.5R", cand.stop_config, ExitManagementConfig(target_r_multiple=1.5)),
        ]
    return [
        ("native_2.0R", cand.stop_config, ExitManagementConfig(target_r_multiple=2.0)),
        ("native_1.5R", cand.stop_config, ExitManagementConfig(target_r_multiple=1.5)),
        ("native_2.5R", cand.stop_config, ExitManagementConfig(target_r_multiple=2.5)),
        (
            "native_2.0R_ts48",
            cand.stop_config,
            ExitManagementConfig(target_r_multiple=2.0, time_stop_bars=48),
        ),
    ]


def _simulate_subwindow(
    *,
    cand: Batch3FrozenCandidate,
    prefix_bars: Sequence[OHLCVBar],
    macro_4h_bars: Sequence[OHLCVBar],
    window_start_idx: int,
    contract: ContractSpec,
    profile: AccountProfile,
    stop_config: StopModelConfig | None = None,
    exit_config: ExitManagementConfig | None = None,
    funding_events: Sequence[FundingEvent] = (),
    min_trades: int = 30,
) -> tuple[SimulationResult, PerformanceMetrics, SideBreakdownMetrics]:
    """Simula `prefix_bars[window_start_idx:]` com warmup causal e filtro 4H_EMA200_CAUSAL."""
    s_cfg = stop_config or cand.stop_config
    e_cfg = exit_config or cand.exit_config
    end_idx = len(prefix_bars)
    win_bars = prefix_bars[window_start_idx:end_idx]
    cut_ts = win_bars[-1].close_timestamp_ms
    clipped_4h = tuple(b for b in macro_4h_bars if b.close_timestamp_ms <= cut_ts)

    entries, exits = generate_strategy_signals(
        strategy_id=cand.strategy_id,
        bars=prefix_bars,
        side_mode=cand.side_mode,
        stop_config=s_cfg,
        exit_config=e_cfg,
    )
    entries = apply_macro_regime_filter(
        entries, prefix_bars, clipped_4h, ema_period=cand.macro_ema_period
    )
    if s_cfg.mode == "structural":
        entries = ensure_causal_structural_stop_levels(entries, prefix_bars)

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


def _run_walk_forward(
    *,
    cand: Batch3FrozenCandidate,
    cal_bars: Sequence[OHLCVBar],
    macro_4h_bars: Sequence[OHLCVBar],
    contract: ContractSpec,
    profile: AccountProfile,
    n_windows: int = 5,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Walk-forward causal proporcional ao tamanho da calibração (zero vazamento)."""
    n = len(cal_bars)
    # Divide a calibração em train ~35% + n_windows janelas OOS sequenciais (~12% cada)
    oos_bars = max(50, int(n * 0.60 / n_windows))
    train_bars = max(100, n - n_windows * oos_bars)
    arms = _wf_arms_for_candidate(cand)
    criteria = RankingCriteriaConfig(min_trades=10)

    windows: list[dict[str, Any]] = []
    pos_windows = 0
    selected_labels: list[str] = []
    oos_total_trades = 0
    oos_combined_net = 0.0

    for w_idx in range(n_windows):
        start = w_idx * oos_bars
        train_end = start + train_bars
        oos_end = train_end + oos_bars
        if oos_end > n:
            break

        c_inputs: list[RankingCandidateInput] = []
        c_map: dict[str, tuple[StopModelConfig, ExitManagementConfig, PerformanceMetrics]] = {}
        for lbl, s_cfg, e_cfg in arms:
            _, m_tr, _ = _simulate_subwindow(
                cand=cand,
                prefix_bars=cal_bars[:train_end],
                macro_4h_bars=macro_4h_bars,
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

        _, m_oos, _ = _simulate_subwindow(
            cand=cand,
            prefix_bars=cal_bars[:oos_end],
            macro_4h_bars=macro_4h_bars,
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
                "oos_trades": m_oos.trades_total,
                "oos_net_usdt": round(m_oos.net_return_usdt, 4),
                "oos_net_pct": round(m_oos.net_return_pct, 4),
                "oos_pf": round(m_oos.profit_factor, 4)
                if m_oos.profit_factor is not None
                else None,
                "oos_dd_pct": round(m_oos.max_drawdown_pct, 4),
            }
        )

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


def _eval_hybrid_funding_stress(
    *,
    cand: Batch3FrozenCandidate,
    sim: SimulationResult,
    prefix_bars: Sequence[OHLCVBar],
    macro_4h_bars: Sequence[OHLCVBar],
    window_start_idx: int,
    contract: ContractSpec,
    profile: AccountProfile,
    real_funding: Sequence[FundingEvent],
    adverse_rate_per_8h: float,
    min_trades: int,
) -> dict[str, Any]:
    """Funding real dos últimos 90d + estresse conservador `adverse_rate` no trecho sem dados."""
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
        _, m_st, _ = _simulate_subwindow(
            cand=cand,
            prefix_bars=prefix_bars,
            macro_4h_bars=macro_4h_bars,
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

    closed = [p for p in sim.positions if not p.is_open]
    extra_cost = 0.0
    pnls: list[float] = []
    for p in closed:
        exit_ts = min(p.exit_timestamp_ms or p.entry_timestamp_ms, real_start_ts)
        first = ((p.entry_timestamp_ms + EIGHT_HOURS_MS - 1) // EIGHT_HOURS_MS) * EIGHT_HOURS_MS
        ev_cnt = (1 + (exit_ts - 1 - first) // EIGHT_HOURS_MS) if exit_ts > first else 0
        e_idx = p.exit_bar if p.exit_bar is not None else p.entry_bar
        eb = win_bars[min(e_idx, len(win_bars) - 1)]
        ref_px = 0.5 * (p.entry_price + (eb.mark_close or eb.close))
        cost = ev_cnt * p.initial_qty * ref_px * adverse_rate_per_8h
        extra_cost += cost
        pnls.append(p.net_pnl_usdt - cost)
    net = sum(pnls)
    wins = sum(x for x in pnls if x > 0)
    losses = abs(sum(x for x in pnls if x < 0))
    pf = (wins / losses) if losses > 0 else (None if wins == 0 else float("inf"))
    eq = profile.capital_usdt
    peak = eq
    max_dd = 0.0
    for pnl in pnls:
        eq += pnl
        peak = max(peak, eq)
        if peak > 0:
            max_dd = max(max_dd, 100.0 * (peak - eq) / peak)
    real_fpnl = sum(p.funding_pnl_usdt for p in closed)
    return {
        "funding_pnl_usdt": round(real_fpnl - extra_cost, 4),
        "net_usdt": round(net, 4),
        "net_pct": round(100.0 * net / profile.capital_usdt, 4),
        "pf": None if pf is None or pf == float("inf") else round(pf, 4),
        "dd_pct": round(max_dd, 4),
        "survives": net > 0.0 and (pf is None or pf > 1.0),
    }


def run_batch3_validation_and_holdout(
    settings: Batch3ValidationHoldoutSettings,
    *,
    candidates: Sequence[Batch3FrozenCandidate] = BATCH3_CANDIDATES,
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
    p20, p50 = _derive_batch3_profiles(prof_ref)

    contracts = {c.symbol: c for c in client.fetch_contracts()}

    # Coleta apenas os pares/TFs estritamente necessários para os candidatos
    tfs_by_sym: dict[str, set[str]] = {}
    for c in candidates:
        tfs_by_sym.setdefault(c.symbol, set()).add(c.timeframe)

    series_map: dict[str, dict[str, tuple[OHLCVBar, ...]]] = {}
    real_funding: dict[str, tuple[FundingEvent, ...]] = {}
    funding_audit: list[dict[str, Any]] = []

    for sym, tf_set in sorted(tfs_by_sym.items()):
        s_map, _ = _collect_symbol_series(
            client=client,
            symbol=sym,
            start_ms=settings.start_ms,
            end_ms=settings.end_ms,
            timeframes=tuple(sorted(tf_set)),
        )
        series_map[sym] = s_map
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

    # Split 60/20/20 (holdout 100% SELADO durante toda a Etapa A)
    splits: dict[tuple[str, str], Any] = {}
    for sym, tf_set in tfs_by_sym.items():
        for tf in tf_set:
            splits[(sym, tf)] = split_dataset_chronologically(series_map[sym][tf])

    # ======================================================================================
    # ETAPA A — VALIDAÇÃO DE ROBUSTEZ NA CALIBRAÇÃO (80%), HOLDOUT 2026 SELADO
    # ======================================================================================
    wf_summaries: list[dict[str, Any]] = []
    wf_windows: list[dict[str, Any]] = []
    sens_rows: list[dict[str, Any]] = []
    mc_rows: list[dict[str, Any]] = []
    stress_a_rows: list[dict[str, Any]] = []
    side_a_rows: list[dict[str, Any]] = []
    gate_rows: list[dict[str, Any]] = []
    approved: list[Batch3FrozenCandidate] = []

    for cand in candidates:
        cal_bars = splits[(cand.symbol, cand.timeframe)].calibration_bars
        macro_4h = series_map[cand.symbol]["4H"]
        contract = contracts[cand.symbol]

        # Avalia em reference_20_5x (critério principal do gate) e research_unconstrained
        gate_info: dict[str, Any] = {}
        for prof in (p20, prof_unc):
            sim, m_base, bd = _simulate_subwindow(
                cand=cand,
                prefix_bars=cal_bars,
                macro_4h_bars=macro_4h,
                window_start_idx=0,
                contract=contract,
                profile=prof,
                min_trades=settings.min_trades_calibration,
            )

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
                        }
                    )

            wf_sum, wf_wins = _run_walk_forward(
                cand=cand,
                cal_bars=cal_bars,
                macro_4h_bars=macro_4h,
                contract=contract,
                profile=prof,
                n_windows=settings.wf_windows_target,
            )
            wf_summaries.append(wf_sum)
            wf_windows.extend(wf_wins)

            neighbors: list[tuple[str, PerformanceMetrics]] = []
            for lbl, s_cfg, e_cfg in _neighbors_for_candidate(cand):
                _, m_nb, _ = _simulate_subwindow(
                    cand=cand,
                    prefix_bars=cal_bars,
                    macro_4h_bars=macro_4h,
                    window_start_idx=0,
                    contract=contract,
                    profile=prof,
                    stop_config=s_cfg,
                    exit_config=e_cfg,
                    min_trades=settings.min_trades_calibration,
                )
                neighbors.append((lbl, m_nb))
            sens = analyze_parameter_sensitivity(
                center_label="frozen_center", center_metrics=m_base, neighbors=neighbors
            )
            sens_rows.append(
                {
                    "candidate_id": cand.candidate_id,
                    "profile_id": prof.id,
                    "center_net_pct": round(sens.center_net_return_pct, 4),
                    "neighbors_count": sens.neighbors_count,
                    "positive_neighbors_ratio": round(sens.positive_neighbors_ratio, 4),
                    "neighbor_mean_expectancy_r": round(sens.neighbor_mean_expectancy_r, 4),
                    "stability_ratio": round(sens.stability_ratio, 4),
                    "is_isolated_peak": sens.is_isolated_peak,
                    "diagnosis": sens.diagnosis,
                }
            )

            mc = bootstrap_positions_drawdown(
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
                    "simulations_count": mc.simulations_count,
                    "trades_sampled": mc.trades_count,
                    "dd_pct_p50": round(mc.dd_pct_p50, 4),
                    "dd_pct_p95": round(mc.dd_pct_p95, 4),
                    "dd_pct_p99": round(mc.dd_pct_p99, 4),
                    "dd_pct_worst": round(mc.dd_pct_worst, 4),
                    "breach_prob_dd_25pct": round(mc.breach_probability_pct, 4),
                    "ruin_prob_pct": round(mc.ruin_probability_pct, 4),
                    "net_return_p05_usdt": round(mc.net_return_p05_usdt, 4),
                    "net_return_p50_usdt": round(mc.net_return_p50_usdt, 4),
                }
            )

            st01 = _eval_hybrid_funding_stress(
                cand=cand,
                sim=sim,
                prefix_bars=cal_bars,
                macro_4h_bars=macro_4h,
                window_start_idx=0,
                contract=contract,
                profile=prof,
                real_funding=(),
                adverse_rate_per_8h=0.0001,
                min_trades=settings.min_trades_calibration,
            )
            st03 = _eval_hybrid_funding_stress(
                cand=cand,
                sim=sim,
                prefix_bars=cal_bars,
                macro_4h_bars=macro_4h,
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

            if prof.id == p20.id:
                gate_info = {
                    "survives_funding": st01["survives"] and st03["survives"],
                    "not_isolated_peak": not sens.is_isolated_peak,
                    "wf_pos_ratio": wf_sum["oos_positive_windows_ratio"],
                    "wf_ok": wf_sum["oos_positive_windows_ratio"] >= 0.50,
                    "mc_dd_p95": round(mc.dd_pct_p95, 4),
                    "mc_ok": mc.dd_pct_p95 <= 25.0,
                }

        reasons: list[str] = []
        if not gate_info["survives_funding"]:
            reasons.append("FAIL_FUNDING_STRESS")
        if not gate_info["not_isolated_peak"]:
            reasons.append("FAIL_ISOLATED_PEAK")
        if not gate_info["wf_ok"]:
            reasons.append("FAIL_WALK_FORWARD_LT_50PCT")
        if not gate_info["mc_ok"]:
            reasons.append("FAIL_MC_DD_P95_GT_25PCT")

        passed = len(reasons) == 0
        if passed:
            approved.append(cand)
        gate_rows.append(
            {
                "candidate_id": cand.candidate_id,
                "passed_stage_a_gate": passed,
                "survives_funding_stress": gate_info["survives_funding"],
                "not_isolated_peak": gate_info["not_isolated_peak"],
                "wf_positive_windows_ratio": gate_info["wf_pos_ratio"],
                "mc_dd_p95_pct": gate_info["mc_dd_p95"],
                "gate_reasons": ",".join(reasons) if reasons else "APPROVED",
            }
        )

    # Garantia explícita: antes da Etapa B, todos os holdouts permanecem 100% intocados
    for key, sp in splits.items():
        if not sp.holdout_is_untouched or sp.holdout_unlock_count != 0:
            raise RuntimeError(f"Holdout touched during Stage A for {key}!")

    _write_csv(out / "stage_a_walk_forward_summary.csv", wf_summaries)
    _write_csv(out / "stage_a_walk_forward_windows.csv", wf_windows)
    _write_csv(out / "stage_a_sensitivity.csv", sens_rows)
    _write_csv(out / "stage_a_monte_carlo.csv", mc_rows)
    _write_csv(out / "stage_a_funding_stress.csv", stress_a_rows)
    _write_csv(out / "stage_a_side_breakdown.csv", side_a_rows)
    _write_csv(out / "stage_a_gate.csv", gate_rows)

    # ======================================================================================
    # ETAPA B — DESBLOQUEIO ÚNICO DO HOLDOUT 2026 (SOMENTE PARES/TFs APROVADOS NA ETAPA A)
    # ======================================================================================
    holdout_rows: list[dict[str, Any]] = []
    holdout_side_rows: list[dict[str, Any]] = []
    unlock_audit: dict[str, Any] = {}

    if approved:
        needed_keys = sorted({(c.symbol, c.timeframe) for c in approved})
        holdout_map: dict[tuple[str, str], tuple[OHLCVBar, ...]] = {}
        for key in needed_keys:
            sp = splits[key]
            h_bars = sp.unlock_holdout_for_final_test()
            if sp.holdout_unlock_count != 1:
                raise RuntimeError(f"Expected single unlock == 1 for {key}.")
            holdout_map[key] = h_bars
            unlock_audit[f"{key[0]}_{key[1]}"] = {
                "holdout_bars": len(h_bars),
                "holdout_start_utc": _iso(h_bars[0].timestamp_ms),
                "holdout_end_utc": _iso(h_bars[-1].close_timestamp_ms),
                "holdout_unlock_count": sp.holdout_unlock_count,
            }

        for cand in approved:
            key = (cand.symbol, cand.timeframe)
            cal_bars = splits[key].calibration_bars
            h_bars = holdout_map[key]
            prefix = cal_bars + h_bars
            w_start = len(cal_bars)
            macro_4h = series_map[cand.symbol]["4H"]
            contract = contracts[cand.symbol]
            fe_real = real_funding[cand.symbol]

            for prof in (p20, p50, prof_unc):
                sim, m, bd = _simulate_subwindow(
                    cand=cand,
                    prefix_bars=prefix,
                    macro_4h_bars=macro_4h,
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

                st01 = _eval_hybrid_funding_stress(
                    cand=cand,
                    sim=sim,
                    prefix_bars=prefix,
                    macro_4h_bars=macro_4h,
                    window_start_idx=w_start,
                    contract=contract,
                    profile=prof,
                    real_funding=fe_real,
                    adverse_rate_per_8h=0.0001,
                    min_trades=settings.min_trades_holdout,
                )
                st03 = _eval_hybrid_funding_stress(
                    cand=cand,
                    sim=sim,
                    prefix_bars=prefix,
                    macro_4h_bars=macro_4h,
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
                        "rejected_below_min_notional": rej.get("BELOW_MIN_NOTIONAL", 0),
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

    _write_csv(out / "stage_b_holdout_2026_results.csv", holdout_rows)
    _write_json(out / "stage_b_holdout_2026_results.json", holdout_rows)
    _write_csv(out / "stage_b_holdout_side_breakdown.csv", holdout_side_rows)

    manifest = {
        "git_commit_sha": resolve_git_commit_sha(),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "parameters_frozen": True,
        "frozen_parameters_hash": compute_parameters_hash(
            {"candidates": [c.candidate_id for c in candidates]}
        ),
        "window_utc": {"start": _iso(settings.start_ms), "end_exclusive": _iso(settings.end_ms)},
        "stage_a_candidates_tested": [c.candidate_id for c in candidates],
        "stage_a_approved_for_holdout": [c.candidate_id for c in approved],
        "stage_b_holdout_unlock_audit": unlock_audit,
        "funding_real_audit": funding_audit,
    }
    _write_json(out / "manifest.json", manifest)
    return manifest
