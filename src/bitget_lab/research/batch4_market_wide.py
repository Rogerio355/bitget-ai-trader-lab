"""Lote Empírico 4: generalização de 7 estratégias fixas em 50 moedas + carteira multi-ativo.

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; somente endpoints públicos read-only (zero API keys).
- Zero recalibração por moeda: os 7 conjuntos de parâmetros são 100% fixos em todo o universo.
- 2H é agregado exclusivamente a partir de candles 1H fechados em UTC.
- Novo split cronológico 60/20/20: holdout final (~2026-09-07 a 2026-12-25) 100% SELADO
  (`holdout_is_untouched == True`, `holdout_unlock_count == 0`).
- Simulação cronológica de carteira multi-ativo (máx. 2 posições simultâneas nas 50 moedas) em
  `reference_20_5x` (US$ 20, 5x) e `reference_50_5x` (US$ 50, 5x), com dimensionamento pela
  distância do stop via `size_position`.
"""

from __future__ import annotations

import csv
import json
import math
import statistics
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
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
    SimulatedExecutionEngine,
)
from bitget_lab.indicators import atr
from bitget_lab.metrics import (
    compute_parameters_hash,
    compute_performance_metrics,
    compute_side_breakdown,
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
from bitget_lab.risk import (
    ContractSpec,
    CostModelConfig,
    ExitManagementConfig,
    StopModelConfig,
    compute_initial_stop_price,
    compute_r_target_price,
    size_position,
)
from bitget_lab.strategies import SideMode, generate_strategy_signals

DATA_SOURCE = "bitget_public_v2_real_50_universe_batch4"
BATCH4_TIMEFRAMES: tuple[str, ...] = ("1H", "2H")
TieBreakerMode = Literal["alphabetical", "volume_24h", "atr_pct"]
_BARS_PER_24H: dict[str, int] = {"15m": 96, "30m": 48, "1H": 24, "2H": 12, "4H": 6}


@dataclass(frozen=True)
class FixedStrategyArm:
    """Estratégia com parâmetros 100% fixos aplicada a todas as 50 moedas sem recalibração."""

    arm_id: str
    strategy_id: str
    side_mode: SideMode
    stop_mode: str  # "native_atr" ou "structural"
    macro_ema_period: int = 200
    target_r_multiple: float = 2.0

    @property
    def stop_config(self) -> StopModelConfig:
        if self.stop_mode == "structural":
            return StopModelConfig(mode="structural", structural_buffer_atr=0.10)
        return StopModelConfig(mode="atr", atr_multiplier=2.0)

    @property
    def exit_config(self) -> ExitManagementConfig:
        return ExitManagementConfig(target_r_multiple=self.target_r_multiple)


# As 7 estratégias fixas aprovadas pelo usuário (zero recalibração por moeda)
BATCH4_FIXED_STRATEGIES: tuple[FixedStrategyArm, ...] = (
    FixedStrategyArm("S22_LS_ATR2R", "S22", "LONG_AND_SHORT", "native_atr"),
    FixedStrategyArm("C34_LONG_2R", "C34", "LONG", "native_atr"),
    FixedStrategyArm("S59_LS_ATR2R", "S59", "LONG_AND_SHORT", "native_atr"),
    FixedStrategyArm("S36_LS_STRUCT2R", "S36", "LONG_AND_SHORT", "structural"),
    FixedStrategyArm("S04_SHORT_STRUCT2R", "S04", "SHORT", "structural"),
    FixedStrategyArm("C43_SHORT_2R", "C43", "SHORT", "native_atr"),
    FixedStrategyArm("C47_SHORT_2R", "C47", "SHORT", "native_atr"),
)


@dataclass(frozen=True)
class Batch4Settings:
    """Parâmetros reprodutíveis do Lote Empírico 4."""

    start_ms: int
    end_ms: int
    symbols: tuple[str, ...]
    timeframes: tuple[str, ...] = BATCH4_TIMEFRAMES
    output_dir: str = "reports/lote_empirico_4"
    cache_dir: str = "data_cache"


def load_universe_symbols(csv_path: str | Path) -> tuple[str, ...]:
    """Lê a lista exata de símbolos elegíveis da sonda do Lote 4."""
    with Path(csv_path).open(encoding="utf-8") as fp:
        return tuple(
            row["symbol"].strip().upper() for row in csv.DictReader(fp) if row.get("symbol")
        )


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


_MTF_STRATEGY_IDS: frozenset[str] = frozenset({"S67", "S68", "S69", "S70", "S71"})


def _generate_filtered_signals(
    arm: FixedStrategyArm,
    bars: Sequence[OHLCVBar],
    macro_4h: Sequence[OHLCVBar],
) -> tuple[list[EntrySignal], list[Any]]:
    htf_bars = macro_4h if arm.strategy_id in _MTF_STRATEGY_IDS else None
    entries, exits = generate_strategy_signals(
        strategy_id=arm.strategy_id,
        bars=bars,
        side_mode=arm.side_mode,
        stop_config=arm.stop_config,
        exit_config=arm.exit_config,
        htf_bars=htf_bars,
    )
    entries = apply_macro_regime_filter(entries, bars, macro_4h, ema_period=arm.macro_ema_period)
    if arm.stop_mode == "structural":
        entries = ensure_causal_structural_stop_levels(entries, bars)
    return entries, exits


def run_batch4_shard(
    *,
    shard_index: int,
    num_shards: int,
    settings: Batch4Settings,
    strategies: Sequence[FixedStrategyArm] = BATCH4_FIXED_STRATEGIES,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Coleta + qualidade + split (holdout selado) + avaliação das 7 estratégias para 1 shard."""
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
    side_rows: list[dict[str, Any]] = []
    contracts_used: dict[str, dict[str, Any]] = {}
    planned = executed = failed = discarded = 0

    for sym in shard_syms:
        if sym not in contracts:
            for _tf in settings.timeframes:
                for _arm in strategies:
                    planned += 1
                    failed += 1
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

            sp = split_dataset_chronologically(bars_all)
            if not sp.holdout_is_untouched or sp.holdout_unlock_count != 0:
                raise RuntimeError(f"Holdout touched for {sym} {tf}!")
            cal_bars = sp.calibration_bars
            split_rows.append(
                {
                    "symbol": sym,
                    "timeframe": tf,
                    "total_bars": len(bars_all),
                    "calibration_bars": len(cal_bars),
                    "calibration_start_utc": _iso(cal_bars[0].timestamp_ms),
                    "calibration_end_utc": _iso(cal_bars[-1].close_timestamp_ms),
                    "holdout_bars": sp.holdout_bars_count,
                    "holdout_start_utc": _iso(sp.holdout_start_timestamp_ms),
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
                    if arm.side_mode in ("LONG", "SHORT"):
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
                    else:
                        st01 = _adverse_funding_stress_on_positions(
                            sim=sim,
                            bars=cal_bars,
                            adverse_rate_per_8h=0.0001,
                            initial_capital=prof_unc.capital_usdt,
                        )
                        st03 = _adverse_funding_stress_on_positions(
                            sim=sim,
                            bars=cal_bars,
                            adverse_rate_per_8h=0.0003,
                            initial_capital=prof_unc.capital_usdt,
                        )
                        st01_net = st01["stressed_net_return_usdt"]
                        st03_net = st03["stressed_net_return_usdt"]

                    closed_pos = [p for p in sim.positions if not p.is_open]
                    gross_wins = sum(p.net_pnl_usdt for p in closed_pos if p.net_pnl_usdt > 0)
                    gross_losses = abs(
                        sum(p.net_pnl_usdt for p in closed_pos if p.net_pnl_usdt < 0)
                    )

                    eval_rows.append(
                        {
                            "symbol": sym,
                            "timeframe": tf,
                            "arm_id": arm.arm_id,
                            "strategy_id": arm.strategy_id,
                            "side_mode": arm.side_mode,
                            "trades_total": m.trades_total,
                            "winning_trades": m.winning_trades,
                            "net_return_usdt": round(m.net_return_usdt, 4),
                            "net_return_pct": round(m.net_return_pct, 4),
                            "gross_return_usdt": round(m.gross_return_usdt, 4),
                            "fees_usdt": round(m.total_fees_usdt, 4),
                            "slippage_usdt": round(m.total_slippage_spread_usdt, 4),
                            "net_wins_sum_usdt": round(gross_wins, 4),
                            "net_losses_sum_usdt": round(gross_losses, 4),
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

                    if arm.side_mode == "LONG_AND_SHORT":
                        bd = compute_side_breakdown(
                            sim, timeframe=tf, bars_count=len(cal_bars), min_trades_threshold=30
                        )
                        for sc, ms in (("LONG", bd.long_only), ("SHORT", bd.short_only)):
                            side_rows.append(
                                {
                                    "symbol": sym,
                                    "timeframe": tf,
                                    "arm_id": arm.arm_id,
                                    "scope": sc,
                                    "trades_total": ms.trades_total,
                                    "net_return_usdt": round(ms.net_return_usdt, 4),
                                    "net_return_pct": round(ms.net_return_pct, 4),
                                }
                            )
                    executed += 1
                except Exception:
                    failed += 1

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
        "quality_rows": quality_rows,
        "split_rows": split_rows,
        "eval_rows": eval_rows,
        "side_rows": side_rows,
    }
    _write_json(shard_out / "shard_result.json", payload)
    return payload


@dataclass
class _OpenPortfolioPos:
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


def simulate_multi_asset_portfolio(
    *,
    arm: FixedStrategyArm,
    timeframe: str,
    profile: AccountProfile,
    assets_data: dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...], tuple[OHLCVBar, ...]]],
    cost_model: CostModelConfig | None = None,
    tie_breaker: TieBreakerMode = "volume_24h",
    funding_events_by_symbol: dict[str, Sequence[FundingEvent]] | None = None,
    include_trade_pnls: bool = False,
) -> dict[str, Any]:
    """Simulador cronológico de carteira multi-ativo (máx. 2 posições simultâneas nas 50 moedas).

    - Zero look-ahead: sinais no fechamento da barra `i` são armados para execução na barra `i+1`.
    - Desempate estritamente causal (`tie_breaker`) usando apenas dados fechados até a barra `i`:
      * `alphabetical`: ordem lexicográfica por símbolo.
      * `volume_24h`: maior volume nocional (USDT) acumulado nas últimas 24h fechadas.
      * `atr_pct`: maior ATR(14) / close no último candle fechado.
    - Regra conservadora em barra ambígua (stop primeiro).
    - Dimensionamento exato pela distância do stop via `size_position` sobre equity atual.
    - Suporte opcional a funding rate real da Bitget (`funding_events_by_symbol`), sempre
      reportando também estresse conservador de 0,01% e 0,03%/8h.
    """
    costs = cost_model or CostModelConfig()
    slip_bps = costs.slippage_bps + 0.5 * costs.spread_bps
    lookback_24h = _BARS_PER_24H.get(timeframe, 24)

    # Pré-calcula sinais causais, ATR e score causal de desempate por moeda (barra i fechada)
    bars_by_ts_sym: dict[int, dict[str, OHLCVBar]] = {}
    signals_by_exec_ts: dict[int, list[tuple[str, EntrySignal, float, float]]] = {}
    contracts_map: dict[str, ContractSpec] = {}
    all_timestamps: set[int] = set()

    for sym in sorted(assets_data):
        contract, cal_bars, macro_4h = assets_data[sym]
        contracts_map[sym] = contract
        entries, _ = _generate_filtered_signals(arm, cal_bars, macro_4h)
        atr14 = atr(
            [b.high for b in cal_bars],
            [b.low for b in cal_bars],
            [b.close for b in cal_bars],
            14,
        )
        # Prefix sum causal de volume nocional (close * volume) para volume 24h em O(1)
        prefix_qvol: list[float] = [0.0] * (len(cal_bars) + 1)
        for idx_b, b in enumerate(cal_bars):
            all_timestamps.add(b.timestamp_ms)
            bars_by_ts_sym.setdefault(b.timestamp_ms, {})[sym] = b
            prefix_qvol[idx_b + 1] = prefix_qvol[idx_b] + max(0.0, b.volume * b.close)

        for sig in entries:
            sig_i = sig.signal_bar_index
            exec_idx = sig_i + 1
            if exec_idx >= len(cal_bars):
                continue
            a_val = atr14[sig_i]
            if not math.isfinite(a_val) or a_val <= 0.0:
                continue
            if tie_breaker == "volume_24h":
                win_start = max(0, sig_i - lookback_24h + 1)
                score = prefix_qvol[sig_i + 1] - prefix_qvol[win_start]
            elif tie_breaker == "atr_pct":
                close_i = cal_bars[sig_i].close
                score = (a_val / close_i) if close_i > 0.0 else 0.0
            else:
                score = 0.0
            exec_ts = cal_bars[exec_idx].timestamp_ms
            signals_by_exec_ts.setdefault(exec_ts, []).append((sym, sig, a_val, score))

    # Indexa eventos reais de funding por símbolo ordenados por timestamp
    real_funding_map: dict[str, list[FundingEvent]] = {}
    if funding_events_by_symbol:
        for sym, evs in funding_events_by_symbol.items():
            real_funding_map[sym] = sorted(evs, key=lambda e: e.timestamp_ms)

    cash = profile.capital_usdt
    peak_eq = cash
    max_dd_pct = 0.0
    open_positions: list[_OpenPortfolioPos] = []
    closed_pnls: list[float] = []
    closed_r_multiples: list[float] = []
    closed_st01_pnls: list[float] = []
    closed_st03_pnls: list[float] = []
    rej_counts: Counter[str] = Counter()
    symbol_trade_counts: Counter[str] = Counter()
    total_fees = 0.0
    total_slip = 0.0
    total_real_funding = 0.0
    real_funding_events_applied = 0
    liquidations = 0
    orders_attempted = 0
    symbols_traded: set[str] = set()

    for ts in sorted(all_timestamps):
        bar_map = bars_by_ts_sym.get(ts, {})

        # 1. Atualiza posições abertas (liquidação / stop / alvo; stop primeiro se ambíguo)
        still_open: list[_OpenPortfolioPos] = []
        for pos in open_positions:
            bar = bar_map.get(pos.symbol)
            if bar is None:
                still_open.append(pos)
                continue
            contract = contracts_map[pos.symbol]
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
            is_liq = False
            if hit_liq:
                exit_raw = pos.liq_price
                is_liq = True
            elif hit_stop:
                exit_raw = pos.stop_price
            elif hit_tp and pos.target_price is not None:
                exit_raw = pos.target_price

            if exit_raw is None:
                still_open.append(pos)
                continue

            if is_liq:
                liquidations += 1
            # Slippage adverso na saída
            if pos.side == "LONG":
                exit_px = exit_raw * (1.0 - slip_bps / 10_000.0)
                gross = (exit_px - pos.entry_price) * pos.qty
            else:
                exit_px = exit_raw * (1.0 + slip_bps / 10_000.0)
                gross = (pos.entry_price - exit_px) * pos.qty

            exit_fee = abs(exit_px * pos.qty) * contract.taker_fee_rate
            slip_est = abs(exit_raw - exit_px) * pos.qty
            base_net_pnl = gross - pos.entry_fee - exit_fee
            ref_px = 0.5 * (pos.entry_price + exit_px)

            # Funding real da Bitget (quando fornecido) nos timestamps efetivos de liquidação
            real_f_pnl = 0.0
            for fev in real_funding_map.get(pos.symbol, ()):
                if pos.entry_ts < fev.timestamp_ms <= ts:
                    signed = -fev.rate if pos.side == "LONG" else fev.rate
                    real_f_pnl += pos.qty * ref_px * signed
                    real_funding_events_applied += 1

            net_pnl = base_net_pnl + real_f_pnl
            total_fees += pos.entry_fee + exit_fee
            total_slip += slip_est
            total_real_funding += real_f_pnl
            cash += pos.margin_usdt + net_pnl
            closed_pnls.append(net_pnl)
            closed_r_multiples.append((net_pnl / pos.risk_usdt) if pos.risk_usdt > 0.0 else 0.0)
            symbol_trade_counts[pos.symbol] += 1

            # Estresse conservador de funding (0.01% e 0.03% por 8h aberta sobre PnL de execução)
            first_f = ((pos.entry_ts + EIGHT_HOURS_MS - 1) // EIGHT_HOURS_MS) * EIGHT_HOURS_MS
            ev_cnt = (1 + (ts - 1 - first_f) // EIGHT_HOURS_MS) if ts > first_f else 0
            closed_st01_pnls.append(base_net_pnl - ev_cnt * pos.qty * ref_px * 0.0001)
            closed_st03_pnls.append(base_net_pnl - ev_cnt * pos.qty * ref_px * 0.0003)

        open_positions = still_open

        # 2. Avalia novos sinais neste timestamp segundo o critério causal `tie_breaker`
        open_syms = {p.symbol for p in open_positions}
        candidates = signals_by_exec_ts.get(ts, ())
        ordered_candidates = (
            sorted(candidates, key=lambda x: x[0])
            if tie_breaker == "alphabetical"
            else sorted(candidates, key=lambda x: (-x[3], x[0]))
        )
        for sym, sig, atr_val, _score in ordered_candidates:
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
            # Preço de entrada (MARKET na abertura da barra seguinte ou STOP gatilhado na barra)
            raw_entry = bar.open
            if sig.order_type == "STOP" and sig.trigger_price is not None:
                if sig.side == "LONG":
                    if bar.high < sig.trigger_price:
                        continue
                    raw_entry = max(bar.open, sig.trigger_price)
                else:
                    if bar.low > sig.trigger_price:
                        continue
                    raw_entry = min(bar.open, sig.trigger_price)

            entry_px = (
                raw_entry * (1.0 + slip_bps / 10_000.0)
                if sig.side == "LONG"
                else raw_entry * (1.0 - slip_bps / 10_000.0)
            )
            try:
                stop_px = compute_initial_stop_price(
                    side=sig.side,
                    entry_price=entry_px,
                    tick_size=contract.tick_size,
                    stop_config=arm.stop_config,
                    atr_value=atr_val,
                    structural_level=sig.structural_stop_level,
                    explicit_stop_price=sig.explicit_stop_price,
                )
                target_px = (
                    compute_r_target_price(
                        side=sig.side,
                        entry_price=entry_px,
                        initial_stop_price=stop_px,
                        r_multiple=arm.exit_config.target_r_multiple,
                        tick_size=contract.tick_size,
                    )
                    if arm.exit_config.target_r_multiple is not None
                    else None
                )
            except ValueError:
                rej_counts["INVALID_STOP_LEVEL"] += 1
                continue

            cur_equity = cash + sum(p.margin_usdt for p in open_positions)
            open_risk = sum(p.risk_usdt for p in open_positions)
            sizing = size_position(
                side=sig.side,
                entry_price=entry_px,
                stop_price=stop_px,
                equity_usdt=cur_equity,
                available_margin_usdt=cash,
                open_positions_count=len(open_positions),
                current_open_risk_usdt=open_risk,
                profile=profile,
                contract=contract,
                cost_config=costs,
                entry_is_maker=False,
            )
            if not sizing.approved:
                rej_counts[sizing.rejection_reason or "REJECTED"] += 1
                continue

            entry_fee = abs(entry_px * sizing.qty) * contract.taker_fee_rate
            if cash < sizing.required_margin_usdt + entry_fee:
                rej_counts["INSUFFICIENT_FREE_MARGIN"] += 1
                continue
            total_slip += abs(entry_px - raw_entry) * sizing.qty
            cash -= sizing.required_margin_usdt
            open_positions.append(
                _OpenPortfolioPos(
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

        # Marcação de drawdown da carteira
        equity = cash + sum(p.margin_usdt for p in open_positions)
        if equity > peak_eq:
            peak_eq = equity
        elif peak_eq > 0.0:
            max_dd_pct = max(max_dd_pct, 100.0 * (peak_eq - equity) / peak_eq)

    net_usdt = sum(closed_pnls)
    n_trades = len(closed_pnls)
    wins = sum(x for x in closed_pnls if x > 0)
    losses = abs(sum(x for x in closed_pnls if x < 0))
    pf = (wins / losses) if losses > 0 else (None if wins == 0 else float("inf"))
    wr = (100.0 * sum(1 for x in closed_pnls if x > 0) / n_trades) if n_trades else 0.0
    exp_r = (sum(closed_r_multiples) / n_trades) if n_trades else 0.0

    # Concentração de trades por moeda
    top_syms = symbol_trade_counts.most_common(5)
    top1_sym = top_syms[0][0] if top_syms else ""
    top1_share = (100.0 * top_syms[0][1] / n_trades) if (top_syms and n_trades) else 0.0
    top5_share = (
        (100.0 * sum(c for _, c in top_syms) / n_trades) if (top_syms and n_trades) else 0.0
    )

    def _pf(vals: Sequence[float]) -> float | None:
        w = sum(x for x in vals if x > 0)
        lo = abs(sum(x for x in vals if x < 0))
        return round(w / lo, 4) if lo > 0 else None

    result: dict[str, Any] = {
        "arm_id": arm.arm_id,
        "timeframe": timeframe,
        "profile_id": profile.id,
        "tie_breaker": tie_breaker,
        "capital_usdt": profile.capital_usdt,
        "orders_attempted": orders_attempted,
        "trades_closed": n_trades,
        "unique_symbols_traded": len(symbols_traded),
        "top1_symbol": top1_sym,
        "top1_symbol_share_pct": round(top1_share, 2),
        "top5_symbols_share_pct": round(top5_share, 2),
        "net_return_usdt": round(net_usdt, 4),
        "net_return_pct": round(100.0 * net_usdt / profile.capital_usdt, 2),
        "expectancy_r": round(exp_r, 4),
        "fees_usdt": round(total_fees, 4),
        "slippage_usdt": round(total_slip, 4),
        "real_funding_usdt": round(total_real_funding, 4),
        "real_funding_events_applied": real_funding_events_applied,
        "profit_factor": None if pf is None or pf == float("inf") else round(pf, 4),
        "win_rate_pct": round(wr, 2),
        "max_drawdown_pct": round(max_dd_pct, 2),
        "liquidations": liquidations,
        "rej_below_min_qty": rej_counts.get("BELOW_MIN_QTY", 0),
        "rej_below_min_notional": rej_counts.get("BELOW_MIN_NOTIONAL", 0),
        "rej_stop_beyond_liq": rej_counts.get("STOP_BEYOND_LIQUIDATION", 0),
        "rej_max_positions": rej_counts.get("MAX_POSITIONS_REACHED", 0),
        "rej_max_total_risk": rej_counts.get("MAX_TOTAL_RISK_REACHED", 0),
        "rej_no_available_margin": (
            rej_counts.get("NO_AVAILABLE_MARGIN", 0)
            + rej_counts.get("INSUFFICIENT_FREE_MARGIN", 0)
        ),
        "rej_already_open_symbol": rej_counts.get("ALREADY_OPEN_SYMBOL", 0),
        "max_simultaneous_positions_cfg": profile.max_simultaneous_positions,
        "max_total_open_risk_pct_cfg": profile.max_total_open_risk_pct,
        "stress_001_net_usdt": round(sum(closed_st01_pnls), 4),
        "stress_001_pf": _pf(closed_st01_pnls),
        "stress_003_net_usdt": round(sum(closed_st03_pnls), 4),
        "stress_003_pf": _pf(closed_st03_pnls),
    }
    if include_trade_pnls:
        result["closed_pnls"] = closed_pnls
        result["closed_r_multiples"] = closed_r_multiples
    return result


def run_batch4_aggregate_and_portfolio(
    *,
    num_shards: int,
    settings: Batch4Settings,
    strategies: Sequence[FixedStrategyArm] = BATCH4_FIXED_STRATEGIES,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Consolida os shards das 50 moedas e roda a simulação de carteira multi-ativo."""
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
    all_side: list[dict[str, Any]] = []
    contracts_map: dict[str, ContractSpec] = {}
    totals = Counter()
    accounting_rows: list[dict[str, Any]] = []

    for idx in range(num_shards):
        p = shards_dir / f"shard_{idx}" / "shard_result.json"
        if not p.exists():
            raise FileNotFoundError(f"Missing shard artifact: {p}")
        data = json.loads(p.read_text(encoding="utf-8"))
        accounting_rows.append({"shard": f"shard_{idx}", **data["counts"]})
        totals.update(data["counts"])
        all_quality.extend(data["quality_rows"])
        all_splits.extend(data["split_rows"])
        all_eval.extend(data["eval_rows"])
        all_side.extend(data["side_rows"])
        for sym, c_dict in data["contracts"].items():
            contracts_map[sym] = ContractSpec.model_validate(c_dict)

    _write_csv(
        out / "data_quality_report.csv",
        [{k: v for k, v in q.items() if k != "gaps"} for q in all_quality],
    )
    _write_json(out / "data_quality_report.json", all_quality)
    _write_csv(out / "chronological_split.csv", all_splits)
    _write_csv(out / "accounting.csv", accounting_rows)
    _write_csv(out / "per_symbol_results.csv", all_eval)

    # 1. Resumo agregado do mercado inteiro por estratégia/TF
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
            tot_wins = sum(r["net_wins_sum_usdt"] for r in sub)
            tot_losses = sum(r["net_losses_sum_usdt"] for r in sub)
            agg_pf = round(tot_wins / tot_losses, 4) if tot_losses > 0 else None
            rets = [r["net_return_pct"] for r in with_trades] or [0.0]
            market_summary.append(
                {
                    "arm_id": arm.arm_id,
                    "strategy_id": arm.strategy_id,
                    "side_mode": arm.side_mode,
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
                    "total_trades_market": sum(r["trades_total"] for r in sub),
                    "mean_net_return_pct": round(statistics.mean(rets), 2),
                    "median_net_return_pct": round(statistics.median(rets), 2),
                    "aggregate_profit_factor": agg_pf,
                    "total_net_usdt_unc": round(sum(r["net_return_usdt"] for r in sub), 2),
                    "total_st01_usdt_unc": round(sum(r["stress_001_net_usdt"] for r in sub), 2),
                    "total_st03_usdt_unc": round(sum(r["stress_003_net_usdt"] for r in sub), 2),
                }
            )
    market_summary.sort(
        key=lambda r: (-r["pct_symbols_positive"], -(r["aggregate_profit_factor"] or 0))
    )
    _write_csv(out / "market_wide_summary.csv", market_summary)
    _write_json(out / "market_wide_summary.json", market_summary)

    # Breakdown LONG vs SHORT agregado do mercado inteiro
    side_agg: list[dict[str, Any]] = []
    for arm in strategies:
        if arm.side_mode != "LONG_AND_SHORT":
            continue
        for tf in settings.timeframes:
            for sc in ("LONG", "SHORT"):
                sub = [
                    r
                    for r in all_side
                    if r["arm_id"] == arm.arm_id and r["timeframe"] == tf and r["scope"] == sc
                ]
                with_tr = [r for r in sub if r["trades_total"] > 0]
                side_agg.append(
                    {
                        "arm_id": arm.arm_id,
                        "timeframe": tf,
                        "scope": sc,
                        "symbols_with_trades": len(with_tr),
                        "pct_symbols_positive": round(
                            100.0
                            * sum(1 for r in with_tr if r["net_return_usdt"] > 0)
                            / max(1, len(with_tr)),
                            1,
                        ),
                        "total_trades": sum(r["trades_total"] for r in sub),
                        "total_net_usdt_unc": round(sum(r["net_return_usdt"] for r in sub), 2),
                        "mean_net_return_pct": round(
                            statistics.mean([r["net_return_pct"] for r in with_tr] or [0.0]), 2
                        ),
                    }
                )
    _write_csv(out / "market_wide_side_breakdown.csv", side_agg)

    # 2. Carrega séries cacheadas da calibração (holdout SELADO!) para simulação de carteira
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
            sp = split_dataset_chronologically(bars_all)
            if not sp.holdout_is_untouched or sp.holdout_unlock_count != 0:
                raise RuntimeError("Holdout must remain sealed during Batch 4 portfolio sim!")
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
                    )
                )
    _write_csv(out / "portfolio_scanner_simulation.csv", portfolio_rows)
    _write_json(out / "portfolio_scanner_simulation.json", portfolio_rows)

    manifest = {
        "git_commit_sha": resolve_git_commit_sha(),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "data_source": DATA_SOURCE,
        "window_utc": {"start": _iso(settings.start_ms), "end_exclusive": _iso(settings.end_ms)},
        "symbols_count": len(settings.symbols),
        "timeframes": list(settings.timeframes),
        "fixed_strategies": [a.arm_id for a in strategies],
        "macro_regime_filter": "4H_EMA200_CAUSAL",
        "holdout_final_unlocked": False,
        "accounting_totals": dict(totals),
        "accounting_ok": totals["planned"]
        == totals["executed"] + totals["failed"] + totals["discarded"],
        "parameters_hash": compute_parameters_hash(
            {"symbols": list(settings.symbols), "strategies": [a.arm_id for a in strategies]}
        ),
    }
    _write_json(out / "manifest.json", manifest)
    return manifest
