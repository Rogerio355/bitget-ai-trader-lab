"""Avaliação Final Única (single-use) no Holdout de 20% do Lote Empírico 1.

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; somente endpoints públicos read-only (zero API keys).
- Parâmetros 100% CONGELADOS (nenhuma recalibração, nenhum ajuste de filtro).
- `unlock_holdout_for_final_test()` é chamado EXATAMENTE 1 vez por série (`unlock_count == 1`).
- Avalia EXCLUSIVAMENTE os 5 candidatos aprovados nos perfis `research_unconstrained` e
  `reference_baseline` (~US$ 20, 10x, máx. 2 posições).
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
    SideBreakdownMetrics,
    compute_parameters_hash,
    compute_performance_metrics,
    compute_side_breakdown,
    resolve_git_commit_sha,
    split_dataset_chronologically,
)
from bitget_lab.research.robustness_batch1 import (
    _adverse_funding_stress_on_positions,
    _synthetic_8h_funding,
)
from bitget_lab.risk import ContractSpec, ExitManagementConfig, StopModelConfig
from bitget_lab.strategies import (
    FilterName,
    SideMode,
    apply_confluence_filters,
    generate_strategy_signals,
)


@dataclass(frozen=True)
class FrozenHoldoutCandidate:
    """Candidato com parâmetros congelados para avaliação única no holdout."""

    candidate_id: str
    symbol: str
    timeframe: str
    strategy_id: str
    side_mode: SideMode
    filters: tuple[FilterName, ...] = ()


# Lista EXATA e congelada dos 5 candidatos aprovados pelo usuário (nenhum outro permitido)
FROZEN_CANDIDATES: tuple[FrozenHoldoutCandidate, ...] = (
    FrozenHoldoutCandidate(
        "BTCUSDT|4H|S59|LONG_AND_SHORT", "BTCUSDT", "4H", "S59", "LONG_AND_SHORT"
    ),
    FrozenHoldoutCandidate(
        "BTCUSDT|4H|S04|LONG_AND_SHORT", "BTCUSDT", "4H", "S04", "LONG_AND_SHORT"
    ),
    FrozenHoldoutCandidate("BTCUSDT|4H|C44|LONG", "BTCUSDT", "4H", "C44", "LONG"),
    FrozenHoldoutCandidate(
        "SOLUSDT|1H|C24|LONG|volume_confirm",
        "SOLUSDT",
        "1H",
        "C24",
        "LONG",
        filters=("volume_confirm",),
    ),
    FrozenHoldoutCandidate(
        "SOLUSDT|1H|C24|LONG|atr_activity",
        "SOLUSDT",
        "1H",
        "C24",
        "LONG",
        filters=("atr_activity",),
    ),
)

# Parâmetros de stop/saída/execução 100% congelados (idênticos ao baseline Lote 1)
FROZEN_STOP_CONFIG = StopModelConfig(mode="atr", atr_multiplier=2.0)
FROZEN_EXIT_CONFIG = ExitManagementConfig(target_r_multiple=2.0)
FROZEN_EXECUTION_CONFIG = ExecutionConfig()


@dataclass(frozen=True)
class HoldoutFinalSettings:
    """Parâmetros reprodutíveis da avaliação final única no holdout de 20%."""

    start_ms: int
    end_ms: int
    min_trades: int = 30
    output_dir: str = "reports/holdout_final_lote_1"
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


def _simulate_holdout_causally(
    *,
    cand: FrozenHoldoutCandidate,
    calibration_bars: Sequence[OHLCVBar],
    holdout_bars: Sequence[OHLCVBar],
    contract: ContractSpec,
    profile: AccountProfile,
    funding_events: Sequence[FundingEvent] = (),
    min_trades: int = 30,
) -> tuple[SimulationResult, PerformanceMetrics, SideBreakdownMetrics]:
    """Avalia exclusivamente `holdout_bars` usando `calibration_bars` apenas para warmup causal."""
    prefix_bars = tuple(calibration_bars) + tuple(holdout_bars)
    win_start = len(calibration_bars)
    end_idx = len(prefix_bars)

    entries, exits = generate_strategy_signals(
        strategy_id=cand.strategy_id,
        bars=prefix_bars,
        side_mode=cand.side_mode,
        stop_config=FROZEN_STOP_CONFIG,
        exit_config=FROZEN_EXIT_CONFIG,
    )
    if cand.filters:
        entries = apply_confluence_filters(entries, prefix_bars, cand.filters)

    shifted_entries: list[EntrySignal] = [
        replace(s, signal_bar_index=s.signal_bar_index - win_start)
        for s in entries
        if win_start <= s.signal_bar_index < end_idx
    ]
    shifted_exits: list[ExitSignal] = [
        replace(x, signal_bar_index=x.signal_bar_index - win_start)
        for x in exits
        if win_start <= x.signal_bar_index < end_idx
    ]

    h_start_ts = holdout_bars[0].timestamp_ms
    h_end_ts = holdout_bars[-1].close_timestamp_ms
    win_funding = [fev for fev in funding_events if h_start_ts <= fev.timestamp_ms < h_end_ts]

    engine = SimulatedExecutionEngine(
        contract=contract, profile=profile, config=FROZEN_EXECUTION_CONFIG
    )
    sim = engine.run(
        holdout_bars,
        entry_signals=shifted_entries,
        exit_signals=shifted_exits,
        funding_events=win_funding,
    )
    side_filter = None if cand.side_mode == "LONG_AND_SHORT" else cand.side_mode
    metrics = compute_performance_metrics(
        sim,
        timeframe=cand.timeframe,
        bars_count=len(holdout_bars),
        side_filter=side_filter,
        min_trades_threshold=min_trades,
    )
    breakdown = compute_side_breakdown(
        sim,
        timeframe=cand.timeframe,
        bars_count=len(holdout_bars),
        min_trades_threshold=min_trades,
    )
    return sim, metrics, breakdown


def _verdict_for_row(
    *,
    m: PerformanceMetrics,
    liq_count: int,
    survives_001: bool,
    survives_003: bool,
) -> str:
    if m.trades_total == 0:
        return "REPROVADA_SEM_TRADES"
    if liq_count > 0:
        return "REPROVADA_LIQUIDACAO"
    if m.net_return_usdt <= 0.0 or (m.profit_factor is not None and m.profit_factor <= 1.0):
        return "REPROVADA_RETORNO_NEGATIVO_NO_HOLDOUT"
    if m.max_drawdown_pct > 25.0:
        return "REPROVADA_DRAWDOWN_ACIMA_25PCT"
    if not survives_001 or not survives_003:
        return "NAO_SOBREVIVE_ESTRESSE_FUNDING"
    if m.insufficient_evidence:
        return "POSITIVA_EVIDENCIA_INSUFICIENTE"
    return "APROVADA_NO_HOLDOUT"


def run_holdout_final_evaluation(
    settings: HoldoutFinalSettings,
    *,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Desbloqueia o holdout 20% UMA ÚNICA VEZ e avalia exclusivamente os 5 candidatos."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("Live trading is permanently disabled.")

    out = Path(settings.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    cache = MarketDataCache(settings.cache_dir)
    client = client or BitgetPublicClient(cache=cache)
    lab = load_lab_config()
    prof_unc = lab.get_profile("research_unconstrained")
    prof_ref = lab.get_profile("reference_baseline")

    contracts = {c.symbol: c for c in client.fetch_contracts()}

    # Coleta idêntica ao Lote 1 (BTCUSDT 4H e SOLUSDT 1H)
    series_raw: dict[tuple[str, str], tuple[OHLCVBar, ...]] = {}
    for sym, tf in (("BTCUSDT", "4H"), ("SOLUSDT", "1H")):
        mkt, _ = client.fetch_candles(
            symbol=sym, timeframe=tf, start_ms=settings.start_ms, end_ms=settings.end_ms
        )
        mark, _ = client.fetch_candles(
            symbol=sym,
            timeframe=tf,
            start_ms=settings.start_ms,
            end_ms=settings.end_ms,
            is_mark_price=True,
        )
        series_raw[(sym, tf)] = merge_mark_price_into_bars(mkt, mark)

    # Split 60/20/20 e desbloqueio ÚNICO (single-use) do holdout de 20%
    splits: dict[tuple[str, str], Any] = {}
    holdouts: dict[tuple[str, str], tuple[OHLCVBar, ...]] = {}
    split_provenance: dict[str, dict[str, Any]] = {}

    for key, bars in series_raw.items():
        sp = split_dataset_chronologically(bars)
        h_bars = sp.unlock_holdout_for_final_test()
        if sp.holdout_unlock_count != 1:
            raise RuntimeError(f"Expected single unlock == 1, got {sp.holdout_unlock_count}.")
        splits[key] = sp
        holdouts[key] = h_bars
        split_provenance[f"{key[0]}_{key[1]}"] = {
            "total_bars": len(bars),
            "calibration_bars": len(sp.calibration_bars),
            "holdout_bars": len(h_bars),
            "holdout_start_utc": _iso(h_bars[0].timestamp_ms),
            "holdout_end_utc": _iso(h_bars[-1].close_timestamp_ms),
            "holdout_unlock_count": sp.holdout_unlock_count,
        }

    results_rows: list[dict[str, Any]] = []
    side_rows: list[dict[str, Any]] = []

    for cand in FROZEN_CANDIDATES:
        key = (cand.symbol, cand.timeframe)
        cal_bars = splits[key].calibration_bars
        h_bars = holdouts[key]
        contract = contracts[cand.symbol]

        for prof in (prof_unc, prof_ref):
            sim, m, bd = _simulate_holdout_causally(
                cand=cand,
                calibration_bars=cal_bars,
                holdout_bars=h_bars,
                contract=contract,
                profile=prof,
                min_trades=settings.min_trades,
            )

            # Contagem de rejeições e liquidações
            rej = Counter(
                (o.rejection_reason or "UNKNOWN")
                for o in sim.orders
                if o.state == OrderState.CANCELLED_RISK
            )
            liq_count = sum(1 for p in sim.positions if p.state == PositionState.CLOSED_LIQUIDATION)

            # Estresse conservador de funding (0.01%/8h e 0.03%/8h contra a posição)
            stress_summary: dict[str, dict[str, Any]] = {}
            for rate, tag in ((0.0001, "001"), (0.0003, "003")):
                if cand.side_mode == "LONG":
                    fe = _synthetic_8h_funding(
                        h_bars[0].timestamp_ms, h_bars[-1].close_timestamp_ms, +rate
                    )
                    _, m_st, _ = _simulate_holdout_causally(
                        cand=cand,
                        calibration_bars=cal_bars,
                        holdout_bars=h_bars,
                        contract=contract,
                        profile=prof,
                        funding_events=fe,
                        min_trades=settings.min_trades,
                    )
                    stress_summary[tag] = {
                        "cost": round(-m_st.total_funding_pnl_usdt, 4),
                        "net_usdt": round(m_st.net_return_usdt, 4),
                        "net_pct": round(m_st.net_return_pct, 4),
                        "pf": (
                            round(m_st.profit_factor, 4) if m_st.profit_factor is not None else None
                        ),
                        "dd_pct": round(m_st.max_drawdown_pct, 4),
                        "survives": m_st.net_return_usdt > 0.0
                        and (m_st.profit_factor is None or m_st.profit_factor > 1.0),
                    }
                else:
                    st = _adverse_funding_stress_on_positions(
                        sim=sim,
                        bars=h_bars,
                        adverse_rate_per_8h=rate,
                        initial_capital=prof.capital_usdt,
                    )
                    stress_summary[tag] = {
                        "cost": round(st["adverse_funding_cost_usdt"], 4),
                        "net_usdt": round(st["stressed_net_return_usdt"], 4),
                        "net_pct": round(st["stressed_net_return_pct"], 4),
                        "pf": st["stressed_profit_factor"],
                        "dd_pct": st["stressed_closed_max_dd_pct"],
                        "survives": st["survives_positive_net"],
                    }

            verdict = _verdict_for_row(
                m=m,
                liq_count=liq_count,
                survives_001=stress_summary["001"]["survives"],
                survives_003=stress_summary["003"]["survives"],
            )

            results_rows.append(
                {
                    "candidate_id": cand.candidate_id,
                    "symbol": cand.symbol,
                    "timeframe": cand.timeframe,
                    "strategy_id": cand.strategy_id,
                    "side_mode": cand.side_mode,
                    "filter": ",".join(cand.filters) if cand.filters else "NONE",
                    "profile_id": prof.id,
                    "orders_total": len(sim.orders),
                    "trades_total": m.trades_total,
                    "open_trades_remaining": m.open_trades_remaining,
                    "net_return_usdt": round(m.net_return_usdt, 4),
                    "net_return_pct": round(m.net_return_pct, 4),
                    "gross_return_usdt": round(m.gross_return_usdt, 4),
                    "fees_usdt": round(m.total_fees_usdt, 4),
                    "slippage_usdt": round(m.total_slippage_spread_usdt, 4),
                    "profit_factor": (
                        round(m.profit_factor, 4) if m.profit_factor is not None else None
                    ),
                    "expectancy_usdt": round(m.expectancy_usdt, 4),
                    "expectancy_r": round(m.expectancy_r, 4),
                    "win_rate_pct": round(m.win_rate_pct, 2),
                    "max_drawdown_pct": round(m.max_drawdown_pct, 4),
                    "liquidations": liq_count,
                    "insufficient_evidence": m.insufficient_evidence,
                    "rejected_below_min_qty": rej.get("BELOW_MIN_QTY", 0),
                    "rejected_below_min_notional": rej.get("BELOW_MIN_NOTIONAL", 0),
                    "rejected_stop_beyond_liq": rej.get("STOP_BEYOND_LIQUIDATION", 0),
                    "rejected_max_positions": rej.get("MAX_POSITIONS_REACHED", 0),
                    "rejections_all_json": json.dumps(dict(rej), sort_keys=True),
                    "stress_001_cost_usdt": stress_summary["001"]["cost"],
                    "stress_001_net_usdt": stress_summary["001"]["net_usdt"],
                    "stress_001_net_pct": stress_summary["001"]["net_pct"],
                    "stress_001_pf": stress_summary["001"]["pf"],
                    "stress_003_cost_usdt": stress_summary["003"]["cost"],
                    "stress_003_net_usdt": stress_summary["003"]["net_usdt"],
                    "stress_003_net_pct": stress_summary["003"]["net_pct"],
                    "stress_003_pf": stress_summary["003"]["pf"],
                    "verdict": verdict,
                }
            )

            # Separação explícita LONG vs SHORT para S59 e S04
            if cand.side_mode == "LONG_AND_SHORT":
                for scope_name, m_s in (
                    ("COMBINED", bd.combined),
                    ("LONG", bd.long_only),
                    ("SHORT", bd.short_only),
                ):
                    side_rows.append(
                        {
                            "candidate_id": cand.candidate_id,
                            "profile_id": prof.id,
                            "scope": scope_name,
                            "trades_total": m_s.trades_total,
                            "net_return_usdt": round(m_s.net_return_usdt, 4),
                            "net_return_pct": round(m_s.net_return_pct, 4),
                            "gross_return_usdt": round(m_s.gross_return_usdt, 4),
                            "fees_usdt": round(m_s.total_fees_usdt, 4),
                            "slippage_usdt": round(m_s.total_slippage_spread_usdt, 4),
                            "profit_factor": (
                                round(m_s.profit_factor, 4)
                                if m_s.profit_factor is not None
                                else None
                            ),
                            "expectancy_usdt": round(m_s.expectancy_usdt, 4),
                            "expectancy_r": round(m_s.expectancy_r, 4),
                            "win_rate_pct": round(m_s.win_rate_pct, 2),
                            "max_drawdown_pct": round(m_s.max_drawdown_pct, 4),
                            "insufficient_evidence": m_s.insufficient_evidence,
                        }
                    )

    _write_csv(out / "holdout_results.csv", results_rows)
    _write_json(out / "holdout_results.json", results_rows)
    _write_csv(out / "holdout_side_breakdown.csv", side_rows)
    _write_json(out / "holdout_side_breakdown.json", side_rows)

    frozen_params_hash = compute_parameters_hash(
        {
            "candidates": [c.candidate_id for c in FROZEN_CANDIDATES],
            "stop_config": FROZEN_STOP_CONFIG.model_dump(mode="json"),
            "exit_config": FROZEN_EXIT_CONFIG.model_dump(mode="json"),
            "execution_config": FROZEN_EXECUTION_CONFIG.model_dump(mode="json"),
        }
    )
    manifest = {
        "git_commit_sha": resolve_git_commit_sha(),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "evaluation_type": "SINGLE_USE_FINAL_HOLDOUT_20PCT",
        "parameters_frozen": True,
        "frozen_parameters_hash": frozen_params_hash,
        "candidates_evaluated": [c.candidate_id for c in FROZEN_CANDIDATES],
        "window_utc": {"start": _iso(settings.start_ms), "end_exclusive": _iso(settings.end_ms)},
        "splits_and_unlock_audit": split_provenance,
        "min_trades_threshold": settings.min_trades,
    }
    _write_json(out / "manifest.json", manifest)
    return manifest
