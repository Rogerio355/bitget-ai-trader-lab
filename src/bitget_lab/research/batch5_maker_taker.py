"""Lote Empírico 5 (Opção A): impacto de execução Maker vs Taker em 5m, 15m e 30m.

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; somente endpoints públicos read-only (zero API keys).
- Zero recalibração por moeda: 8 braços direcionais fixos (4 LONG + 4 SHORT) aplicados nos
  mesmos parâmetros a todas as 12 moedas mais líquidas.
- Filtro causal 4H_EMA200_CAUSAL (apenas candles 4H fechados) e zero look-ahead.
- Novo split cronológico 60/20/20 na janela 2026-06-25..2026-12-25 UTC: holdout final
  (~37 dias) permanece 100% SELADO (`holdout_is_untouched == True`, `holdout_unlock_count == 0`).
- Comparação controlada nos mesmos sinais entre 3 modos de execução:
  * `taker_taker`: 0,06% entrada / 0,06% saída + 3 bps slippage/spread por perna.
  * `maker_taker`: 0,02% entrada (0 bps slip) / 0,06% saída (3 bps slip).
  * `maker_maker`: 0,02% entrada (0 bps slip) / 0,02% saída no TP (0 bps) e 0,06% taker no Stop
    (reportando também teto teórico `maker_maker_pure` 0,02%/0,02% para transparência total).
- Simulador de carteira multi-ativo com desempate causal `tie_breaker = "volume_24h"` em
  `reference_20_5x` (US$ 20, 5x) e `reference_50_5x` (US$ 50, 5x), máx. 2 posições simultâneas.
"""

from __future__ import annotations

import csv
import json
import math
import statistics
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import AccountProfile, load_lab_config
from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.engine import (
    EntrySignal,
    ExecutionConfig,
    FundingEvent,
    OHLCVBar,
    PositionRecord,
    SimulatedExecutionEngine,
)
from bitget_lab.indicators import atr
from bitget_lab.metrics import (
    compute_parameters_hash,
    resolve_git_commit_sha,
    split_dataset_chronologically,
)
from bitget_lab.research.batch2_multiregime import apply_macro_regime_filter
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch4_market_wide import FixedStrategyArm
from bitget_lab.research.robustness_batch1 import EIGHT_HOURS_MS
from bitget_lab.risk import (
    ContractSpec,
    CostModelConfig,
    StopModelConfig,
    compute_initial_stop_price,
    compute_r_target_price,
    size_position,
)
from bitget_lab.strategies import generate_strategy_signals

DATA_SOURCE = "bitget_public_v2_real_top12_ltf_batch5"
ExecutionMode = Literal["taker_taker", "maker_taker", "maker_maker"]
EXECUTION_MODES: tuple[ExecutionMode, ...] = ("taker_taker", "maker_taker", "maker_maker")
BATCH5_TIMEFRAMES: tuple[str, ...] = ("5m", "15m", "30m")
_BARS_PER_24H_LTF: dict[str, int] = {"5m": 288, "15m": 96, "30m": 48}

BATCH5_TOP12_SYMBOLS: tuple[str, ...] = (
    "BTCUSDT",
    "XRPUSDT",
    "CATIUSDT",
    "SKYAIUSDT",
    "MOVEUSDT",
    "HYPEUSDT",
    "NEARUSDT",
    "HOMEUSDT",
    "PEPEUSDT",
    "DOGEUSDT",
    "ENAUSDT",
    "INITUSDT",
)

# 8 braços direcionais fixos (4 LONG + 4 SHORT), zero recalibração por moeda
BATCH5_FIXED_ARMS: tuple[FixedStrategyArm, ...] = (
    FixedStrategyArm("C34_LONG_2R", "C34", "LONG", "native_atr"),
    FixedStrategyArm("C24_LONG_2R", "C24", "LONG", "explicit_or_atr"),
    FixedStrategyArm("S22_LONG_ATR2R", "S22", "LONG", "native_atr"),
    FixedStrategyArm("S59_LONG_ATR2R", "S59", "LONG", "native_atr"),
    FixedStrategyArm("C43_SHORT_2R", "C43", "SHORT", "native_atr"),
    FixedStrategyArm("C25_SHORT_2R", "C25", "SHORT", "explicit_or_atr"),
    FixedStrategyArm("S22_SHORT_ATR2R", "S22", "SHORT", "native_atr"),
    FixedStrategyArm("S59_SHORT_ATR2R", "S59", "SHORT", "native_atr"),
)

# Taxas de referência Bitget USDT-FUTURES (0,02% maker / 0,06% taker) e 3 bps de atrito taker
TAKER_FEE = 0.0006
MAKER_FEE = 0.0002
TAKER_SLIP_RATE = 0.0003  # 2 bps slippage + 1 bp half-spread = 3 bps por perna taker


@dataclass(frozen=True)
class Batch5Settings:
    """Configurações da execução do Lote Empírico 5 (Opção 1: 6 meses × Top 12)."""

    start_ms: int
    end_ms: int
    symbols: tuple[str, ...] = BATCH5_TOP12_SYMBOLS
    timeframes: tuple[str, ...] = BATCH5_TIMEFRAMES
    output_dir: Path = Path("reports/lote_empirico_5")
    cache_dir: Path = Path("data_cache")
    request_interval_seconds: float = 0.12
    macro_warmup_days: int = 45


def _iso(ms: int | None) -> str:
    if ms is None:
        return ""
    return datetime.fromtimestamp(ms / 1000.0, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_csv(path: Path, rows: Sequence[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fieldnames = list(rows[0].keys())
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def _merge_mark_bars(mkt: Sequence[OHLCVBar], mark: Sequence[OHLCVBar]) -> tuple[OHLCVBar, ...]:
    mark_by_ts = {b.timestamp_ms: b for b in mark}
    out: list[OHLCVBar] = []
    for b in mkt:
        mb = mark_by_ts.get(b.timestamp_ms)
        out.append(
            OHLCVBar(
                timestamp_ms=b.timestamp_ms,
                close_timestamp_ms=b.close_timestamp_ms,
                open=b.open,
                high=b.high,
                low=b.low,
                close=b.close,
                volume=b.volume,
                mark_open=mb.open if mb else b.open,
                mark_high=mb.high if mb else b.high,
                mark_low=mb.low if mb else b.low,
                mark_close=mb.close if mb else b.close,
            )
        )
    return tuple(out)


def _collect_ltf_symbol(
    *,
    client: BitgetPublicClient,
    symbol: str,
    start_ms: int,
    end_ms: int,
    timeframes: Sequence[str],
    macro_warmup_days: int,
) -> tuple[dict[str, tuple[OHLCVBar, ...]], list[dict[str, Any]]]:
    """Coleta 5m/15m/30m (market + mark) e 4H (com warmup de 45d para EMA200 causal)."""
    series: dict[str, tuple[OHLCVBar, ...]] = {}
    q_rows: list[dict[str, Any]] = []

    for tf in timeframes:
        mkt, q_mkt = client.fetch_candles(
            symbol=symbol, timeframe=tf, start_ms=start_ms, end_ms=end_ms, is_mark_price=False
        )
        mark, q_mark = client.fetch_candles(
            symbol=symbol, timeframe=tf, start_ms=start_ms, end_ms=end_ms, is_mark_price=True
        )
        series[tf] = _merge_mark_bars(mkt, mark)
        for kind, q in (("market", q_mkt), ("mark", q_mark)):
            q_rows.append(
                {
                    "symbol": symbol,
                    "timeframe": tf,
                    "kind": kind,
                    "raw_count": q.raw_count,
                    "valid_count": q.valid_count,
                    "duplicate_count": q.duplicate_count,
                    "invalid_ohlc_count": q.invalid_ohlc_count,
                    "zero_volume_count": q.zero_volume_count,
                    "gaps_count": len(q.gaps),
                    "missing_bars_total": q.missing_bars_total,
                    "is_clean": q.is_clean,
                    "first_bar_utc": _iso(q.first_timestamp_ms),
                    "last_bar_open_utc": _iso(q.last_timestamp_ms),
                }
            )

    # 4H para filtro causal EMA200 com 45 dias de aquecimento prévio
    start_4h = start_ms - macro_warmup_days * 24 * 3_600_000
    mkt_4h, q_4h = client.fetch_candles(
        symbol=symbol, timeframe="4H", start_ms=start_4h, end_ms=end_ms, is_mark_price=False
    )
    series["4H"] = mkt_4h
    q_rows.append(
        {
            "symbol": symbol,
            "timeframe": "4H",
            "kind": "market",
            "raw_count": q_4h.raw_count,
            "valid_count": q_4h.valid_count,
            "duplicate_count": q_4h.duplicate_count,
            "invalid_ohlc_count": q_4h.invalid_ohlc_count,
            "zero_volume_count": q_4h.zero_volume_count,
            "gaps_count": len(q_4h.gaps),
            "missing_bars_total": q_4h.missing_bars_total,
            "is_clean": q_4h.is_clean,
            "first_bar_utc": _iso(q_4h.first_timestamp_ms),
            "last_bar_open_utc": _iso(q_4h.last_timestamp_ms),
        }
    )
    return series, q_rows


def _generate_batch5_signals(
    arm: FixedStrategyArm,
    bars: Sequence[OHLCVBar],
    macro_4h: Sequence[OHLCVBar],
) -> tuple[list[EntrySignal], list[Any]]:
    raw_entries, exits = generate_strategy_signals(
        strategy_id=arm.strategy_id,
        bars=bars,
        side_mode=arm.side_mode,
        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
        exit_config=arm.exit_config,
    )
    filtered = apply_macro_regime_filter(
        raw_entries,
        bars,
        macro_4h,
        ema_period=arm.macro_ema_period,
    )
    out: list[EntrySignal] = []
    for sig in filtered:
        if arm.stop_mode == "explicit_or_atr" and sig.explicit_stop_price is not None:
            out.append(replace(sig, stop_config=StopModelConfig(mode="explicit")))
        else:
            out.append(replace(sig, stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0)))
    return out, list(exits)


def _reprice_closed_positions_for_mode(
    closed_positions: Sequence[PositionRecord],
    mode: ExecutionMode,
    *,
    pure_maker_exit: bool = False,
) -> tuple[list[float], list[float], list[float], list[float], float, float]:
    """Recalcula PnL líquido exato nos mesmos trades variando apenas taxa/slippage maker vs taker.

    - `taker_taker`: usa exatamente o `net_pnl_usdt` já simulado (0,06%/0,06% + 3 bps/perna).
    - `maker_taker`: reduz entrada de 0,06% + 3 bps para 0,02% + 0 bps; saída permanece taker.
    - `maker_maker`: entrada 0,02% (0 bps) + TP 0,02% (0 bps); Stop/Liq continua taker 0,06%
      (3 bps), exceto quando `pure_maker_exit=True` (teto teórico 0,02%/0,02%).
    """
    pnls: list[float] = []
    r_mults: list[float] = []
    st01_pnls: list[float] = []
    st03_pnls: list[float] = []
    tot_fees = 0.0
    tot_slip = 0.0

    for pos in closed_positions:
        entry_notional = abs(pos.entry_price * pos.initial_qty)
        exit_notional = (
            sum(abs(leg.exec_price * leg.qty) for leg in pos.exit_legs)
            if pos.exit_legs
            else entry_notional
        )
        total_fees_base = pos.entry_fee_usdt + pos.exit_fees_usdt
        total_slip_base = pos.slippage_spread_cost_usdt

        if mode == "taker_taker":
            net_pnl = pos.net_pnl_usdt
            fee_tot = total_fees_base
            slip_tot = total_slip_base
        else:
            # Economia exata na entrada ao passar de taker (0,06%+3bps) para maker (0,02%+0bps)
            entry_fee_saved = entry_notional * (TAKER_FEE - MAKER_FEE)
            entry_slip_saved = entry_notional * TAKER_SLIP_RATE
            exit_fee_saved = 0.0
            exit_slip_saved = 0.0
            is_tp_exit = str(pos.state).upper() in ("CLOSED_TARGET", "TAKE_PROFIT") or any(
                "TARGET" in leg.reason.upper() or "TP" in leg.reason.upper()
                for leg in pos.exit_legs
            )
            if mode == "maker_maker" and (is_tp_exit or pure_maker_exit):
                exit_fee_saved = exit_notional * (TAKER_FEE - MAKER_FEE)
                exit_slip_saved = exit_notional * TAKER_SLIP_RATE
            net_pnl = (
                pos.net_pnl_usdt
                + entry_fee_saved
                + entry_slip_saved
                + exit_fee_saved
                + exit_slip_saved
            )
            fee_tot = max(0.0, total_fees_base - entry_fee_saved - exit_fee_saved)
            slip_tot = max(0.0, total_slip_base - entry_slip_saved - exit_slip_saved)

        pnls.append(net_pnl)
        r_mults.append((net_pnl / pos.initial_risk_usdt) if pos.initial_risk_usdt > 0.0 else 0.0)
        tot_fees += fee_tot
        tot_slip += slip_tot

        # Estresse conservador de funding (0,01% e 0,03% por 8h aberta sobre PnL de execução)
        base_exec_pnl = net_pnl - pos.funding_pnl_usdt
        exit_ts = pos.exit_timestamp_ms or pos.entry_timestamp_ms
        first_f = ((pos.entry_timestamp_ms + EIGHT_HOURS_MS - 1) // EIGHT_HOURS_MS) * EIGHT_HOURS_MS
        ev_cnt = (1 + (exit_ts - 1 - first_f) // EIGHT_HOURS_MS) if exit_ts > first_f else 0
        ref_notional = 0.5 * (entry_notional + exit_notional)
        st01_pnls.append(base_exec_pnl - ev_cnt * ref_notional * 0.0001)
        st03_pnls.append(base_exec_pnl - ev_cnt * ref_notional * 0.0003)

    return pnls, r_mults, st01_pnls, st03_pnls, tot_fees, tot_slip


def run_batch5_shard(
    *,
    shard_index: int,
    num_shards: int,
    settings: Batch5Settings,
    arms: Sequence[FixedStrategyArm] = BATCH5_FIXED_ARMS,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Executa 1 shard (2 moedas × 3 TFs × 8 braços × 3 modos = 144 configs) na calibração (80%)."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")

    shard_syms = [s for idx, s in enumerate(settings.symbols) if idx % num_shards == shard_index]
    cache = MarketDataCache(settings.cache_dir)
    api = client or BitgetPublicClient(
        cache=cache, request_interval_seconds=settings.request_interval_seconds
    )
    config = load_lab_config()
    prof_unc = config.account_profiles["research_unconstrained"]
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}

    taker_cost = CostModelConfig(
        maker_fee_rate=TAKER_FEE,
        taker_fee_rate=TAKER_FEE,
        slippage_bps=2.0,
        spread_bps=2.0,
        tp_uses_maker_fee=False,
    )

    quality_rows: list[dict[str, Any]] = []
    split_rows: list[dict[str, Any]] = []
    eval_rows: list[dict[str, Any]] = []
    planned = executed = failed = discarded = 0

    for sym in shard_syms:
        if sym not in contracts:
            for _tf in settings.timeframes:
                for _arm in arms:
                    for _mode in EXECUTION_MODES:
                        planned += 1
                        failed += 1
            continue

        contract = contracts[sym]
        series_map, q_rows = _collect_ltf_symbol(
            client=api,
            symbol=sym,
            start_ms=settings.start_ms,
            end_ms=settings.end_ms,
            timeframes=settings.timeframes,
            macro_warmup_days=settings.macro_warmup_days,
        )
        quality_rows.extend(q_rows)
        macro_4h = series_map["4H"]

        for tf in settings.timeframes:
            bars = series_map[tf]
            split = split_dataset_chronologically(bars)
            if not split.holdout_is_untouched or split.holdout_unlock_count != 0:
                raise RuntimeError(f"Holdout seal violated for {sym} {tf}.")
            cal_bars = split.calibration_bars
            split_rows.append(
                {
                    "symbol": sym,
                    "timeframe": tf,
                    "total_bars": len(bars),
                    "calibration_bars": len(cal_bars),
                    "holdout_bars": len(bars) - len(cal_bars),
                    "calibration_start_utc": _iso(cal_bars[0].timestamp_ms),
                    "calibration_end_utc": _iso(cal_bars[-1].close_timestamp_ms),
                    "holdout_is_untouched": split.holdout_is_untouched,
                    "holdout_unlock_count": split.holdout_unlock_count,
                }
            )

            engine = SimulatedExecutionEngine(
                contract=contract,
                profile=prof_unc,
                config=ExecutionConfig(cost_model=taker_cost),
            )
            for arm in arms:
                try:
                    entries, exits = _generate_batch5_signals(arm, cal_bars, macro_4h)
                    sim = engine.run(cal_bars, entry_signals=entries, exit_signals=exits)
                    closed_pos = [p for p in sim.positions if not p.is_open]
                except Exception:
                    for _mode in EXECUTION_MODES:
                        planned += 1
                        failed += 1
                    continue

                for mode in EXECUTION_MODES:
                    planned += 1
                    executed += 1
                    pnls, r_mults, st01, st03, fees_u, slip_u = _reprice_closed_positions_for_mode(
                        closed_pos, mode, pure_maker_exit=False
                    )
                    n_tr = len(pnls)
                    net_u = sum(pnls)
                    wins = sum(x for x in pnls if x > 0.0)
                    losses = abs(sum(x for x in pnls if x < 0.0))
                    pf = (wins / losses) if losses > 0.0 else None
                    wr = (100.0 * sum(1 for x in pnls if x > 0.0) / n_tr) if n_tr > 0 else 0.0
                    exp_r = (sum(r_mults) / n_tr) if n_tr > 0 else 0.0

                    # Para maker_maker, calcula também teto teórico puro 0,02%/0,02%
                    pure_net_u: float | None = None
                    if mode == "maker_maker":
                        p_pnls, _, _, _, _, _ = _reprice_closed_positions_for_mode(
                            closed_pos, "maker_maker", pure_maker_exit=True
                        )
                        pure_net_u = round(sum(p_pnls), 2)

                    eval_rows.append(
                        {
                            "symbol": sym,
                            "timeframe": tf,
                            "arm_id": arm.arm_id,
                            "strategy_id": arm.strategy_id,
                            "side_mode": arm.side_mode,
                            "execution_mode": mode,
                            "trades": n_tr,
                            "net_return_usdt": round(net_u, 2),
                            "net_return_pct": round(100.0 * net_u / prof_unc.capital_usdt, 2),
                            "gross_wins_usdt": round(wins, 2),
                            "gross_losses_usdt": round(losses, 2),
                            "profit_factor": round(pf, 4) if pf is not None else None,
                            "expectancy_r": round(exp_r, 4),
                            "win_rate_pct": round(wr, 2),
                            "fees_usdt": round(fees_u, 2),
                            "slippage_usdt": round(slip_u, 2),
                            "stress_001_net_usdt": round(sum(st01), 2),
                            "stress_003_net_usdt": round(sum(st03), 2),
                            "maker_maker_pure_net_usdt": pure_net_u,
                            "insufficient_evidence": n_tr < 30,
                        }
                    )

    shard_dir = settings.output_dir / "shards" / f"shard_{shard_index}"
    shard_dir.mkdir(parents=True, exist_ok=True)
    _write_csv(shard_dir / "data_quality.csv", quality_rows)
    _write_csv(shard_dir / "chronological_split.csv", split_rows)
    _write_csv(shard_dir / "per_symbol_results.csv", eval_rows)
    acc = {
        "shard": f"shard_{shard_index}",
        "planned": planned,
        "executed": executed,
        "failed": failed,
        "discarded": discarded,
    }
    (shard_dir / "accounting.json").write_text(json.dumps(acc, indent=2), encoding="utf-8")
    return acc


@dataclass
class _OpenB5Pos:
    symbol: str
    side: str
    entry_ts: int
    entry_price: float
    qty: float
    margin_usdt: float
    stop_price: float
    target_price: float | None
    liq_price: float
    entry_fee: float
    risk_usdt: float


def simulate_batch5_portfolio(
    *,
    arm: FixedStrategyArm,
    timeframe: str,
    profile: AccountProfile,
    execution_mode: ExecutionMode,
    assets_data: dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...], tuple[OHLCVBar, ...]]],
    funding_events_by_symbol: dict[str, Sequence[FundingEvent]] | None = None,
    include_trade_pnls: bool = False,
) -> dict[str, Any]:
    """Simulador cronológico multi-ativo com desempate causal `volume_24h` e modo maker/taker."""
    lookback_24h = _BARS_PER_24H_LTF.get(timeframe, 48)
    entry_is_maker = execution_mode in ("maker_taker", "maker_maker")
    tp_is_maker = execution_mode == "maker_maker"
    entry_fee_rate = MAKER_FEE if entry_is_maker else TAKER_FEE
    entry_slip_rate = 0.0 if entry_is_maker else TAKER_SLIP_RATE
    tp_fee_rate = MAKER_FEE if tp_is_maker else TAKER_FEE
    tp_slip_rate = 0.0 if tp_is_maker else TAKER_SLIP_RATE

    cost_for_sizing = CostModelConfig(
        maker_fee_rate=MAKER_FEE,
        taker_fee_rate=TAKER_FEE,
        slippage_bps=0.0 if entry_is_maker else 2.0,
        spread_bps=0.0 if entry_is_maker else 2.0,
        tp_uses_maker_fee=tp_is_maker,
    )

    bars_by_ts_sym: dict[int, dict[str, OHLCVBar]] = {}
    signals_by_exec_ts: dict[int, list[tuple[str, EntrySignal, float, float]]] = {}
    contracts_map: dict[str, ContractSpec] = {}
    all_timestamps: set[int] = set()

    for sym in sorted(assets_data):
        contract, cal_bars, macro_4h = assets_data[sym]
        contracts_map[sym] = contract
        entries, _ = _generate_batch5_signals(arm, cal_bars, macro_4h)
        atr14 = atr(
            [b.high for b in cal_bars],
            [b.low for b in cal_bars],
            [b.close for b in cal_bars],
            14,
        )
        prefix_qvol = [0.0] * (len(cal_bars) + 1)
        for i_b, b in enumerate(cal_bars):
            all_timestamps.add(b.timestamp_ms)
            bars_by_ts_sym.setdefault(b.timestamp_ms, {})[sym] = b
            prefix_qvol[i_b + 1] = prefix_qvol[i_b] + max(0.0, b.volume * b.close)

        for sig in entries:
            sig_i = sig.signal_bar_index
            exec_idx = sig_i + 1
            if exec_idx >= len(cal_bars):
                continue
            a_val = atr14[sig_i]
            if not math.isfinite(a_val) or a_val <= 0.0:
                continue
            w0 = max(0, sig_i - lookback_24h + 1)
            vol_24h = prefix_qvol[sig_i + 1] - prefix_qvol[w0]
            exec_ts = cal_bars[exec_idx].timestamp_ms
            signals_by_exec_ts.setdefault(exec_ts, []).append((sym, sig, a_val, vol_24h))

    real_funding_map: dict[str, list[FundingEvent]] = {}
    if funding_events_by_symbol:
        for sym, evs in funding_events_by_symbol.items():
            real_funding_map[sym] = sorted(evs, key=lambda e: e.timestamp_ms)

    cash = profile.capital_usdt
    peak_eq = cash
    max_dd_pct = 0.0
    open_positions: list[_OpenB5Pos] = []
    closed_pnls: list[float] = []
    closed_r: list[float] = []
    closed_st01: list[float] = []
    closed_st03: list[float] = []
    rej_counts: Counter[str] = Counter()
    symbol_trade_counts: Counter[str] = Counter()
    symbols_traded: set[str] = set()
    total_fees = total_slip = total_real_funding = 0.0
    real_funding_events_applied = 0
    liquidations = orders_attempted = 0

    for ts in sorted(all_timestamps):
        bar_map = bars_by_ts_sym.get(ts, {})
        still_open: list[_OpenB5Pos] = []
        for pos in open_positions:
            bar = bar_map.get(pos.symbol)
            if bar is None:
                still_open.append(pos)
                continue
            m_low = bar.mark_low if bar.mark_low is not None else bar.low
            m_high = bar.mark_high if bar.mark_high is not None else bar.high

            hit_liq = (pos.side == "LONG" and m_low <= pos.liq_price) or (
                pos.side == "SHORT" and m_high >= pos.liq_price
            )
            hit_stop = (pos.side == "LONG" and bar.low <= pos.stop_price) or (
                pos.side == "SHORT" and bar.high >= pos.stop_price
            )
            hit_tp = pos.target_price is not None and (
                (pos.side == "LONG" and bar.high >= pos.target_price)
                or (pos.side == "SHORT" and bar.low <= pos.target_price)
            )

            exit_raw: float | None = None
            is_tp = False
            if hit_liq:
                exit_raw = pos.liq_price
                liquidations += 1
            elif hit_stop:
                exit_raw = pos.stop_price
            elif hit_tp and pos.target_price is not None:
                exit_raw = pos.target_price
                is_tp = True

            if exit_raw is None:
                still_open.append(pos)
                continue

            exit_slip = tp_slip_rate if is_tp else TAKER_SLIP_RATE
            exit_fee_r = tp_fee_rate if is_tp else TAKER_FEE
            if pos.side == "LONG":
                exit_px = exit_raw * (1.0 - exit_slip)
                gross = (exit_px - pos.entry_price) * pos.qty
            else:
                exit_px = exit_raw * (1.0 + exit_slip)
                gross = (pos.entry_price - exit_px) * pos.qty

            exit_fee = abs(exit_px * pos.qty) * exit_fee_r
            base_net_pnl = gross - pos.entry_fee - exit_fee
            ref_px = 0.5 * (pos.entry_price + exit_px)

            real_f_pnl = 0.0
            for fev in real_funding_map.get(pos.symbol, ()):
                if pos.entry_ts < fev.timestamp_ms <= ts:
                    signed = -fev.rate if pos.side == "LONG" else fev.rate
                    real_f_pnl += pos.qty * ref_px * signed
                    real_funding_events_applied += 1

            net_pnl = base_net_pnl + real_f_pnl
            total_fees += pos.entry_fee + exit_fee
            total_slip += abs(exit_raw - exit_px) * pos.qty
            total_real_funding += real_f_pnl
            cash += pos.margin_usdt + net_pnl
            closed_pnls.append(net_pnl)
            closed_r.append((net_pnl / pos.risk_usdt) if pos.risk_usdt > 0.0 else 0.0)
            symbol_trade_counts[pos.symbol] += 1

            first_f = ((pos.entry_ts + EIGHT_HOURS_MS - 1) // EIGHT_HOURS_MS) * EIGHT_HOURS_MS
            ev_cnt = (1 + (ts - 1 - first_f) // EIGHT_HOURS_MS) if ts > first_f else 0
            closed_st01.append(base_net_pnl - ev_cnt * pos.qty * ref_px * 0.0001)
            closed_st03.append(base_net_pnl - ev_cnt * pos.qty * ref_px * 0.0003)

        open_positions = still_open

        open_syms = {p.symbol for p in open_positions}
        cands = sorted(signals_by_exec_ts.get(ts, ()), key=lambda x: (-x[3], x[0]))
        for sym, sig, atr_val, _vol in cands:
            bar = bar_map.get(sym)
            if bar is None:
                continue
            orders_attempted += 1
            if len(open_positions) >= profile.max_simultaneous_positions:
                rej_counts["MAX_POSITIONS_REACHED"] += 1
                continue
            if sym in open_syms:
                rej_counts["ALREADY_OPEN_SYMBOL"] += 1
                continue

            contract = contracts_map[sym]
            raw_entry = bar.open
            if sig.order_type == "STOP_ENTRY" and sig.trigger_price is not None:
                if sig.side == "LONG":
                    if bar.high < sig.trigger_price:
                        continue
                    raw_entry = max(bar.open, sig.trigger_price)
                else:
                    if bar.low > sig.trigger_price:
                        continue
                    raw_entry = min(bar.open, sig.trigger_price)

            entry_px = (
                raw_entry * (1.0 + entry_slip_rate)
                if sig.side == "LONG"
                else raw_entry * (1.0 - entry_slip_rate)
            )
            try:
                stop_px = compute_initial_stop_price(
                    side=sig.side,
                    entry_price=entry_px,
                    tick_size=contract.tick_size,
                    stop_config=sig.stop_config,
                    atr_value=atr_val,
                    explicit_stop_price=sig.explicit_stop_price,
                )
                target_px = compute_r_target_price(
                    side=sig.side,
                    entry_price=entry_px,
                    initial_stop_price=stop_px,
                    r_multiple=arm.target_r_multiple,
                    tick_size=contract.tick_size,
                )
            except ValueError:
                rej_counts["INVALID_STOP_LEVEL"] += 1
                continue

            cur_eq = cash + sum(p.margin_usdt for p in open_positions)
            open_risk = sum(p.risk_usdt for p in open_positions)
            sizing = size_position(
                side=sig.side,
                entry_price=entry_px,
                stop_price=stop_px,
                equity_usdt=cur_eq,
                available_margin_usdt=cash,
                open_positions_count=len(open_positions),
                current_open_risk_usdt=open_risk,
                profile=profile,
                contract=contract,
                cost_config=cost_for_sizing,
                entry_is_maker=entry_is_maker,
            )
            if not sizing.approved:
                rej_counts[sizing.rejection_reason or "REJECTED"] += 1
                continue

            entry_fee = abs(entry_px * sizing.qty) * entry_fee_rate
            total_slip += abs(entry_px - raw_entry) * sizing.qty
            cash -= sizing.required_margin_usdt
            open_positions.append(
                _OpenB5Pos(
                    symbol=sym,
                    side=sig.side,
                    entry_ts=ts,
                    entry_price=entry_px,
                    qty=sizing.qty,
                    margin_usdt=sizing.required_margin_usdt,
                    stop_price=stop_px,
                    target_price=target_px,
                    liq_price=sizing.liquidation_price,
                    entry_fee=entry_fee,
                    risk_usdt=sizing.estimated_risk_usdt,
                )
            )
            open_syms.add(sym)
            symbols_traded.add(sym)

        eq = cash + sum(p.margin_usdt for p in open_positions)
        if eq > peak_eq:
            peak_eq = eq
        elif peak_eq > 0.0:
            max_dd_pct = max(max_dd_pct, 100.0 * (peak_eq - eq) / peak_eq)

    n_tr = len(closed_pnls)
    net_u = sum(closed_pnls)
    most_common = symbol_trade_counts.most_common()
    top1_symbol = most_common[0][0] if most_common else ""
    top1_share = round(100.0 * most_common[0][1] / n_tr, 2) if (most_common and n_tr) else 0.0
    top5_share = (
        round(100.0 * sum(cnt for _, cnt in most_common[:5]) / n_tr, 2)
        if (most_common and n_tr)
        else 0.0
    )

    def _pf(vals: Sequence[float]) -> float | None:
        w = sum(x for x in vals if x > 0.0)
        lo = abs(sum(x for x in vals if x < 0.0))
        return round(w / lo, 4) if lo > 0.0 else None

    result: dict[str, Any] = {
        "arm_id": arm.arm_id,
        "side_mode": arm.side_mode,
        "timeframe": timeframe,
        "execution_mode": execution_mode,
        "profile_id": profile.id,
        "tie_breaker": "volume_24h",
        "capital_usdt": profile.capital_usdt,
        "orders_attempted": orders_attempted,
        "trades_closed": n_tr,
        "unique_symbols_traded": len(symbols_traded),
        "top1_symbol": top1_symbol,
        "top1_symbol_share_pct": top1_share,
        "top5_symbols_share_pct": top5_share,
        "net_return_usdt": round(net_u, 4),
        "net_return_pct": round(100.0 * net_u / profile.capital_usdt, 2),
        "expectancy_r": round((sum(closed_r) / n_tr) if n_tr else 0.0, 4),
        "profit_factor": _pf(closed_pnls),
        "win_rate_pct": round(
            (100.0 * sum(1 for x in closed_pnls if x > 0.0) / n_tr) if n_tr else 0.0, 2
        ),
        "max_drawdown_pct": round(max_dd_pct, 2),
        "liquidations": liquidations,
        "fees_usdt": round(total_fees, 4),
        "slippage_usdt": round(total_slip, 4),
        "real_funding_usdt": round(total_real_funding, 4),
        "real_funding_events_applied": real_funding_events_applied,
        "rej_max_positions": rej_counts.get("MAX_POSITIONS_REACHED", 0),
        "rej_below_min_qty": rej_counts.get("BELOW_MIN_QTY", 0),
        "rej_below_min_notional": rej_counts.get("BELOW_MIN_NOTIONAL", 0),
        "rej_stop_beyond_liq": rej_counts.get("STOP_BEYOND_LIQUIDATION", 0),
        "rej_max_total_risk": rej_counts.get("MAX_TOTAL_RISK_REACHED", 0),
        "stress_001_net_usdt": round(sum(closed_st01), 4),
        "stress_001_pf": _pf(closed_st01),
        "stress_003_net_usdt": round(sum(closed_st03), 4),
        "stress_003_pf": _pf(closed_st03),
    }
    if include_trade_pnls:
        result["closed_pnls"] = closed_pnls
    return result


def run_batch5_aggregate_and_portfolio(
    *,
    num_shards: int,
    settings: Batch5Settings,
    arms: Sequence[FixedStrategyArm] = BATCH5_FIXED_ARMS,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Consolida os 6 shards, compara maker vs taker e simula carteira multi-ativo (24h)."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")

    out_dir = settings.output_dir
    all_dq: list[dict[str, Any]] = []
    all_splits: list[dict[str, Any]] = []
    all_evals: list[dict[str, Any]] = []
    acc_rows: list[dict[str, Any]] = []

    for s_idx in range(num_shards):
        s_dir = out_dir / "shards" / f"shard_{s_idx}"
        acc_rows.append(json.loads((s_dir / "accounting.json").read_text(encoding="utf-8")))
        for fname, target in (
            ("data_quality.csv", all_dq),
            ("chronological_split.csv", all_splits),
            ("per_symbol_results.csv", all_evals),
        ):
            p = s_dir / fname
            if p.exists() and p.stat().st_size > 0:
                with p.open("r", encoding="utf-8") as f:
                    target.extend(list(csv.DictReader(f)))

    # Agregado por (arm_id, timeframe, execution_mode)
    summary_rows: list[dict[str, Any]] = []
    for arm in arms:
        for tf in settings.timeframes:
            for mode in EXECUTION_MODES:
                sub = [
                    r
                    for r in all_evals
                    if r["arm_id"] == arm.arm_id
                    and r["timeframe"] == tf
                    and r["execution_mode"] == mode
                ]
                n_syms = len(sub)
                if n_syms == 0:
                    continue
                rets = [float(r["net_return_pct"]) for r in sub]
                pos_cnt = sum(1 for r in sub if float(r["net_return_usdt"]) > 0.0)
                pos_st01 = sum(1 for r in sub if float(r["stress_001_net_usdt"]) > 0.0)
                pos_st03 = sum(1 for r in sub if float(r["stress_003_net_usdt"]) > 0.0)
                tot_trades = sum(int(r["trades"]) for r in sub)
                wins = sum(float(r["gross_wins_usdt"]) for r in sub)
                losses = sum(float(r["gross_losses_usdt"]) for r in sub)
                tot_net = sum(float(r["net_return_usdt"]) for r in sub)
                tot_st01 = sum(float(r["stress_001_net_usdt"]) for r in sub)
                tot_st03 = sum(float(r["stress_003_net_usdt"]) for r in sub)
                tot_fees = sum(float(r["fees_usdt"]) for r in sub)
                exp_r_avg = (
                    sum(float(r["expectancy_r"]) * int(r["trades"]) for r in sub) / tot_trades
                    if tot_trades > 0
                    else 0.0
                )
                pure_vals = [
                    float(r["maker_maker_pure_net_usdt"])
                    for r in sub
                    if r.get("maker_maker_pure_net_usdt") not in ("", None, "None")
                ]
                summary_rows.append(
                    {
                        "arm_id": arm.arm_id,
                        "side_mode": arm.side_mode,
                        "timeframe": tf,
                        "execution_mode": mode,
                        "symbols_evaluated": n_syms,
                        "pct_symbols_positive": round(100.0 * pos_cnt / n_syms, 1),
                        "pct_symbols_positive_st01": round(100.0 * pos_st01 / n_syms, 1),
                        "pct_symbols_positive_st03": round(100.0 * pos_st03 / n_syms, 1),
                        "total_trades": tot_trades,
                        "mean_net_return_pct": round(statistics.fmean(rets), 2),
                        "median_net_return_pct": round(statistics.median(rets), 2),
                        "aggregate_profit_factor": round(wins / losses, 4) if losses > 0 else None,
                        "weighted_expectancy_r": round(exp_r_avg, 4),
                        "total_net_usdt_unc": round(tot_net, 2),
                        "total_fees_usdt_unc": round(tot_fees, 2),
                        "total_st01_usdt_unc": round(tot_st01, 2),
                        "total_st03_usdt_unc": round(tot_st03, 2),
                        "maker_maker_pure_total_usdt": round(sum(pure_vals), 2)
                        if pure_vals
                        else None,
                    }
                )

    # Tabela direta de delta Maker vs Taker por (arm_id, timeframe)
    delta_rows: list[dict[str, Any]] = []
    by_key = {(r["arm_id"], r["timeframe"], r["execution_mode"]): r for r in summary_rows}
    for arm in arms:
        for tf in settings.timeframes:
            tt = by_key.get((arm.arm_id, tf, "taker_taker"))
            mt = by_key.get((arm.arm_id, tf, "maker_taker"))
            mm = by_key.get((arm.arm_id, tf, "maker_maker"))
            if not (tt and mt and mm):
                continue
            delta_rows.append(
                {
                    "arm_id": arm.arm_id,
                    "side_mode": arm.side_mode,
                    "timeframe": tf,
                    "total_trades": tt["total_trades"],
                    "tt_pct_pos": tt["pct_symbols_positive"],
                    "mt_pct_pos": mt["pct_symbols_positive"],
                    "mm_pct_pos": mm["pct_symbols_positive"],
                    "tt_mean_ret_pct": tt["mean_net_return_pct"],
                    "mt_mean_ret_pct": mt["mean_net_return_pct"],
                    "mm_mean_ret_pct": mm["mean_net_return_pct"],
                    "delta_mt_vs_tt_ret_pct": round(
                        mt["mean_net_return_pct"] - tt["mean_net_return_pct"], 2
                    ),
                    "delta_mm_vs_tt_ret_pct": round(
                        mm["mean_net_return_pct"] - tt["mean_net_return_pct"], 2
                    ),
                    "tt_pf": tt["aggregate_profit_factor"],
                    "mt_pf": mt["aggregate_profit_factor"],
                    "mm_pf": mm["aggregate_profit_factor"],
                    "tt_exp_r": tt["weighted_expectancy_r"],
                    "mt_exp_r": mt["weighted_expectancy_r"],
                    "mm_exp_r": mm["weighted_expectancy_r"],
                    "mm_st01_usdt": mm["total_st01_usdt_unc"],
                    "mm_pure_usdt": mm["maker_maker_pure_total_usdt"],
                }
            )

    # Simulação de carteira multi-ativo (volume_24h) sobre o cache local dos 12 ativos
    config = load_lab_config()
    ref_20_5x, ref_50_5x = _derive_batch3_profiles(config.account_profiles["reference_baseline"])
    cache = MarketDataCache(settings.cache_dir)
    api = client or BitgetPublicClient(
        cache=cache, request_interval_seconds=settings.request_interval_seconds
    )
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    cal_assets_by_tf: dict[
        str, dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...], tuple[OHLCVBar, ...]]]
    ] = {tf: {} for tf in settings.timeframes}

    for sym in settings.symbols:
        if sym not in contracts:
            continue
        series_map, _ = _collect_ltf_symbol(
            client=api,
            symbol=sym,
            start_ms=settings.start_ms,
            end_ms=settings.end_ms,
            timeframes=settings.timeframes,
            macro_warmup_days=settings.macro_warmup_days,
        )
        for tf in settings.timeframes:
            split = split_dataset_chronologically(series_map[tf])
            cal_assets_by_tf[tf][sym] = (contracts[sym], split.calibration_bars, series_map["4H"])

    portfolio_rows: list[dict[str, Any]] = []
    for arm in arms:
        for tf in settings.timeframes:
            for mode in EXECUTION_MODES:
                for prof in (ref_20_5x, ref_50_5x):
                    portfolio_rows.append(
                        simulate_batch5_portfolio(
                            arm=arm,
                            timeframe=tf,
                            profile=prof,
                            execution_mode=mode,
                            assets_data=cal_assets_by_tf[tf],
                        )
                    )

    # Exporta CSV/JSON consolidados
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_csv(out_dir / "accounting.csv", acc_rows)
    _write_csv(out_dir / "data_quality_report.csv", all_dq)
    _write_csv(out_dir / "chronological_split.csv", all_splits)
    _write_csv(out_dir / "per_symbol_results.csv", all_evals)
    _write_csv(out_dir / "maker_vs_taker_summary.csv", summary_rows)
    (out_dir / "maker_vs_taker_summary.json").write_text(
        json.dumps(summary_rows, indent=2), encoding="utf-8"
    )
    _write_csv(out_dir / "maker_vs_taker_delta.csv", delta_rows)
    _write_csv(out_dir / "portfolio_scanner_simulation.csv", portfolio_rows)
    (out_dir / "portfolio_scanner_simulation.json").write_text(
        json.dumps(portfolio_rows, indent=2), encoding="utf-8"
    )

    tot_planned = sum(int(r["planned"]) for r in acc_rows)
    tot_exec = sum(int(r["executed"]) for r in acc_rows)
    tot_fail = sum(int(r["failed"]) for r in acc_rows)
    tot_disc = sum(int(r["discarded"]) for r in acc_rows)
    holdout_sealed = all(
        str(r["holdout_is_untouched"]).lower() == "true" and int(r["holdout_unlock_count"]) == 0
        for r in all_splits
    )

    manifest = {
        "data_source": DATA_SOURCE,
        "git_commit_sha": resolve_git_commit_sha(),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "holdout_final_unlocked": not holdout_sealed,
        "symbols_count": len(settings.symbols),
        "symbols": list(settings.symbols),
        "timeframes": list(settings.timeframes),
        "execution_modes": list(EXECUTION_MODES),
        "macro_regime_filter": "4H_EMA200_CAUSAL",
        "tie_breaker": "volume_24h",
        "window_utc": {
            "start": _iso(settings.start_ms),
            "end_exclusive": _iso(settings.end_ms),
        },
        "accounting_totals": {
            "planned": tot_planned,
            "executed": tot_exec,
            "failed": tot_fail,
            "discarded": tot_disc,
        },
        "accounting_ok": tot_planned == (tot_exec + tot_fail + tot_disc),
        "parameters_hash": compute_parameters_hash(
            {
                "symbols": list(settings.symbols),
                "timeframes": list(settings.timeframes),
                "arms": [a.arm_id for a in arms],
                "modes": list(EXECUTION_MODES),
            }
        ),
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
    )
    return {
        "manifest": manifest,
        "summary_rows": summary_rows,
        "delta_rows": delta_rows,
        "portfolio_rows": portfolio_rows,
    }
