"""Primeiro lote empírico: dados públicos reais Bitget, baseline sem filtros, Fases A e B.

Regras invioláveis:
- somente endpoints públicos de leitura (zero API keys); LIVE_TRADING_ENABLED permanece False;
- holdout final (20%) permanece selado: apenas ``calibration_bars`` (treino+validação) é usado;
  ``unlock_holdout_for_final_test`` NUNCA é chamado aqui.
"""

from __future__ import annotations

import csv
import hashlib
import json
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
    merge_mark_price_into_bars,
    timeframe_to_ms,
)
from bitget_lab.engine import FundingEvent, OHLCVBar, SimulatedExecutionEngine
from bitget_lab.engine.types import OrderState, PositionState, SimulationResult
from bitget_lab.metrics import (
    PerformanceMetrics,
    RankingCandidateInput,
    RankingCriteriaConfig,
    compute_parameters_hash,
    compute_performance_metrics,
    rank_candidates,
    resolve_git_commit_sha,
    split_dataset_chronologically,
)
from bitget_lab.risk import ContractSpec
from bitget_lab.strategies import BaselineBatchConfig, BaselineBatchRunner
from bitget_lab.strategies.signals import generate_strategy_signals

DATA_SOURCE = "bitget_public_v2_real"
SINGLE_TF_IDS: tuple[str, ...] = tuple(
    [f"S{i:02d}" for i in range(1, 67)] + [f"C{i:02d}" for i in range(1, 52)]
)
MTF_IDS: tuple[str, ...] = tuple(f"S{i}" for i in range(67, 72))
SIDE_MODES = ("LONG", "SHORT", "LONG_AND_SHORT")


@dataclass(frozen=True)
class FirstBatchSettings:
    """Parâmetros explícitos e reprodutíveis do lote."""

    start_ms: int
    end_ms: int
    symbols: tuple[str, ...] = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
    timeframes: tuple[str, ...] = ("15m", "1H", "4H")
    # (LTF, HTF): 1H/15m => LTF 15m + HTF 1H ; 4H/1H => LTF 1H + HTF 4H
    mtf_pairs: tuple[tuple[str, str], ...] = (("15m", "1H"), ("1H", "4H"))
    min_trades: int = 30
    top_n: int = 10
    max_workers: int = 2
    output_dir: str = "reports/first_empirical_batch"
    cache_dir: str = "data_cache"


def _iso(ms: int | None) -> str | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_csv(path: Path, rows: Sequence[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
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


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True, default=str), encoding="utf-8")


def quality_to_dict(report: Any, *, kind: str) -> dict[str, Any]:
    """Converte DataQualityReport em dicionário auditável (UTC)."""
    return {
        "symbol": report.symbol,
        "timeframe": report.timeframe,
        "kind": kind,
        "first_bar_utc": _iso(report.first_timestamp_ms),
        "last_bar_open_utc": _iso(report.last_timestamp_ms),
        "raw_count": report.raw_count,
        "valid_count": report.valid_count,
        "invalid_ohlc_count": report.invalid_ohlc_count,
        "duplicate_count": report.duplicate_count,
        "zero_volume_count": report.zero_volume_count,
        "missing_bars_total": report.missing_bars_total,
        "gaps_count": len(report.gaps),
        "gaps": [
            {
                "expected_start_utc": _iso(g.expected_start_ms),
                "next_bar_utc": _iso(g.actual_next_ms),
                "missing_bars": g.missing_bars,
            }
            for g in report.gaps[:50]
        ],
        "is_clean": report.is_clean,
    }


def simulate_candidate(
    *,
    strategy_id: str,
    side_mode: str,
    timeframe: str,
    contract: ContractSpec,
    profile: AccountProfile,
    bars: Sequence[OHLCVBar],
    htf_bars: Sequence[OHLCVBar] | None,
    funding_events: Sequence[FundingEvent],
    min_trades: int = 30,
) -> tuple[SimulationResult, PerformanceMetrics]:
    """Reproduz exatamente a simulação do BaselineBatchRunner, mantendo o SimulationResult."""
    cfg = BaselineBatchConfig(strategy_ids=(strategy_id,), timeframe=timeframe)
    entry_sigs, exit_sigs = generate_strategy_signals(
        strategy_id=strategy_id,
        bars=bars,
        side_mode=side_mode,  # type: ignore[arg-type]
        htf_bars=htf_bars,
        stop_config=cfg.stop_config,
        exit_config=cfg.exit_config,
    )
    engine = SimulatedExecutionEngine(
        contract=contract, profile=profile, config=cfg.execution_config
    )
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
        min_trades_threshold=min_trades,
    )
    return sim, metrics


def _phase_a_task(args: dict[str, Any]) -> dict[str, Any]:
    """Executa um lote baseline (um símbolo × timeframe [× HTF]) na Fase A."""
    cfg = BaselineBatchConfig(
        strategy_ids=args["ids"],
        side_modes=SIDE_MODES,
        timeframe=args["timeframe"],
        htf_timeframe=args["htf_timeframe"],
        data_source=DATA_SOURCE,
        min_trades_threshold=args["min_trades"],
        run_id=args["run_id"],
    )
    report, exported = BaselineBatchRunner().run_batch(
        config=cfg,
        contract=args["contract"],
        profile=args["profile"],
        bars=args["bars"],
        htf_bars=args["htf_bars"],
        funding_events=args["funding"],
        output_dir=args["out_dir"],
    )
    c = report.counts
    assert c.planned == c.executed + c.failed + c.discarded, "accounting mismatch"
    rows = [r.model_dump(mode="json") for r in report.rows]
    return {
        "run_id": args["run_id"],
        "counts": c.model_dump(),
        "parameters_hash": report.metadata.parameters_hash,
        "exported": [str(p) for p in exported] if exported else [],
        "rows": rows,
    }


def _flat_row(row: dict[str, Any]) -> dict[str, Any]:
    m = row.get("metrics") or {}
    return {
        "symbol": row["symbol"],
        "timeframe": row["timeframe"],
        "htf_timeframe": row.get("htf_timeframe") or "",
        "strategy_id": row["strategy_id"],
        "side_mode": row["side_mode"],
        "status": row["status"],
        "status_reason": row["status_reason"],
        "trades_total": m.get("trades_total"),
        "net_return_usdt": m.get("net_return_usdt"),
        "net_return_pct": m.get("net_return_pct"),
        "gross_return_usdt": m.get("gross_return_usdt"),
        "total_fees_usdt": m.get("total_fees_usdt"),
        "total_slippage_spread_usdt": m.get("total_slippage_spread_usdt"),
        "total_funding_pnl_usdt": m.get("total_funding_pnl_usdt"),
        "profit_factor": m.get("profit_factor"),
        "expectancy_usdt": m.get("expectancy_usdt"),
        "expectancy_r": m.get("expectancy_r"),
        "win_rate_pct": m.get("win_rate_pct"),
        "max_drawdown_pct": m.get("max_drawdown_pct"),
        "sharpe_ratio": m.get("sharpe_ratio"),
        "insufficient_evidence": m.get("insufficient_evidence"),
    }


def run_first_empirical_batch(
    settings: FirstBatchSettings,
    *,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Executa coleta, qualidade, split 60/20/20 (holdout selado), Fase A e Fase B."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("Live trading is permanently disabled.")
    out = Path(settings.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    cache = MarketDataCache(settings.cache_dir)
    client = client or BitgetPublicClient(cache=cache)
    registry = StrategyRegistry.from_json_file()
    for sid in (*SINGLE_TF_IDS, *MTF_IDS):
        if sid not in registry:
            raise RuntimeError(f"Strategy {sid} missing from registry.")
    lab = load_lab_config()
    prof_a = lab.get_profile("research_unconstrained")
    prof_b = lab.get_profile("reference_baseline")
    commit_sha = resolve_git_commit_sha()

    # ---- 1. coleta + qualidade ------------------------------------------------------------
    contracts = {c.symbol: c for c in client.fetch_contracts()}
    quality: list[dict[str, Any]] = []
    series: dict[tuple[str, str], tuple[OHLCVBar, ...]] = {}
    funding: dict[str, tuple[FundingEvent, ...]] = {}
    contract_rows: list[dict[str, Any]] = []
    for sym in settings.symbols:
        if sym not in contracts:
            raise RuntimeError(f"ContractSpec for {sym} not returned by Bitget public API.")
        contract_rows.append(contracts[sym].model_dump(mode="json"))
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
    _write_json(out / "data_quality_report.json", quality)
    _write_csv(
        out / "data_quality_report.csv",
        [{k: v for k, v in q.items() if k != "gaps"} for q in quality],
    )
    _write_json(out / "contract_specs.json", contract_rows)
    funding_summary = [
        {
            "symbol": s,
            "events": len(ev),
            "first_utc": _iso(ev[0].timestamp_ms) if ev else None,
            "last_utc": _iso(ev[-1].timestamp_ms) if ev else None,
        }
        for s, ev in funding.items()
    ]
    _write_json(out / "funding_summary.json", funding_summary)

    # ---- 2. split cronológico 60/20/20 (apenas calibração) --------------------------------
    calib: dict[tuple[str, str], tuple[OHLCVBar, ...]] = {}
    split_rows: list[dict[str, Any]] = []
    for (sym, tf), bars in series.items():
        split = split_dataset_chronologically(bars)
        cb = split.calibration_bars
        calib[(sym, tf)] = cb
        split_rows.append(
            {
                "symbol": sym,
                "timeframe": tf,
                "total_bars": len(bars),
                "calibration_bars": len(cb),
                "calibration_start_utc": _iso(cb[0].timestamp_ms),
                "calibration_end_utc": _iso(cb[-1].close_timestamp_ms),
                "holdout_bars": split.holdout_bars_count,
                "holdout_start_utc": _iso(split.holdout_start_timestamp_ms),
                "holdout_is_untouched": split.holdout_is_untouched,
                "holdout_unlock_count": split.holdout_unlock_count,
            }
        )
        if not split.holdout_is_untouched:
            raise RuntimeError("Holdout must remain untouched.")
    _write_csv(out / "chronological_split.csv", split_rows)

    # ---- 3. Fase A --------------------------------------------------------------------------
    tasks: list[dict[str, Any]] = []
    for sym in settings.symbols:
        for tf in settings.timeframes:
            bars = calib[(sym, tf)]
            fe = tuple(
                e
                for e in funding[sym]
                if bars[0].timestamp_ms <= e.timestamp_ms <= bars[-1].close_timestamp_ms
            )
            base = {
                "contract": contracts[sym],
                "profile": prof_a,
                "funding": fe,
                "min_trades": settings.min_trades,
                "out_dir": str(out / "phase_a"),
            }
            tasks.append(
                {
                    **base,
                    "ids": SINGLE_TF_IDS,
                    "timeframe": tf,
                    "htf_timeframe": None,
                    "bars": bars,
                    "htf_bars": None,
                    "run_id": f"A_{sym}_{tf}_single",
                }
            )
            for ltf, htf in settings.mtf_pairs:
                if ltf != tf:
                    continue
                cut = bars[-1].close_timestamp_ms
                htf_bars = tuple(
                    b for b in calib_or_series(series, sym, htf) if b.close_timestamp_ms <= cut
                )
                tasks.append(
                    {
                        **base,
                        "ids": MTF_IDS,
                        "timeframe": tf,
                        "htf_timeframe": htf,
                        "bars": bars,
                        "htf_bars": htf_bars,
                        "run_id": f"A_{sym}_{tf}_mtf_{htf}",
                    }
                )

    if settings.max_workers > 1:
        with ProcessPoolExecutor(max_workers=settings.max_workers) as pool:
            results = list(pool.map(_phase_a_task, tasks))
    else:
        results = [_phase_a_task(t) for t in tasks]

    totals = Counter()
    batch_counts: list[dict[str, Any]] = []
    flat: list[dict[str, Any]] = []
    for res in results:
        batch_counts.append(
            {"run_id": res["run_id"], **res["counts"], "parameters_hash": res["parameters_hash"]}
        )
        totals.update(res["counts"])
        flat.extend(_flat_row(r) for r in res["rows"])
    accounting_ok = totals["planned"] == totals["executed"] + totals["failed"] + totals["discarded"]
    _write_csv(out / "phase_a_accounting.csv", batch_counts)
    _write_csv(out / "phase_a_all_rows.csv", flat)

    # ---- 4. ranking preliminar multi-critério -----------------------------------------------
    cand_inputs: list[RankingCandidateInput] = []
    cand_meta: dict[str, dict[str, Any]] = {}
    for res in results:
        for r in res["rows"]:
            if r["status"] != "executed":
                continue
            cid = (
                f"{r['symbol']}|{r['timeframe']}|{r['htf_timeframe'] or '-'}|"
                f"{r['strategy_id']}|{r['side_mode']}"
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
    criteria = RankingCriteriaConfig(min_trades=settings.min_trades)
    ranked = rank_candidates(cand_inputs, criteria)
    _write_csv(out / "phase_a_ranking.csv", [e.model_dump(mode="json") for e in ranked])
    eligible = [e for e in ranked if e.eligible]
    top = eligible[: settings.top_n]

    # ---- 5. Fase B (reference_baseline) -----------------------------------------------------
    phase_b: list[dict[str, Any]] = []
    for e in top:
        r = cand_meta[e.candidate_id]
        sym, tf = r["symbol"], r["timeframe"]
        htf = r["htf_timeframe"]
        bars = calib[(sym, tf)]
        htf_bars = None
        if htf:
            cut = bars[-1].close_timestamp_ms
            htf_bars = tuple(
                b for b in calib_or_series(series, sym, htf) if b.close_timestamp_ms <= cut
            )
        fe = tuple(
            x
            for x in funding[sym]
            if bars[0].timestamp_ms <= x.timestamp_ms <= bars[-1].close_timestamp_ms
        )
        sim, m = simulate_candidate(
            strategy_id=r["strategy_id"],
            side_mode=r["side_mode"],
            timeframe=tf,
            contract=contracts[sym],
            profile=prof_b,
            bars=bars,
            htf_bars=htf_bars,
            funding_events=fe,
            min_trades=settings.min_trades,
        )
        risk_rej = Counter(
            (o.rejection_reason or "UNKNOWN")
            for o in sim.orders
            if o.state == OrderState.CANCELLED_RISK
        )
        liq = sum(1 for p in sim.positions if p.state == PositionState.CLOSED_LIQUIDATION)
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
                "phase_a_net_return_usdt": e.net_return_usdt,
                "phase_a_profit_factor": e.profit_factor,
                "phase_a_expectancy_r": e.expectancy_r,
                "b_orders_total": len(sim.orders),
                "b_trades_total": m.trades_total,
                "b_net_return_usdt": m.net_return_usdt,
                "b_net_return_pct": m.net_return_pct,
                "b_gross_return_usdt": m.gross_return_usdt,
                "b_fees_usdt": m.total_fees_usdt,
                "b_slippage_spread_usdt": m.total_slippage_spread_usdt,
                "b_funding_pnl_usdt": m.total_funding_pnl_usdt,
                "b_profit_factor": m.profit_factor,
                "b_expectancy_usdt": m.expectancy_usdt,
                "b_expectancy_r": m.expectancy_r,
                "b_win_rate_pct": m.win_rate_pct,
                "b_max_drawdown_pct": m.max_drawdown_pct,
                "b_insufficient_evidence": m.insufficient_evidence,
                "b_rejections_by_reason": json.dumps(dict(risk_rej), sort_keys=True),
                "b_rejected_below_min_qty": risk_rej.get("BELOW_MIN_QTY", 0),
                "b_rejected_below_min_notional": risk_rej.get("BELOW_MIN_NOTIONAL", 0),
                "b_rejected_liquidation_risk": risk_rej.get("STOP_BEYOND_LIQUIDATION", 0),
                "b_liquidation_events": liq,
                "verdict": verdict,
            }
        )
    _write_csv(out / "phase_b_reference_baseline.csv", phase_b)
    _write_json(out / "phase_b_reference_baseline.json", phase_b)

    # ---- 6. manifesto de proveniência -------------------------------------------------------
    cache_hashes = {
        str(p.relative_to(settings.cache_dir)): _sha256_file(p)
        for p in sorted(Path(settings.cache_dir).rglob("*.json"))
    }
    manifest = {
        "git_commit_sha": commit_sha,
        "data_source": DATA_SOURCE,
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "window_utc": {"start": _iso(settings.start_ms), "end_exclusive": _iso(settings.end_ms)},
        "symbols": list(settings.symbols),
        "timeframes": list(settings.timeframes),
        "mtf_pairs_ltf_htf": [list(p) for p in settings.mtf_pairs],
        "split": "60/20/20 cronológico; apenas treino+validação usados; holdout selado",
        "holdout_unlocked": False,
        "phase_a_profile": prof_a.id,
        "phase_b_profile": prof_b.id,
        "min_trades": settings.min_trades,
        "accounting_totals": dict(totals),
        "accounting_ok_planned_eq_exec_fail_disc": accounting_ok,
        "phase_a_candidates_executed": len(cand_inputs),
        "phase_a_eligible": len(eligible),
        "phase_a_insufficient_evidence": sum(1 for e in ranked if e.insufficient_evidence),
        "parameters_hash_all_batches": compute_parameters_hash(
            {c["run_id"]: c["parameters_hash"] for c in batch_counts}
        ),
        "cache_file_sha256": cache_hashes,
        "timeframe_ms": {tf: timeframe_to_ms(tf) for tf in settings.timeframes},
    }
    _write_json(out / "manifest.json", manifest)
    return manifest


def calib_or_series(
    series: dict[tuple[str, str], tuple[OHLCVBar, ...]], sym: str, tf: str
) -> tuple[OHLCVBar, ...]:
    """Série HTF completa (somente barras fechadas até o fim da calibração LTF são usadas)."""
    return series[(sym, tf)]
