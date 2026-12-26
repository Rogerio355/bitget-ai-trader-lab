"""Lote Empírico 3: 10 altcoins voláteis × 15m/30m/1H/2H (matriz paralela) + comparativo de stops.

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; somente endpoints públicos read-only (zero API keys).
- 2H é agregado exclusivamente a partir de candles 1H fechados e alinhados ao UTC.
- Novo split cronológico 60/20/20: holdout final de 20% (~2026-08-02 a 2026-12-25) 100% SELADO
  (`holdout_is_untouched == True`, `holdout_unlock_count == 0`).
- Comparativo controlado de 7 combinações stop/alvo mantendo dimensionamento pela distância do stop
  em US$ 20 (5x) e US$ 50 (5x).
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import AccountProfile, StrategyRegistry, load_lab_config
from bitget_lab.data import (
    BitgetPublicClient,
    MarketDataCache,
    aggregate_1h_to_2h,
    merge_mark_price_into_bars,
    normalize_and_validate_candles,
)
from bitget_lab.engine import (
    EntrySignal,
    ExecutionConfig,
    OHLCVBar,
    SimulatedExecutionEngine,
)
from bitget_lab.engine.types import OrderState, PositionState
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
from bitget_lab.research.batch2_multiregime import apply_macro_regime_filter
from bitget_lab.research.first_batch import MTF_IDS, SIDE_MODES, SINGLE_TF_IDS, quality_to_dict
from bitget_lab.research.robustness_batch1 import (
    _adverse_funding_stress_on_positions,
    _synthetic_8h_funding,
)
from bitget_lab.risk import ContractSpec, ExitManagementConfig, StopModelConfig
from bitget_lab.strategies import generate_strategy_signals

DATA_SOURCE = "bitget_public_v2_real_altcoins_batch3"

BATCH3_SYMBOLS: tuple[str, ...] = (
    "STRKUSDT",
    "ONDOUSDT",
    "NEARUSDT",
    "ENAUSDT",
    "WLDUSDT",
    "CATIUSDT",
    "SUPERUSDT",
    "TAOUSDT",
    "PEPEUSDT",
    "SUIUSDT",
)

BATCH3_TIMEFRAMES: tuple[str, ...] = ("15m", "30m", "1H", "2H")
BATCH3_MTF_PAIRS: tuple[tuple[str, str], ...] = (("15m", "1H"), ("1H", "4H"))

# Comparativo controlado de 7 modelos de stop/alvo (sem explosão cartesiana)
STOP_MODEL_ARMS: tuple[tuple[str, StopModelConfig, ExitManagementConfig], ...] = (
    (
        "ATR_1.5x_TP_1.5R",
        StopModelConfig(mode="atr", atr_multiplier=1.5),
        ExitManagementConfig(target_r_multiple=1.5),
    ),
    (
        "ATR_1.5x_TP_2.0R",
        StopModelConfig(mode="atr", atr_multiplier=1.5),
        ExitManagementConfig(target_r_multiple=2.0),
    ),
    (
        "ATR_2.0x_TP_1.5R",
        StopModelConfig(mode="atr", atr_multiplier=2.0),
        ExitManagementConfig(target_r_multiple=1.5),
    ),
    (
        "ATR_2.0x_TP_2.0R",
        StopModelConfig(mode="atr", atr_multiplier=2.0),
        ExitManagementConfig(target_r_multiple=2.0),
    ),
    (
        "ATR_2.5x_TP_2.0R",
        StopModelConfig(mode="atr", atr_multiplier=2.5),
        ExitManagementConfig(target_r_multiple=2.0),
    ),
    (
        "STRUCTURAL_TP_1.5R",
        StopModelConfig(mode="structural", structural_buffer_atr=0.10),
        ExitManagementConfig(target_r_multiple=1.5),
    ),
    (
        "STRUCTURAL_TP_2.0R",
        StopModelConfig(mode="structural", structural_buffer_atr=0.10),
        ExitManagementConfig(target_r_multiple=2.0),
    ),
)


@dataclass(frozen=True)
class Batch3Settings:
    """Parâmetros reprodutíveis do Lote Empírico 3."""

    start_ms: int
    end_ms: int
    symbols: tuple[str, ...] = BATCH3_SYMBOLS
    timeframes: tuple[str, ...] = BATCH3_TIMEFRAMES
    mtf_pairs: tuple[tuple[str, str], ...] = BATCH3_MTF_PAIRS
    macro_ema_period: int = 200
    min_trades_calibration: int = 50
    top_n_phase_b: int = 15
    max_workers: int = 4
    output_dir: str = "reports/lote_empirico_3"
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


def _derive_batch3_profiles(prof_ref: AccountProfile) -> tuple[AccountProfile, AccountProfile]:
    """Cria perfis US$ 20 (5x) e US$ 50 (5x) em memória sem alterar reference_baseline.json."""
    p20 = prof_ref.model_copy(
        update={
            "id": "reference_20_5x",
            "label": "Reference 20 USDT 5x",
            "capital_usdt": 20.0,
            "initial_leverage": 5.0,
            "reference_margin_per_position_usdt": 2.0,
            "indicative_notional_per_position_usdt": 10.0,
        }
    )
    p50 = prof_ref.model_copy(
        update={
            "id": "reference_50_5x",
            "label": "Reference 50 USDT 5x",
            "capital_usdt": 50.0,
            "initial_leverage": 5.0,
            "reference_margin_per_position_usdt": 5.0,
            "indicative_notional_per_position_usdt": 25.0,
        }
    )
    return p20, p50


def ensure_causal_structural_stop_levels(
    entries: Sequence[EntrySignal],
    bars: Sequence[OHLCVBar],
    *,
    swing_lookback: int = 5,
) -> list[EntrySignal]:
    """Garante nível estrutural estritamente causal (barras fechadas <= i) quando ausente."""
    out: list[EntrySignal] = []
    for sig in entries:
        if sig.structural_stop_level is not None:
            out.append(sig)
            continue
        i = sig.signal_bar_index
        if i < 0 or i >= len(bars):
            continue
        lo_idx = max(0, i - swing_lookback + 1)
        window = bars[lo_idx : i + 1]
        lvl = min(b.low for b in window) if sig.side == "LONG" else max(b.high for b in window)
        out.append(replace(sig, structural_stop_level=lvl))
    return out


def _collect_symbol_series(
    *,
    client: BitgetPublicClient,
    symbol: str,
    start_ms: int,
    end_ms: int,
    timeframes: Sequence[str],
) -> tuple[dict[str, tuple[OHLCVBar, ...]], list[dict[str, Any]]]:
    """Coleta 15m/30m/1H/4H e agrega 2H exclusivamente de 1H fechado em UTC."""
    native_needed = sorted(set(tf for tf in timeframes if tf != "2H") | {"1H", "4H"})
    mkt_by_tf: dict[str, tuple[OHLCVBar, ...]] = {}
    mark_by_tf: dict[str, tuple[OHLCVBar, ...]] = {}
    quality_rows: list[dict[str, Any]] = []

    for tf in native_needed:
        mkt, q_mkt = client.fetch_candles(
            symbol=symbol, timeframe=tf, start_ms=start_ms, end_ms=end_ms
        )
        mark, q_mark = client.fetch_candles(
            symbol=symbol, timeframe=tf, start_ms=start_ms, end_ms=end_ms, is_mark_price=True
        )
        mkt_by_tf[tf] = mkt
        mark_by_tf[tf] = mark
        quality_rows.append(quality_to_dict(q_mkt, kind="market"))
        quality_rows.append(quality_to_dict(q_mark, kind="mark"))

    if "2H" in timeframes:
        mkt_2h, _ = aggregate_1h_to_2h(mkt_by_tf["1H"])
        mark_2h, _ = aggregate_1h_to_2h(mark_by_tf["1H"])
        raw_mkt_2h = [
            {
                "timestamp_ms": b.timestamp_ms,
                "open": b.open,
                "high": b.high,
                "low": b.low,
                "close": b.close,
                "volume": b.volume,
            }
            for b in mkt_2h
        ]
        raw_mark_2h = [
            {
                "timestamp_ms": b.timestamp_ms,
                "open": b.open,
                "high": b.high,
                "low": b.low,
                "close": b.close,
                "volume": b.volume,
            }
            for b in mark_2h
        ]
        norm_mkt_2h, q_mkt_2h = normalize_and_validate_candles(
            raw_mkt_2h, symbol=symbol, timeframe="2H"
        )
        norm_mark_2h, q_mark_2h = normalize_and_validate_candles(
            raw_mark_2h, symbol=symbol, timeframe="2H"
        )
        mkt_by_tf["2H"] = norm_mkt_2h
        mark_by_tf["2H"] = norm_mark_2h
        quality_rows.append(quality_to_dict(q_mkt_2h, kind="market_2h_from_1h"))
        quality_rows.append(quality_to_dict(q_mark_2h, kind="mark_2h_from_1h"))

    merged = {tf: merge_mark_price_into_bars(mkt_by_tf[tf], mark_by_tf[tf]) for tf in mkt_by_tf}
    return merged, quality_rows


def _phase_a_worker(args: dict[str, Any]) -> dict[str, Any]:
    """Worker da Fase A (research_unconstrained, ATR 2.0x / TP 2.0R, 4H_EMA200_CAUSAL)."""
    registry = StrategyRegistry.from_json_file()
    contract: ContractSpec = args["contract"]
    profile: AccountProfile = args["profile"]
    bars: tuple[OHLCVBar, ...] = args["bars"]
    htf_bars: tuple[OHLCVBar, ...] | None = args["htf_bars"]
    macro_4h: tuple[OHLCVBar, ...] = args["macro_4h_bars"]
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
                entries = apply_macro_regime_filter(entries, bars, macro_4h, ema_period=ema_period)
                sim = engine.run(bars, entry_signals=entries, exit_signals=exits)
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


def run_batch3_symbol_phase_a(
    *,
    symbol: str,
    settings: Batch3Settings,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Coleta + qualidade + split (holdout selado) + Fase A para 1 altcoin."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("Live trading is permanently disabled.")

    sym_out = Path(settings.output_dir) / "per_symbol" / symbol
    sym_out.mkdir(parents=True, exist_ok=True)
    cache = MarketDataCache(settings.cache_dir)
    client = client or BitgetPublicClient(cache=cache)
    prof_a = load_lab_config().get_profile("research_unconstrained")

    contracts = {c.symbol: c for c in client.fetch_contracts()}
    if symbol not in contracts:
        raise RuntimeError(f"ContractSpec for {symbol} not found.")
    contract = contracts[symbol]

    series, quality_rows = _collect_symbol_series(
        client=client,
        symbol=symbol,
        start_ms=settings.start_ms,
        end_ms=settings.end_ms,
        timeframes=settings.timeframes,
    )

    # Split 60/20/20 estrito — NOVO holdout de 20% 100% SELADO
    calib: dict[str, tuple[OHLCVBar, ...]] = {}
    split_rows: list[dict[str, Any]] = []
    for tf in settings.timeframes:
        bars = series[tf]
        sp = split_dataset_chronologically(bars)
        if not sp.holdout_is_untouched or sp.holdout_unlock_count != 0:
            raise RuntimeError(f"Holdout touched for {symbol} {tf}!")
        cb = sp.calibration_bars
        calib[tf] = cb
        split_rows.append(
            {
                "symbol": symbol,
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

    tasks: list[dict[str, Any]] = []
    for tf in settings.timeframes:
        bars = calib[tf]
        cut = bars[-1].close_timestamp_ms
        macro_4h = tuple(b for b in series["4H"] if b.close_timestamp_ms <= cut)
        base = {
            "contract": contract,
            "profile": prof_a,
            "macro_4h_bars": macro_4h,
            "ema_period": settings.macro_ema_period,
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
                "run_id": f"B3_{symbol}_{tf}_single",
            }
        )
        for ltf, htf in settings.mtf_pairs:
            if ltf != tf:
                continue
            htf_bars = tuple(b for b in series[htf] if b.close_timestamp_ms <= cut)
            tasks.append(
                {
                    **base,
                    "ids": MTF_IDS,
                    "timeframe": tf,
                    "htf_timeframe": htf,
                    "bars": bars,
                    "htf_bars": htf_bars,
                    "run_id": f"B3_{symbol}_{tf}_mtf_{htf}",
                }
            )

    if settings.max_workers > 1:
        with ProcessPoolExecutor(max_workers=settings.max_workers) as pool:
            results = list(pool.map(_phase_a_worker, tasks))
    else:
        results = [_phase_a_worker(t) for t in tasks]

    accounting_rows = [{"run_id": r["run_id"], **r["counts"]} for r in results]
    all_rows = [row for r in results for row in r["rows"]]

    payload = {
        "symbol": symbol,
        "contract": contract.model_dump(mode="json"),
        "quality_rows": quality_rows,
        "split_rows": split_rows,
        "accounting_rows": accounting_rows,
        "phase_a_rows": all_rows,
    }
    _write_json(sym_out / "phase_a_symbol_result.json", payload)
    return payload


def run_batch3_aggregate_phase_b(
    *,
    settings: Batch3Settings,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Consolida Fase A dos 10 ativos, seleciona Top 15 e roda comparativo controlado de stops."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("Live trading is permanently disabled.")

    out = Path(settings.output_dir)
    per_sym_dir = out / "per_symbol"
    cache = MarketDataCache(settings.cache_dir)
    client = client or BitgetPublicClient(cache=cache)
    prof_ref = load_lab_config().get_profile("reference_baseline")
    p20, p50 = _derive_batch3_profiles(prof_ref)

    all_quality: list[dict[str, Any]] = []
    all_splits: list[dict[str, Any]] = []
    all_accounting: list[dict[str, Any]] = []
    contracts_map: dict[str, ContractSpec] = {}
    cand_inputs: list[RankingCandidateInput] = []
    cand_meta: dict[str, dict[str, Any]] = {}
    totals = Counter()

    for sym in settings.symbols:
        p = per_sym_dir / sym / "phase_a_symbol_result.json"
        if not p.exists():
            raise FileNotFoundError(f"Missing Phase A artifact for {sym}: {p}")
        data = json.loads(p.read_text(encoding="utf-8"))
        contracts_map[sym] = ContractSpec.model_validate(data["contract"])
        all_quality.extend(data["quality_rows"])
        all_splits.extend(data["split_rows"])
        for acc in data["accounting_rows"]:
            all_accounting.append(acc)
            totals.update(
                {
                    "planned": acc["planned"],
                    "executed": acc["executed"],
                    "failed": acc["failed"],
                    "discarded": acc["discarded"],
                }
            )
        for r in data["phase_a_rows"]:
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

    _write_csv(
        out / "data_quality_report.csv",
        [{k: v for k, v in q.items() if k != "gaps"} for q in all_quality],
    )
    _write_json(out / "data_quality_report.json", all_quality)
    _write_csv(out / "chronological_split.csv", all_splits)
    _write_csv(out / "phase_a_accounting.csv", all_accounting)

    criteria = RankingCriteriaConfig(min_trades=settings.min_trades_calibration)
    ranked = rank_candidates(cand_inputs, criteria)
    _write_csv(out / "phase_a_ranking.csv", [e.model_dump(mode="json") for e in ranked])

    eligible = [e for e in ranked if e.eligible]
    top15 = eligible[: settings.top_n_phase_b]

    # Carrega séries cacheadas apenas para os símbolos presentes no Top 15
    needed_syms = sorted({cand_meta[e.candidate_id]["symbol"] for e in top15})
    series_cache: dict[str, dict[str, tuple[OHLCVBar, ...]]] = {}
    calib_cache: dict[tuple[str, str], tuple[OHLCVBar, ...]] = {}
    for sym in needed_syms:
        s_map, _ = _collect_symbol_series(
            client=client,
            symbol=sym,
            start_ms=settings.start_ms,
            end_ms=settings.end_ms,
            timeframes=settings.timeframes,
        )
        series_cache[sym] = s_map
        for tf in settings.timeframes:
            sp = split_dataset_chronologically(s_map[tf])
            if not sp.holdout_is_untouched or sp.holdout_unlock_count != 0:
                raise RuntimeError("Holdout must remain sealed during Batch 3 Phase B!")
            calib_cache[(sym, tf)] = sp.calibration_bars

    # Fase B: comparativo controlado dos 7 modelos de stop/alvo em US$ 20 (5x) e US$ 50 (5x)
    phase_b_rows: list[dict[str, Any]] = []
    side_rows: list[dict[str, Any]] = []

    for e in top15:
        r = cand_meta[e.candidate_id]
        sym, tf = r["symbol"], r["timeframe"]
        htf = r["htf_timeframe"] or None
        bars = calib_cache[(sym, tf)]
        cut = bars[-1].close_timestamp_ms
        macro_4h = tuple(b for b in series_cache[sym]["4H"] if b.close_timestamp_ms <= cut)
        htf_bars = (
            tuple(b for b in series_cache[sym][htf] if b.close_timestamp_ms <= cut) if htf else None
        )
        contract = contracts_map[sym]
        sf = None if r["side_mode"] == "LONG_AND_SHORT" else r["side_mode"]

        for arm_name, stop_cfg, exit_cfg in STOP_MODEL_ARMS:
            entries, exits = generate_strategy_signals(
                strategy_id=r["strategy_id"],
                bars=bars,
                side_mode=r["side_mode"],
                htf_bars=htf_bars,
                stop_config=stop_cfg,
                exit_config=exit_cfg,
            )
            entries = apply_macro_regime_filter(
                entries, bars, macro_4h, ema_period=settings.macro_ema_period
            )
            if stop_cfg.mode == "structural":
                entries = ensure_causal_structural_stop_levels(entries, bars)

            for prof in (p20, p50):
                engine = SimulatedExecutionEngine(
                    contract=contract, profile=prof, config=ExecutionConfig()
                )
                sim = engine.run(bars, entry_signals=entries, exit_signals=exits)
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
                        sim_st = engine.run(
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
                            "net_usdt": round(m_st.net_return_usdt, 4),
                            "pf": (
                                round(m_st.profit_factor, 4)
                                if m_st.profit_factor is not None
                                else None
                            ),
                            "survives": m_st.net_return_usdt > 0.0
                            and (m_st.profit_factor is None or m_st.profit_factor > 1.0),
                        }
                    else:
                        st = _adverse_funding_stress_on_positions(
                            sim=sim,
                            bars=bars,
                            adverse_rate_per_8h=rate,
                            initial_capital=prof.capital_usdt,
                        )
                        stress[tag] = {
                            "net_usdt": round(st["stressed_net_return_usdt"], 4),
                            "pf": st["stressed_profit_factor"],
                            "survives": st["survives_positive_net"],
                        }

                phase_b_rows.append(
                    {
                        "candidate_id": e.candidate_id,
                        "phase_a_rank": e.rank,
                        "stop_model": arm_name,
                        "profile_id": prof.id,
                        "capital_usdt": prof.capital_usdt,
                        "orders_total": len(sim.orders),
                        "trades_total": m.trades_total,
                        "rejected_below_min_qty": rej.get("BELOW_MIN_QTY", 0),
                        "rejected_below_min_notional": rej.get("BELOW_MIN_NOTIONAL", 0),
                        "rejected_stop_beyond_liq": rej.get("STOP_BEYOND_LIQUIDATION", 0),
                        "rejected_max_positions": rej.get("MAX_POSITIONS_REACHED", 0),
                        "net_return_usdt": round(m.net_return_usdt, 4),
                        "net_return_pct": round(m.net_return_pct, 4),
                        "fees_usdt": round(m.total_fees_usdt, 4),
                        "slippage_usdt": round(m.total_slippage_spread_usdt, 4),
                        "profit_factor": (
                            round(m.profit_factor, 4) if m.profit_factor is not None else None
                        ),
                        "expectancy_r": round(m.expectancy_r, 4),
                        "win_rate_pct": round(m.win_rate_pct, 2),
                        "max_drawdown_pct": round(m.max_drawdown_pct, 4),
                        "liquidations": liq,
                        "insufficient_evidence": m.insufficient_evidence,
                        "stress_001_net_usdt": stress["001"]["net_usdt"],
                        "stress_001_pf": stress["001"]["pf"],
                        "stress_003_net_usdt": stress["003"]["net_usdt"],
                        "stress_003_pf": stress["003"]["pf"],
                        "survives_funding_stress": stress["001"]["survives"]
                        and stress["003"]["survives"],
                    }
                )

                # Breakdown LONG/SHORT no baseline ATR 2.0x / 2.0R e no stop estrutural 2.0R
                if r["side_mode"] == "LONG_AND_SHORT" and arm_name in (
                    "ATR_2.0x_TP_2.0R",
                    "STRUCTURAL_TP_2.0R",
                ):
                    bd = compute_side_breakdown(
                        sim,
                        timeframe=tf,
                        bars_count=len(bars),
                        min_trades_threshold=settings.min_trades_calibration,
                    )
                    for sc, ms in (
                        ("COMBINED", bd.combined),
                        ("LONG", bd.long_only),
                        ("SHORT", bd.short_only),
                    ):
                        side_rows.append(
                            {
                                "candidate_id": e.candidate_id,
                                "stop_model": arm_name,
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
                            }
                        )

    # Resumo consolidado comparando os 7 modelos de stop em US$ 20 (5x) e US$ 50 (5x)
    stop_summary: list[dict[str, Any]] = []
    for arm_name, _, _ in STOP_MODEL_ARMS:
        for pid in ("reference_20_5x", "reference_50_5x"):
            sub = [
                x for x in phase_b_rows if x["stop_model"] == arm_name and x["profile_id"] == pid
            ]
            if not sub:
                continue
            stop_summary.append(
                {
                    "stop_model": arm_name,
                    "profile_id": pid,
                    "candidates_count": len(sub),
                    "candidates_with_ge_50_trades": sum(
                        1 for x in sub if x["trades_total"] >= settings.min_trades_calibration
                    ),
                    "candidates_surviving_funding": sum(
                        1 for x in sub if x["survives_funding_stress"]
                    ),
                    "total_trades_executed": sum(x["trades_total"] for x in sub),
                    "total_rej_below_min_qty": sum(x["rejected_below_min_qty"] for x in sub),
                    "total_rej_below_min_notional": sum(
                        x["rejected_below_min_notional"] for x in sub
                    ),
                    "total_rej_stop_beyond_liq": sum(x["rejected_stop_beyond_liq"] for x in sub),
                    "total_liquidations": sum(x["liquidations"] for x in sub),
                    "avg_net_return_pct": round(
                        sum(x["net_return_pct"] for x in sub) / len(sub), 2
                    ),
                    "avg_max_drawdown_pct": round(
                        sum(x["max_drawdown_pct"] for x in sub) / len(sub), 2
                    ),
                }
            )

    _write_csv(out / "phase_b_stop_comparison.csv", phase_b_rows)
    _write_json(out / "phase_b_stop_comparison.json", phase_b_rows)
    _write_csv(out / "phase_b_stop_model_summary.csv", stop_summary)
    _write_csv(out / "phase_b_side_breakdown.csv", side_rows)

    manifest = {
        "git_commit_sha": resolve_git_commit_sha(),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "data_source": DATA_SOURCE,
        "window_utc": {"start": _iso(settings.start_ms), "end_exclusive": _iso(settings.end_ms)},
        "symbols": list(settings.symbols),
        "timeframes": list(settings.timeframes),
        "mtf_pairs": [list(p) for p in settings.mtf_pairs],
        "macro_regime_filter": f"4H_EMA{settings.macro_ema_period}_CAUSAL",
        "min_trades_calibration": settings.min_trades_calibration,
        "holdout_2026_unlocked": False,
        "accounting_totals": dict(totals),
        "accounting_ok": totals["planned"]
        == totals["executed"] + totals["failed"] + totals["discarded"],
        "phase_a_candidates_executed": len(cand_inputs),
        "phase_a_eligible": len(eligible),
        "phase_a_insufficient_evidence": sum(1 for e in ranked if e.insufficient_evidence),
        "phase_b_top_n": len(top15),
        "stop_models_compared": [a[0] for a in STOP_MODEL_ARMS],
        "parameters_hash": compute_parameters_hash(
            {
                "symbols": list(settings.symbols),
                "timeframes": list(settings.timeframes),
                "stop_models": [a[0] for a in STOP_MODEL_ARMS],
                "min_trades": settings.min_trades_calibration,
            }
        ),
    }
    _write_json(out / "manifest.json", manifest)
    return manifest
