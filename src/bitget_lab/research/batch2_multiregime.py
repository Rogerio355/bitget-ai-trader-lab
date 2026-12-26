"""Lote Empírico 2: janela multi-regime (2024–2026), filtro de regime macro 4H e novo holdout 2026.

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; somente endpoints públicos read-only (zero API keys).
- O holdout de Q4/2025 do Lote 1 está ARQUIVADO e não é reutilizado para recalibrar as 5
  configurações reprovadas do Lote 1.
- Novo split cronológico 60% treino / 20% validação / 20% NOVO holdout selado em 2026
  (`holdout_is_untouched == True`, `holdout_unlock_count == 0`).
"""

from __future__ import annotations

import csv
import json
import math
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import AccountProfile, StrategyRegistry, load_lab_config
from bitget_lab.data import (
    BitgetPublicClient,
    MarketDataCache,
    align_htf_to_ltf,
    merge_mark_price_into_bars,
    timeframe_to_ms,
)
from bitget_lab.engine import (
    EntrySignal,
    ExecutionConfig,
    FundingEvent,
    OHLCVBar,
    SimulatedExecutionEngine,
)
from bitget_lab.engine.types import OrderState, PositionState
from bitget_lab.indicators import ema
from bitget_lab.metrics import (
    PerformanceMetrics,
    RankingCandidateInput,
    RankingCriteriaConfig,
    compute_parameters_hash,
    compute_performance_metrics,
    compute_side_breakdown,
    rank_candidates,
    resolve_git_commit_sha,
    split_dataset_chronologically,
)
from bitget_lab.research.first_batch import MTF_IDS, SIDE_MODES, SINGLE_TF_IDS, quality_to_dict
from bitget_lab.research.robustness_batch1 import (
    _adverse_funding_stress_on_positions,
    _synthetic_8h_funding,
)
from bitget_lab.risk import ContractSpec, ExitManagementConfig, StopModelConfig
from bitget_lab.strategies import generate_strategy_signals

DATA_SOURCE = "bitget_public_v2_real_multiregime"
DAY_MS = 86_400_000

# Configurações reprovadas e arquivadas do Lote 1 (nunca recalibrar sobre Q4/2025)
ARCHIVED_LOTE_1_IDS: tuple[str, ...] = (
    "BTCUSDT|4H|-|S59|LONG_AND_SHORT|NONE",
    "BTCUSDT|4H|-|S04|LONG_AND_SHORT|NONE",
    "BTCUSDT|4H|-|C44|LONG|NONE",
    "SOLUSDT|1H|-|C24|LONG|volume_confirm",
    "SOLUSDT|1H|-|C24|LONG|atr_activity",
)


@dataclass(frozen=True)
class Batch2Settings:
    """Parâmetros explícitos e reprodutíveis do Lote Empírico 2 (multi-regime)."""

    start_ms: int
    end_ms: int
    symbols: tuple[str, ...] = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
    timeframes: tuple[str, ...] = ("15m", "1H", "4H")
    mtf_pairs: tuple[tuple[str, str], ...] = (("15m", "1H"), ("1H", "4H"))
    macro_regime_ema_period: int = 200
    min_trades_calibration: int = 60
    top_n: int = 10
    max_workers: int = 4
    output_dir: str = "reports/lote_empirico_2"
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


def apply_macro_regime_filter(
    entry_signals: Sequence[EntrySignal],
    ltf_bars: Sequence[OHLCVBar],
    htf_4h_bars: Sequence[OHLCVBar],
    *,
    ema_period: int = 200,
) -> list[EntrySignal]:
    """Filtro estritamente causal de regime macro 4H (EMA200 sobre candles 4H fechados).

    - LONG só permitido se o último candle 4H FECHADO (`close_ts <= ltf.close_ts`) fechou > EMA200.
    - SHORT só permitido se o último candle 4H FECHADO fechou < EMA200.
    """
    if not entry_signals or not ltf_bars or not htf_4h_bars:
        return []

    htf_closes = [b.close for b in htf_4h_bars]
    htf_ema = ema(htf_closes, ema_period)
    ema_by_ts = {b.timestamp_ms: val for b, val in zip(htf_4h_bars, htf_ema, strict=True)}
    aligned_htf = align_htf_to_ltf(ltf_bars, htf_4h_bars)

    kept: list[EntrySignal] = []
    for sig in entry_signals:
        i = sig.signal_bar_index
        if i < 0 or i >= len(ltf_bars):
            continue
        h_bar = aligned_htf[i]
        if h_bar is None:
            continue
        e_val = ema_by_ts.get(h_bar.timestamp_ms, float("nan"))
        if not math.isfinite(e_val):
            continue
        if sig.side == "LONG" and h_bar.close > e_val:
            kept.append(sig)
        elif sig.side == "SHORT" and h_bar.close < e_val:
            kept.append(sig)
    return kept


def probe_bitget_api_retention(
    *,
    start_ms: int,
    end_ms: int,
    symbols: Sequence[str] = ("BTCUSDT", "ETHUSDT", "SOLUSDT"),
    timeframes: Sequence[str] = ("15m", "1H", "4H"),
    output_dir: str | Path = "reports/lote_empirico_2_probe",
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Sonda ultraleve (~20 chamadas) para verificar retenção histórica real da API Bitget."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("Live trading is permanently disabled.")

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    client = client or BitgetPublicClient(request_interval_seconds=0.12)

    checkpoints = [
        ("2024-01-01", int(datetime(2024, 1, 1, tzinfo=UTC).timestamp() * 1000)),
        ("2024-07-01", int(datetime(2024, 7, 1, tzinfo=UTC).timestamp() * 1000)),
        ("2025-01-01", int(datetime(2025, 1, 1, tzinfo=UTC).timestamp() * 1000)),
        ("2026-01-01", int(datetime(2026, 1, 1, tzinfo=UTC).timestamp() * 1000)),
    ]

    candle_probe_rows: list[dict[str, Any]] = []
    total_chunks_est = 0
    for sym in symbols:
        for tf in timeframes:
            step = timeframe_to_ms(tf)
            span_bars = max(1, (end_ms - start_ms) // step)
            chunks_per_kind = math.ceil(span_bars / 200)
            total_chunks_est += chunks_per_kind * 2  # market + mark

            cp_results: dict[str, int | None] = {}
            for label, cp_ms in checkpoints:
                if cp_ms >= end_ms:
                    cp_results[f"mkt_{label}"] = None
                    continue
                probe_end = min(cp_ms + step * 10, end_ms)
                mkt_bars, _ = client.fetch_candles(
                    symbol=sym,
                    timeframe=tf,
                    start_ms=cp_ms,
                    end_ms=probe_end,
                    use_cache=False,
                )
                cp_results[f"mkt_{label}"] = len(mkt_bars)

            # Também checa mark price em 2024-01-01
            mark_2024, _ = client.fetch_candles(
                symbol=sym,
                timeframe=tf,
                start_ms=checkpoints[0][1],
                end_ms=min(checkpoints[0][1] + step * 10, end_ms),
                is_mark_price=True,
                use_cache=False,
            )
            candle_probe_rows.append(
                {
                    "symbol": sym,
                    "timeframe": tf,
                    "expected_bars_full_window": span_bars,
                    "chunks_market_plus_mark": chunks_per_kind * 2,
                    "mark_2024-01-01": len(mark_2024),
                    **cp_results,
                }
            )

    # Sonda de funding real nos últimos 90 dias até `end_ms`
    funding_start = end_ms - 90 * DAY_MS
    funding_rows: list[dict[str, Any]] = []
    for sym in symbols:
        evs = client.fetch_funding_history(
            symbol=sym, start_ms=funding_start, end_ms=end_ms, use_cache=False
        )
        funding_rows.append(
            {
                "symbol": sym,
                "events_last_90d": len(evs),
                "oldest_utc": _iso(evs[0].timestamp_ms) if evs else None,
                "newest_utc": _iso(evs[-1].timestamp_ms) if evs else None,
            }
        )

    _write_csv(out / "api_retention_probe.csv", candle_probe_rows)
    _write_csv(out / "funding_retention_probe.csv", funding_rows)
    summary = {
        "git_commit_sha": resolve_git_commit_sha(),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "target_window_utc": {"start": _iso(start_ms), "end_exclusive": _iso(end_ms)},
        "total_http_chunks_market_and_mark": total_chunks_est,
        "estimated_fetch_minutes_at_0.35s_per_req": round(total_chunks_est * 0.35 / 60.0, 1),
        "candle_retention": candle_probe_rows,
        "funding_retention": funding_rows,
    }
    _write_json(out / "probe_summary.json", summary)
    return summary


def _run_macro_filtered_task(args: dict[str, Any]) -> dict[str, Any]:
    """Executa lote de estratégias com filtro de regime macro 4H EMA200 causal."""
    registry = StrategyRegistry.from_json_file()
    contract: ContractSpec = args["contract"]
    profile: AccountProfile = args["profile"]
    bars: tuple[OHLCVBar, ...] = args["bars"]
    htf_bars: tuple[OHLCVBar, ...] | None = args["htf_bars"]
    macro_4h_bars: tuple[OHLCVBar, ...] = args["macro_4h_bars"]
    funding_events: tuple[FundingEvent, ...] = args["funding"]
    tf: str = args["timeframe"]
    htf_tf: str | None = args["htf_timeframe"]
    ema_period: int = args["ema_period"]
    min_trades: int = args["min_trades"]

    stop_cfg = StopModelConfig(mode="atr", atr_multiplier=2.0)
    exit_cfg = ExitManagementConfig(target_r_multiple=2.0)
    engine = SimulatedExecutionEngine(contract=contract, profile=profile, config=ExecutionConfig())

    planned = executed = failed = discarded = 0
    rows: list[dict[str, Any]] = []

    for sid in args["ids"]:
        tpl = registry.get(sid)
        for side_mode in SIDE_MODES:
            planned += 1
            if side_mode == "LONG" and not tpl.supports_long:
                discarded += 1
                continue
            if side_mode == "SHORT" and not tpl.supports_short:
                discarded += 1
                continue
            if side_mode == "LONG_AND_SHORT" and not (tpl.supports_long and tpl.supports_short):
                discarded += 1
                continue
            try:
                entries, exits = generate_strategy_signals(
                    strategy_id=sid,
                    bars=bars,
                    side_mode=side_mode,
                    htf_bars=htf_bars if tpl.is_mtf else None,
                    stop_config=stop_cfg,
                    exit_config=exit_cfg,
                )
                entries = apply_macro_regime_filter(
                    entries, bars, macro_4h_bars, ema_period=ema_period
                )
                sim = engine.run(
                    bars,
                    entry_signals=entries,
                    exit_signals=exits,
                    funding_events=funding_events,
                )
                sf = None if side_mode == "LONG_AND_SHORT" else side_mode
                m = compute_performance_metrics(
                    sim,
                    timeframe=tf,
                    bars_count=len(bars),
                    side_filter=sf,
                    min_trades_threshold=min_trades,
                )
                executed += 1
                rows.append(
                    {
                        "symbol": contract.symbol,
                        "timeframe": tf,
                        "htf_timeframe": htf_tf or "",
                        "strategy_id": sid,
                        "side_mode": side_mode,
                        "macro_filter": f"4H_EMA{ema_period}",
                        "status": "executed",
                        "metrics": m.model_dump(mode="json"),
                    }
                )
            except Exception as exc:
                failed += 1
                rows.append(
                    {
                        "symbol": contract.symbol,
                        "timeframe": tf,
                        "htf_timeframe": htf_tf or "",
                        "strategy_id": sid,
                        "side_mode": side_mode,
                        "macro_filter": f"4H_EMA{ema_period}",
                        "status": "failed",
                        "error": str(exc),
                        "metrics": None,
                    }
                )

    assert planned == executed + failed + discarded
    return {
        "run_id": args["run_id"],
        "counts": {
            "planned": planned,
            "executed": executed,
            "failed": failed,
            "discarded": discarded,
        },
        "rows": rows,
    }


def run_empirical_batch_2(
    settings: Batch2Settings,
    *,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Executa o Lote Empírico 2 (multi-regime, filtro macro 4H, novo holdout 2026 SELADO)."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("Live trading is permanently disabled.")

    out = Path(settings.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    cache = MarketDataCache(settings.cache_dir)
    client = client or BitgetPublicClient(cache=cache)
    lab = load_lab_config()
    prof_a = lab.get_profile("research_unconstrained")
    prof_b = lab.get_profile("reference_baseline")

    contracts = {c.symbol: c for c in client.fetch_contracts()}
    quality: list[dict[str, Any]] = []
    series: dict[tuple[str, str], tuple[OHLCVBar, ...]] = {}
    funding: dict[str, tuple[FundingEvent, ...]] = {}

    for sym in settings.symbols:
        funding[sym] = client.fetch_funding_history(
            symbol=sym, start_ms=settings.start_ms, end_ms=settings.end_ms
        )
        for tf in settings.timeframes:
            mkt, q_mkt = client.fetch_candles(
                symbol=sym, timeframe=tf, start_ms=settings.start_ms, end_ms=settings.end_ms
            )
            mark, q_mark = client.fetch_candles(
                symbol=sym,
                timeframe=tf,
                start_ms=settings.start_ms,
                end_ms=settings.end_ms,
                is_mark_price=True,
            )
            quality.append(quality_to_dict(q_mkt, kind="market"))
            quality.append(quality_to_dict(q_mark, kind="mark"))
            series[(sym, tf)] = merge_mark_price_into_bars(mkt, mark)

    _write_csv(
        out / "data_quality_report.csv",
        [{k: v for k, v in q.items() if k != "gaps"} for q in quality],
    )
    _write_json(out / "data_quality_report.json", quality)

    # Novo split cronológico 60/20/20 — NOVO holdout em 2026 permanece 100% SELADO
    calib: dict[tuple[str, str], tuple[OHLCVBar, ...]] = {}
    split_rows: list[dict[str, Any]] = []
    for (sym, tf), bars in series.items():
        sp = split_dataset_chronologically(bars)
        cb = sp.calibration_bars
        calib[(sym, tf)] = cb
        if not sp.holdout_is_untouched:
            raise RuntimeError("New 2026 holdout must remain untouched.")
        split_rows.append(
            {
                "symbol": sym,
                "timeframe": tf,
                "total_bars": len(bars),
                "calibration_bars": len(cb),
                "calibration_start_utc": _iso(cb[0].timestamp_ms),
                "calibration_end_utc": _iso(cb[-1].close_timestamp_ms),
                "holdout_bars": sp.holdout_bars_count,
                "holdout_start_utc": _iso(sp.holdout_start_timestamp_ms),
                "holdout_is_untouched": sp.holdout_is_untouched,
                "holdout_unlock_count": sp.holdout_unlock_count,
            }
        )
    _write_csv(out / "chronological_split.csv", split_rows)

    # Fase A com filtro de regime macro 4H EMA200 causal
    tasks: list[dict[str, Any]] = []
    for sym in settings.symbols:
        for tf in settings.timeframes:
            bars = calib[(sym, tf)]
            cut = bars[-1].close_timestamp_ms
            macro_4h = tuple(b for b in series[(sym, "4H")] if b.close_timestamp_ms <= cut)
            fe = tuple(
                e
                for e in funding[sym]
                if bars[0].timestamp_ms <= e.timestamp_ms <= bars[-1].close_timestamp_ms
            )
            base = {
                "contract": contracts[sym],
                "profile": prof_a,
                "funding": fe,
                "macro_4h_bars": macro_4h,
                "ema_period": settings.macro_regime_ema_period,
                "min_trades": settings.min_trades_calibration,
            }
            tasks.append(
                {
                    **base,
                    "ids": SINGLE_TF_IDS,
                    "timeframe": tf,
                    "htf_timeframe": None,
                    "bars": bars,
                    "htf_bars": None,
                    "run_id": f"B2_A_{sym}_{tf}_single",
                }
            )
            for ltf, htf in settings.mtf_pairs:
                if ltf != tf:
                    continue
                htf_bars = tuple(b for b in series[(sym, htf)] if b.close_timestamp_ms <= cut)
                tasks.append(
                    {
                        **base,
                        "ids": MTF_IDS,
                        "timeframe": tf,
                        "htf_timeframe": htf,
                        "bars": bars,
                        "htf_bars": htf_bars,
                        "run_id": f"B2_A_{sym}_{tf}_mtf_{htf}",
                    }
                )

    if settings.max_workers > 1:
        with ProcessPoolExecutor(max_workers=settings.max_workers) as pool:
            results = list(pool.map(_run_macro_filtered_task, tasks))
    else:
        results = [_run_macro_filtered_task(t) for t in tasks]

    totals = Counter()
    accounting_rows: list[dict[str, Any]] = []
    cand_inputs: list[RankingCandidateInput] = []
    cand_meta: dict[str, dict[str, Any]] = {}
    for res in results:
        accounting_rows.append({"run_id": res["run_id"], **res["counts"]})
        totals.update(res["counts"])
        for r in res["rows"]:
            if r["status"] != "executed":
                continue
            cid = (
                f"{r['symbol']}|{r['timeframe']}|{r['htf_timeframe'] or '-'}|"
                f"{r['strategy_id']}|{r['side_mode']}|{r['macro_filter']}"
            )
            cand_inputs.append(
                RankingCandidateInput(
                    candidate_id=cid,
                    strategy_id=r["strategy_id"],
                    side_mode=r["side_mode"],
                    metrics=PerformanceMetrics.model_validate(r["metrics"]),
                )
            )
            cand_meta[cid] = r

    _write_csv(out / "phase_a_accounting.csv", accounting_rows)
    criteria = RankingCriteriaConfig(min_trades=settings.min_trades_calibration)
    ranked = rank_candidates(cand_inputs, criteria)
    _write_csv(out / "phase_a_ranking.csv", [e.model_dump(mode="json") for e in ranked])

    eligible = [e for e in ranked if e.eligible]
    top = eligible[: settings.top_n]

    # Fase B: Top 10 elegível em reference_baseline (~US$ 20) + estresse funding + LONG/SHORT
    phase_b: list[dict[str, Any]] = []
    side_rows: list[dict[str, Any]] = []
    for e in top:
        r = cand_meta[e.candidate_id]
        sym, tf, htf = r["symbol"], r["timeframe"], r["htf_timeframe"] or None
        bars = calib[(sym, tf)]
        cut = bars[-1].close_timestamp_ms
        macro_4h = tuple(b for b in series[(sym, "4H")] if b.close_timestamp_ms <= cut)
        htf_bars = (
            tuple(b for b in series[(sym, htf)] if b.close_timestamp_ms <= cut) if htf else None
        )
        fe = tuple(
            x
            for x in funding[sym]
            if bars[0].timestamp_ms <= x.timestamp_ms <= bars[-1].close_timestamp_ms
        )
        entries, exits = generate_strategy_signals(
            strategy_id=r["strategy_id"],
            bars=bars,
            side_mode=r["side_mode"],
            htf_bars=htf_bars,
            stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
            exit_config=ExitManagementConfig(target_r_multiple=2.0),
        )
        entries = apply_macro_regime_filter(
            entries, bars, macro_4h, ema_period=settings.macro_regime_ema_period
        )
        engine_b = SimulatedExecutionEngine(
            contract=contracts[sym], profile=prof_b, config=ExecutionConfig()
        )
        sim = engine_b.run(bars, entry_signals=entries, exit_signals=exits, funding_events=fe)
        sf = None if r["side_mode"] == "LONG_AND_SHORT" else r["side_mode"]
        m = compute_performance_metrics(
            sim,
            timeframe=tf,
            bars_count=len(bars),
            side_filter=sf,
            min_trades_threshold=settings.min_trades_calibration,
        )
        rej = Counter(
            (o.rejection_reason or "UNKNOWN")
            for o in sim.orders
            if o.state == OrderState.CANCELLED_RISK
        )
        liq = sum(1 for p in sim.positions if p.state == PositionState.CLOSED_LIQUIDATION)

        # Estresse conservador de funding (0.01%/8h e 0.03%/8h contra a posição)
        stress: dict[str, dict[str, Any]] = {}
        for rate, tag in ((0.0001, "001"), (0.0003, "003")):
            if r["side_mode"] in ("LONG", "SHORT"):
                signed = +rate if r["side_mode"] == "LONG" else -rate
                fe_st = _synthetic_8h_funding(
                    bars[0].timestamp_ms, bars[-1].close_timestamp_ms, signed
                )
                sim_st = engine_b.run(
                    bars, entry_signals=entries, exit_signals=exits, funding_events=fe_st
                )
                m_st = compute_performance_metrics(
                    sim_st,
                    timeframe=tf,
                    bars_count=len(bars),
                    side_filter=sf,
                    min_trades_threshold=settings.min_trades_calibration,
                )
                stress[tag] = {
                    "cost": round(-m_st.total_funding_pnl_usdt, 4),
                    "net_usdt": round(m_st.net_return_usdt, 4),
                    "net_pct": round(m_st.net_return_pct, 4),
                    "pf": round(m_st.profit_factor, 4) if m_st.profit_factor is not None else None,
                    "survives": m_st.net_return_usdt > 0.0
                    and (m_st.profit_factor is None or m_st.profit_factor > 1.0),
                }
            else:
                st = _adverse_funding_stress_on_positions(
                    sim=sim,
                    bars=bars,
                    adverse_rate_per_8h=rate,
                    initial_capital=prof_b.capital_usdt,
                )
                stress[tag] = {
                    "cost": round(st["adverse_funding_cost_usdt"], 4),
                    "net_usdt": round(st["stressed_net_return_usdt"], 4),
                    "net_pct": round(st["stressed_net_return_pct"], 4),
                    "pf": st["stressed_profit_factor"],
                    "survives": st["survives_positive_net"],
                }

        # Separação explícita LONG vs SHORT para candidatos bidirecionais
        if r["side_mode"] == "LONG_AND_SHORT":
            bd = compute_side_breakdown(
                sim,
                timeframe=tf,
                bars_count=len(bars),
                min_trades_threshold=settings.min_trades_calibration,
            )
            for scope_name, m_s in (
                ("COMBINED", bd.combined),
                ("LONG", bd.long_only),
                ("SHORT", bd.short_only),
            ):
                side_rows.append(
                    {
                        "candidate_id": e.candidate_id,
                        "profile_id": prof_b.id,
                        "scope": scope_name,
                        "trades_total": m_s.trades_total,
                        "net_return_usdt": round(m_s.net_return_usdt, 4),
                        "net_return_pct": round(m_s.net_return_pct, 4),
                        "profit_factor": (
                            round(m_s.profit_factor, 4) if m_s.profit_factor is not None else None
                        ),
                        "expectancy_r": round(m_s.expectancy_r, 4),
                        "win_rate_pct": round(m_s.win_rate_pct, 2),
                        "max_drawdown_pct": round(m_s.max_drawdown_pct, 4),
                        "insufficient_evidence": m_s.insufficient_evidence,
                    }
                )

        if m.trades_total == 0:
            verdict = "REJEITADO_SEM_TRADES_EXECUTAVEIS"
        elif liq > 0:
            verdict = "COM_LIQUIDACAO"
        elif m.insufficient_evidence:
            verdict = "EXECUTAVEL_EVIDENCIA_INSUFICIENTE"
        else:
            verdict = "EXECUTAVEL"

        phase_b.append(
            {
                "candidate_id": e.candidate_id,
                "phase_a_rank": e.rank,
                "phase_a_trades": e.trades_total,
                "phase_a_net_pct": round(e.net_return_pct, 2),
                "phase_a_pf": round(e.profit_factor, 4) if e.profit_factor is not None else None,
                "b_orders_total": len(sim.orders),
                "b_trades_total": m.trades_total,
                "b_net_return_usdt": round(m.net_return_usdt, 4),
                "b_net_return_pct": round(m.net_return_pct, 4),
                "b_gross_return_usdt": round(m.gross_return_usdt, 4),
                "b_fees_usdt": round(m.total_fees_usdt, 4),
                "b_slippage_usdt": round(m.total_slippage_spread_usdt, 4),
                "b_profit_factor": (
                    round(m.profit_factor, 4) if m.profit_factor is not None else None
                ),
                "b_expectancy_usdt": round(m.expectancy_usdt, 4),
                "b_expectancy_r": round(m.expectancy_r, 4),
                "b_win_rate_pct": round(m.win_rate_pct, 2),
                "b_max_drawdown_pct": round(m.max_drawdown_pct, 4),
                "b_insufficient_evidence": m.insufficient_evidence,
                "b_rejected_below_min_qty": rej.get("BELOW_MIN_QTY", 0),
                "b_rejected_below_min_notional": rej.get("BELOW_MIN_NOTIONAL", 0),
                "b_rejected_stop_beyond_liq": rej.get("STOP_BEYOND_LIQUIDATION", 0),
                "b_rejected_max_positions": rej.get("MAX_POSITIONS_REACHED", 0),
                "b_liquidation_events": liq,
                "stress_001_cost_usdt": stress["001"]["cost"],
                "stress_001_net_usdt": stress["001"]["net_usdt"],
                "stress_001_pf": stress["001"]["pf"],
                "stress_003_cost_usdt": stress["003"]["cost"],
                "stress_003_net_usdt": stress["003"]["net_usdt"],
                "stress_003_pf": stress["003"]["pf"],
                "survives_funding_stress": stress["001"]["survives"] and stress["003"]["survives"],
                "verdict": verdict,
            }
        )
    _write_csv(out / "phase_b_reference_baseline.csv", phase_b)
    _write_json(out / "phase_b_reference_baseline.json", phase_b)
    _write_csv(out / "phase_b_side_breakdown.csv", side_rows)

    manifest = {
        "git_commit_sha": resolve_git_commit_sha(),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "data_source": DATA_SOURCE,
        "window_utc": {"start": _iso(settings.start_ms), "end_exclusive": _iso(settings.end_ms)},
        "symbols": list(settings.symbols),
        "timeframes": list(settings.timeframes),
        "mtf_pairs": [list(p) for p in settings.mtf_pairs],
        "macro_regime_filter": f"4H_EMA{settings.macro_regime_ema_period}_CAUSAL",
        "min_trades_calibration": settings.min_trades_calibration,
        "archived_lote_1_not_recalibrated": list(ARCHIVED_LOTE_1_IDS),
        "new_2026_holdout_unlocked": False,
        "accounting_totals": dict(totals),
        "accounting_ok": totals["planned"]
        == totals["executed"] + totals["failed"] + totals["discarded"],
        "phase_a_candidates_executed": len(cand_inputs),
        "phase_a_eligible": len(eligible),
        "phase_a_insufficient_evidence": sum(1 for e in ranked if e.insufficient_evidence),
        "parameters_hash": compute_parameters_hash(
            {
                "start": settings.start_ms,
                "end": settings.end_ms,
                "timeframes": list(settings.timeframes),
                "macro_ema": settings.macro_regime_ema_period,
                "min_trades": settings.min_trades_calibration,
            }
        ),
    }
    _write_json(out / "manifest.json", manifest)
    return manifest
