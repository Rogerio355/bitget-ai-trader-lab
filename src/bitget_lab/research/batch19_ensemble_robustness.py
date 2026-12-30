"""Lote Empírico 19 — Sensibilidade de Stop ATR(14), Correlação, Ensembles & Monte Carlo.

100% offline sobre o cache local do Lote 13 (`_forbid_http`, zero chamadas HTTP à Bitget,
zero holdout novo desbloqueado, `LIVE_TRADING_ENABLED = False`).

Estratégias alvo (8 ativas multi-regime, sempre `taker_taker`, 5x, 2 slots, `volume_24h`):
1. C05_LONG_HYBRID_4H   (C05, 4H,  LONG,           hybrid_p50_2_0r_be_trail, 4H_EMA200_CAUSAL)
2. C34_LONG_3_5R_30M    (C34, 30m, LONG,           fixed_3_5r,               4H_EMA200_CAUSAL)
3. C51_SHORT_3_5R_30M   (C51, 30m, SHORT,          fixed_3_5r,               4H_EMA200_CAUSAL)
4. C35_SHORT_HYBRID_30M (C35, 30m, SHORT,          hybrid_p50_2_0r_be_trail, LOCAL_EMA100_CAUSAL)
5. C43_LS_2R_2H         (C43, 2H,  LONG_AND_SHORT, fixed_2_0r,               4H_EMA200_CAUSAL)
6. C43_LS_3_5R_12H      (C43, 12H, LONG_AND_SHORT, fixed_3_5r,               4H_EMA200_CAUSAL)
7. S32_LS_HYBRID_6H     (S32, 6H,  LONG_AND_SHORT, hybrid_p50_2_0r_be_trail, 4H_EMA200_CAUSAL)
8. S14_LS_2R_6H         (S14, 6H,  LONG_AND_SHORT, fixed_2_0r,               4H_EMA200_CAUSAL)

Nota crítica de honestidade técnica (auditada em `signals.py`):
- Os 6 templates de candles (`C05`, `C34`, `C51`, `C35`, `C43_2H`, `C43_12H`) emitem stop nativo
  `explicit` (`ps.stop_loss_price`). Na Parte A substituímos explicitamente por
  `StopModelConfig(mode="atr", atr_multiplier=m)` (`1.5x`, `2.0x`, `2.5x`) para medir
  sensibilidade real a ATR(14), e também reportamos `native_explicit` lado a lado.
- Na Parte B (Correlação + Ensembles), usamos os stops nativos de produção (`explicit` para
  candles, `atr 2.0x` para `S32`/`S14`). Na Parte C (Monte Carlo 1.000 sims, seed fixa),
  reportamos tanto `atr_2.0x` (baseline ATR) quanto `native_explicit` (onde diferente) + os 3
  ensembles.
"""

from __future__ import annotations

import csv
import json
import math
import random
import subprocess
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import AccountProfile
from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.indicators import atr
from bitget_lab.paper.c43_scanner import build_paper_observation_profiles
from bitget_lab.research.batch11_exits import ExitModeSpec
from bitget_lab.research.batch13_bidirectional import (
    BATCH13_WINDOWS,
    MAKER_FEE,
    TAKER_FEE,
    TAKER_ONE_WAY_SLIP_RATE,
    FilterMode,
    _calc_pf,
    _funding_events_count,
    _merge_mark_bars,
    _taker_cost_model,
    apply_causal_filter,
)
from bitget_lab.research.batch15_htf import aggregate_1h_to_htf
from bitget_lab.risk import (
    ContractSpec,
    ExitManagementConfig,
    StopModelConfig,
    compute_initial_stop_price,
    compute_r_target_price,
    floor_qty_to_lot,
    round_price_to_tick,
    size_position,
    update_trailing_stop_price,
)
from bitget_lab.strategies import SideMode, generate_strategy_signals

BARS_PER_24H: dict[str, int] = {
    "30m": 48,
    "1H": 24,
    "2H": 12,
    "4H": 6,
    "6H": 4,
    "12H": 2,
    "1D": 1,
}
TF_MS: dict[str, int] = {
    "30m": 30 * 60_000,
    "1H": 3_600_000,
    "2H": 2 * 3_600_000,
    "4H": 4 * 3_600_000,
    "6H": 6 * 3_600_000,
    "12H": 12 * 3_600_000,
}

_FIXED_2R = ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0)
_FIXED_3_5R = ExitModeSpec("fixed_3_5r", "2_extended_r", "Fixo 3.5R", target_r_multiple=3.5)
_HYB_2R = ExitModeSpec(
    "hybrid_p50_2_0r_be_trail",
    "4_hybrid",
    "Híbrido 50% 2.0R + BE + Trail 2.0x",
    target_r_multiple=None,
    partial_exit_r_multiple=2.0,
    partial_exit_fraction=0.5,
    move_stop_to_breakeven_on_partial=True,
    trailing_atr_multiplier=2.0,
)

ATR_MULTIPLIERS: tuple[float, ...] = (1.5, 2.0, 2.5)
MC_SIMULATIONS = 1000
MC_SEED = 20261230


@dataclass(frozen=True)
class TargetStrategySpec:
    """Especificação congelada de uma das 8 estratégias ativas avaliadas no Lote 19."""

    name: str
    strategy_id: str
    timeframe: Literal["30m", "2H", "4H", "6H", "12H"]
    side_mode: SideMode
    exit_mode: ExitModeSpec
    filter_mode: FilterMode
    is_candle_native_explicit: bool


BATCH19_STRATEGIES: tuple[TargetStrategySpec, ...] = (
    TargetStrategySpec(
        "C05_LONG_HYBRID_4H",
        "C05",
        "4H",
        "LONG",
        _HYB_2R,
        "4H_EMA200_CAUSAL",
        True,
    ),
    TargetStrategySpec(
        "C34_LONG_3_5R_30M",
        "C34",
        "30m",
        "LONG",
        _FIXED_3_5R,
        "4H_EMA200_CAUSAL",
        True,
    ),
    TargetStrategySpec(
        "C51_SHORT_3_5R_30M",
        "C51",
        "30m",
        "SHORT",
        _FIXED_3_5R,
        "4H_EMA200_CAUSAL",
        True,
    ),
    TargetStrategySpec(
        "C35_SHORT_HYBRID_30M",
        "C35",
        "30m",
        "SHORT",
        _HYB_2R,
        "LOCAL_EMA100_CAUSAL",
        True,
    ),
    TargetStrategySpec(
        "C43_LS_2R_2H",
        "C43",
        "2H",
        "LONG_AND_SHORT",
        _FIXED_2R,
        "4H_EMA200_CAUSAL",
        True,
    ),
    TargetStrategySpec(
        "C43_LS_3_5R_12H",
        "C43",
        "12H",
        "LONG_AND_SHORT",
        _FIXED_3_5R,
        "4H_EMA200_CAUSAL",
        True,
    ),
    TargetStrategySpec(
        "S32_LS_HYBRID_6H",
        "S32",
        "6H",
        "LONG_AND_SHORT",
        _HYB_2R,
        "4H_EMA200_CAUSAL",
        False,
    ),
    TargetStrategySpec(
        "S14_LS_2R_6H",
        "S14",
        "6H",
        "LONG_AND_SHORT",
        _FIXED_2R,
        "4H_EMA200_CAUSAL",
        False,
    ),
)

BATCH19_ENSEMBLES: dict[str, tuple[str, ...]] = {
    "E1_DUO_LTF_HTF": ("C05_LONG_HYBRID_4H", "C51_SHORT_3_5R_30M"),
    "E2_CORE_BALANCEADO": (
        "C05_LONG_HYBRID_4H",
        "C34_LONG_3_5R_30M",
        "C51_SHORT_3_5R_30M",
        "C35_SHORT_HYBRID_30M",
    ),
    "E3_MULTI_TF_ALL": tuple(s.name for s in BATCH19_STRATEGIES),
}

_PROFILES: tuple[AccountProfile, ...] = tuple(
    p
    for p in build_paper_observation_profiles()
    if p.id in ("reference_50_5x", "reference_20_5x")
)


def _forbid_http(url: str, params: dict[str, Any]) -> dict[str, Any]:
    raise RuntimeError(f"OFFLINE_CACHE_ONLY: HTTP call forbidden ({url}, {params})")


def override_signal_atr_stop(sig: EntrySignal, atr_multiplier: float) -> EntrySignal:
    """Força stop ATR(14) * `atr_multiplier` (limpa stop explícito de candles)."""
    return replace(
        sig,
        stop_config=StopModelConfig(mode="atr", atr_multiplier=atr_multiplier),
        explicit_stop_price=None,
        structural_stop_level=None,
    )


def _prefix_qvol(bars: Sequence[OHLCVBar]) -> list[float]:
    pq = [0.0]
    for b in bars:
        pq.append(pq[-1] + b.volume * b.close)
    return pq


def _load_symbol_bundle(
    api: BitgetPublicClient, symbol: str, start_ms: int, end_ms: int
) -> dict[str, Any]:
    """Carrega todas as séries necessárias do cache local (zero HTTP)."""
    mkt_30, _ = api.fetch_candles(
        symbol=symbol, timeframe="30m", start_ms=start_ms, end_ms=end_ms, is_mark_price=False
    )
    mark_30, _ = api.fetch_candles(
        symbol=symbol, timeframe="30m", start_ms=start_ms, end_ms=end_ms, is_mark_price=True
    )
    bars_30 = _merge_mark_bars(mkt_30, mark_30)

    mkt_1h, _ = api.fetch_candles(
        symbol=symbol, timeframe="1H", start_ms=start_ms, end_ms=end_ms, is_mark_price=False
    )
    mark_1h, _ = api.fetch_candles(
        symbol=symbol, timeframe="1H", start_ms=start_ms, end_ms=end_ms, is_mark_price=True
    )
    bars_1h = _merge_mark_bars(mkt_1h, mark_1h)

    bars_2h, _ = aggregate_1h_to_htf(bars_1h, hours=2)
    bars_4h, _ = aggregate_1h_to_htf(bars_1h, hours=4)
    bars_6h, _ = aggregate_1h_to_htf(bars_1h, hours=6)
    bars_12h, _ = aggregate_1h_to_htf(bars_1h, hours=12)

    macro_start = start_ms - 45 * 24 * 3_600_000
    macro_4h, _ = api.fetch_candles(
        symbol=symbol, timeframe="4H", start_ms=macro_start, end_ms=end_ms, is_mark_price=False
    )

    series: dict[str, tuple[OHLCVBar, ...]] = {
        "30m": bars_30,
        "2H": bars_2h,
        "4H": bars_4h,
        "6H": bars_6h,
        "12H": bars_12h,
    }
    atrs: dict[str, list[float]] = {}
    qvols: dict[str, list[float]] = {}
    for tf, brs in series.items():
        if brs:
            atrs[tf] = atr(
                [b.high for b in brs], [b.low for b in brs], [b.close for b in brs], 14
            )
            qvols[tf] = _prefix_qvol(brs)
        else:
            atrs[tf] = []
            qvols[tf] = [0.0]
    return {"series": series, "atrs": atrs, "qvols": qvols, "macro_4h": macro_4h}


@dataclass
class _EnsArmed:
    strategy_name: str
    symbol: str
    sig: EntrySignal
    exit_cfg: ExitManagementConfig
    timeframe: str
    arm_ts: int
    expiry_ts: int
    atr_val: float
    score: float


@dataclass
class _EnsPos:
    strategy_name: str
    symbol: str
    timeframe: str
    side: Literal["LONG", "SHORT"]
    exit_cfg: ExitManagementConfig
    entry_ts: int
    entry_price: float
    open_qty: float
    margin_usdt: float
    stop_price: float
    partial_px: float | None
    target_px: float | None
    liq_px: float
    entry_fee: float
    initial_risk_usdt: float
    risk_usdt: float
    realized_leg_net: float = 0.0
    partial_done: bool = False
    trailing_on: bool = False
    intrabar_entry_ts: int = -1
    legs_info: list[tuple[int, float, float]] = field(default_factory=list)


@dataclass(frozen=True)
class ClosedTradeRecord:
    strategy_name: str
    symbol: str
    side: Literal["LONG", "SHORT"]
    entry_ts: int
    exit_ts: int
    net_pnl: float
    r_mult: float
    st01: float
    st03: float


def simulate_multi_tf_portfolio(
    *,
    exec_bars_by_sym: dict[str, tuple[ContractSpec, Sequence[OHLCVBar]]],
    exec_timeframe: str,
    armed_events: Sequence[_EnsArmed],
    native_bars_close_map: dict[tuple[str, str], dict[int, tuple[float, float]]],
    # (symbol, timeframe) -> {close_ts_ms: (bar_close, atr14)}
    profile: AccountProfile,
    exec_mode: Literal["taker_taker", "maker_taker"] = "taker_taker",
    window_months: float = 12.0,
) -> dict[str, Any]:
    """Simulador causal multi-TF (2 slots globais, `volume_24h`, `taker_taker`).

    Regras de causalidade estrita:
    - Um sinal gerado no fechamento de uma barra TF (`arm_ts = bar.close_timestamp_ms`) só é
      avaliado em barras de execução com `exec_bar.timestamp_ms >= arm_ts`.
    - Stops, liquidações e TPs são verificados em cada barra fechada de execução (usando `mark_*`
      para liquidação).
    - Atualizações de trailing stop ATR ocorrem exclusivamente quando uma barra nativa do
      `timeframe` da estratégia que abriu a posição fecha (`exec_bar.close_timestamp_ms` presente
      em `native_bars_close_map[(symbol, timeframe)]`).
    """
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")

    costs = _taker_cost_model()
    entry_is_maker = exec_mode == "maker_taker"
    entry_fee_rate = MAKER_FEE if entry_is_maker else TAKER_FEE
    entry_slip_rate = 0.0 if entry_is_maker else TAKER_ONE_WAY_SLIP_RATE
    exec_tf_ms = TF_MS[exec_timeframe]

    bars_by_ts_sym: dict[int, dict[str, OHLCVBar]] = {}
    contracts_map: dict[str, ContractSpec] = {}
    all_ts: set[int] = set()
    for sym in sorted(exec_bars_by_sym):
        ct, brs = exec_bars_by_sym[sym]
        contracts_map[sym] = ct
        for b in brs:
            all_ts.add(b.timestamp_ms)
            bars_by_ts_sym.setdefault(b.timestamp_ms, {})[sym] = b

    events_by_arm: dict[int, list[_EnsArmed]] = defaultdict(list)
    for ev in armed_events:
        events_by_arm[ev.arm_ts].append(ev)
    arm_keys = sorted(events_by_arm.keys())
    arm_ptr = 0

    cash = profile.capital_usdt
    peak_eq = cash
    max_dd_pct = 0.0
    armed_orders: list[_EnsArmed] = []
    open_positions: list[_EnsPos] = []
    closed_trades: list[ClosedTradeRecord] = []
    rej: Counter[str] = Counter()
    liqs = 0

    def _close_leg(
        p: _EnsPos, leg_qty: float, raw_px: float, exit_ts: int, is_liq: bool = False
    ) -> None:
        nonlocal cash, liqs
        if is_liq:
            exec_px = p.liq_px
            margin_share = p.margin_usdt
            net_exec = -margin_share
            liqs += 1
        else:
            if p.side == "LONG":
                exec_px = raw_px * (1.0 - TAKER_ONE_WAY_SLIP_RATE)
                gross = leg_qty * (exec_px - p.entry_price)
            else:
                exec_px = raw_px * (1.0 + TAKER_ONE_WAY_SLIP_RATE)
                gross = leg_qty * (p.entry_price - exec_px)
            fee_u = leg_qty * exec_px * TAKER_FEE
            margin_share = p.margin_usdt * (leg_qty / p.open_qty)
            net_exec = max(-margin_share, gross - fee_u)

        ref_px = 0.5 * (p.entry_price + exec_px)
        cash += margin_share + net_exec
        p.margin_usdt = max(0.0, p.margin_usdt - margin_share)
        p.open_qty = max(0.0, round(p.open_qty - leg_qty, 12))
        p.realized_leg_net += net_exec
        p.legs_info.append((exit_ts, leg_qty * ref_px, net_exec))

        if p.open_qty <= 1e-12:
            total_net = p.realized_leg_net - p.entry_fee
            st01 = -p.entry_fee
            st03 = -p.entry_fee
            for lts, rnot, lnet in p.legs_info:
                ec = _funding_events_count(p.entry_ts, lts)
                st01 += lnet - ec * rnot * 0.0001
                st03 += lnet - ec * rnot * 0.0003
            rm = (total_net / p.initial_risk_usdt) if p.initial_risk_usdt > 0 else 0.0
            closed_trades.append(
                ClosedTradeRecord(
                    strategy_name=p.strategy_name,
                    symbol=p.symbol,
                    side=p.side,
                    entry_ts=p.entry_ts,
                    exit_ts=exit_ts,
                    net_pnl=total_net,
                    r_mult=rm,
                    st01=st01,
                    st03=st03,
                )
            )

    for ts in sorted(all_ts):
        bar_map = bars_by_ts_sym.get(ts, {})
        # Libera estritamente sinais cuja barra de sinal JÁ FECHOU (arm_ts <= ts)
        while arm_ptr < len(arm_keys) and arm_keys[arm_ptr] <= ts:
            armed_orders.extend(events_by_arm[arm_keys[arm_ptr]])
            arm_ptr += 1

        # Prioriza por ordem de fechamento causal, depois maior volume 24h, depois símbolo/nome
        ordered = sorted(
            armed_orders, key=lambda o: (o.arm_ts, -o.score, o.symbol, o.strategy_name)
        )
        next_armed: list[_EnsArmed] = []
        open_syms = {p.symbol for p in open_positions}
        new_pos_list: list[_EnsPos] = []

        for ord_req in ordered:
            if ts >= ord_req.expiry_ts:
                continue
            bar = bar_map.get(ord_req.symbol)
            if bar is None:
                if ts + exec_tf_ms < ord_req.expiry_ts:
                    next_armed.append(ord_req)
                continue
            sig = ord_req.sig
            raw_fill: float | None = None
            vg = False
            if sig.order_type == "MARKET_NEXT_OPEN":
                raw_fill = bar.open
            else:
                trig = sig.trigger_price
                inv = sig.invalidation_price
                if trig is None:
                    continue
                if sig.side == "LONG":
                    if inv is not None and bar.low <= inv:
                        continue
                    if bar.high >= trig:
                        vg = bar.open > trig
                        raw_fill = max(bar.open, trig)
                else:
                    if inv is not None and bar.high >= inv:
                        continue
                    if bar.low <= trig:
                        vg = bar.open < trig
                        raw_fill = min(bar.open, trig)
            if raw_fill is None:
                if bar.close_timestamp_ms < ord_req.expiry_ts:
                    next_armed.append(ord_req)
                continue

            if len(open_positions) >= profile.max_simultaneous_positions:
                rej["MAX_POSITIONS_REACHED"] += 1
                continue
            if ord_req.symbol in open_syms:
                rej["ALREADY_OPEN_SYMBOL"] += 1
                continue

            ct = contracts_map[ord_req.symbol]
            entry_px = (
                raw_fill * (1.0 + entry_slip_rate)
                if sig.side == "LONG"
                else raw_fill * (1.0 - entry_slip_rate)
            )
            try:
                stop_px = compute_initial_stop_price(
                    side=sig.side,
                    entry_price=entry_px,
                    tick_size=ct.tick_size,
                    stop_config=sig.stop_config,
                    atr_value=ord_req.atr_val,
                    structural_level=sig.structural_stop_level,
                    explicit_stop_price=sig.explicit_stop_price,
                )
                tp_px = (
                    compute_r_target_price(
                        side=sig.side,
                        entry_price=entry_px,
                        initial_stop_price=stop_px,
                        r_multiple=ord_req.exit_cfg.target_r_multiple,
                        tick_size=ct.tick_size,
                    )
                    if ord_req.exit_cfg.target_r_multiple is not None
                    else None
                )
                part_px = (
                    compute_r_target_price(
                        side=sig.side,
                        entry_price=entry_px,
                        initial_stop_price=stop_px,
                        r_multiple=ord_req.exit_cfg.partial_exit_r_multiple,
                        tick_size=ct.tick_size,
                    )
                    if ord_req.exit_cfg.partial_exit_r_multiple is not None
                    else None
                )
            except ValueError:
                rej["INVALID_STOP_LEVEL"] += 1
                continue

            cur_eq = cash + sum(
                p.margin_usdt
                + (
                    ((bar_map[p.symbol].mark_open or bar_map[p.symbol].open) - p.entry_price)
                    if p.side == "LONG"
                    else (p.entry_price - (bar_map[p.symbol].mark_open or bar_map[p.symbol].open))
                )
                * p.open_qty
                if p.symbol in bar_map
                else p.margin_usdt
                for p in open_positions
            )
            sizing = size_position(
                side=sig.side,
                entry_price=entry_px,
                stop_price=stop_px,
                equity_usdt=max(0.0, cur_eq),
                available_margin_usdt=max(0.0, cash),
                open_positions_count=len(open_positions),
                current_open_risk_usdt=sum(p.risk_usdt for p in open_positions),
                profile=profile,
                contract=ct,
                cost_config=costs,
                entry_is_maker=entry_is_maker,
            )
            if not sizing.approved:
                rej[sizing.rejection_reason or "REJECTED"] += 1
                continue
            efee = abs(entry_px * sizing.qty) * entry_fee_rate
            if cash < sizing.required_margin_usdt + efee:
                rej["NO_AVAILABLE_MARGIN"] += 1
                continue
            cash -= sizing.required_margin_usdt + efee
            pos = _EnsPos(
                strategy_name=ord_req.strategy_name,
                symbol=ord_req.symbol,
                timeframe=ord_req.timeframe,
                side=sig.side,
                exit_cfg=ord_req.exit_cfg,
                entry_ts=bar.timestamp_ms if vg else (bar.timestamp_ms + 1),
                entry_price=entry_px,
                open_qty=sizing.qty,
                margin_usdt=sizing.required_margin_usdt,
                stop_price=stop_px,
                partial_px=part_px,
                target_px=tp_px,
                liq_px=sizing.liquidation_price,
                entry_fee=efee,
                initial_risk_usdt=sizing.estimated_risk_usdt,
                risk_usdt=sizing.estimated_risk_usdt,
                intrabar_entry_ts=(
                    bar.timestamp_ms if (sig.order_type == "STOP_ENTRY" and not vg) else -1
                ),
            )
            open_positions.append(pos)
            new_pos_list.append(pos)
            open_syms.add(ord_req.symbol)

        armed_orders = next_armed

        still: list[_EnsPos] = []
        for pos in open_positions:
            bar = bar_map.get(pos.symbol)
            if bar is None:
                still.append(pos)
                continue
            ct = contracts_map[pos.symbol]
            intrabar = pos in new_pos_list and pos.intrabar_entry_ts == bar.timestamp_ms
            m_low = bar.mark_low if bar.mark_low is not None else bar.low
            m_high = bar.mark_high if bar.mark_high is not None else bar.high
            m_open = bar.mark_open if bar.mark_open is not None else bar.open

            if pos.side == "LONG":
                liq_hit = m_low <= pos.liq_px and (
                    (not intrabar and m_open <= pos.liq_px)
                    or pos.stop_price <= pos.liq_px
                    or bar.low > pos.stop_price
                )
                stop_hit = bar.low <= pos.stop_price
                tp_hit = pos.target_px is not None and bar.high >= pos.target_px
                part_hit = (
                    not pos.partial_done
                    and pos.partial_px is not None
                    and bar.high >= pos.partial_px
                )
            else:
                liq_hit = m_high >= pos.liq_px and (
                    (not intrabar and m_open >= pos.liq_px)
                    or pos.stop_price >= pos.liq_px
                    or bar.high < pos.stop_price
                )
                stop_hit = bar.high >= pos.stop_price
                tp_hit = pos.target_px is not None and bar.low <= pos.target_px
                part_hit = (
                    not pos.partial_done
                    and pos.partial_px is not None
                    and bar.low <= pos.partial_px
                )

            if liq_hit:
                _close_leg(pos, pos.open_qty, pos.liq_px, bar.close_timestamp_ms, is_liq=True)
                continue
            if stop_hit:
                if pos.side == "LONG":
                    vg = (not intrabar) and (bar.open < pos.stop_price)
                    rpx = min(bar.open, pos.stop_price) if vg else pos.stop_price
                else:
                    vg = (not intrabar) and (bar.open > pos.stop_price)
                    rpx = max(bar.open, pos.stop_price) if vg else pos.stop_price
                _close_leg(pos, pos.open_qty, rpx, bar.close_timestamp_ms)
                continue

            if part_hit and pos.partial_px is not None:
                pqty = floor_qty_to_lot(
                    pos.open_qty * pos.exit_cfg.partial_exit_fraction, ct.lot_size
                )
                rqty = round(pos.open_qty - pqty, 12)
                if pqty >= ct.min_qty and rqty >= ct.min_qty:
                    if pos.side == "LONG":
                        vg = (not intrabar) and (bar.open > pos.partial_px)
                        rpx = max(bar.open, pos.partial_px) if vg else pos.partial_px
                    else:
                        vg = (not intrabar) and (bar.open < pos.partial_px)
                        rpx = min(bar.open, pos.partial_px) if vg else pos.partial_px
                    _close_leg(pos, pqty, rpx, bar.close_timestamp_ms)
                    pos.partial_done = True
                    if pos.exit_cfg.move_stop_to_breakeven_on_partial:
                        mode_r = "up" if pos.side == "LONG" else "down"
                        be = round_price_to_tick(pos.entry_price, ct.tick_size, mode=mode_r)
                        pos.stop_price = (
                            max(pos.stop_price, be)
                            if pos.side == "LONG"
                            else min(pos.stop_price, be)
                        )
                    pos.risk_usdt = abs(pos.entry_price - pos.stop_price) * pos.open_qty

            if tp_hit and pos.target_px is not None and pos.open_qty > 0.0:
                if pos.side == "LONG":
                    vg = (not intrabar) and (bar.open > pos.target_px)
                    rpx = max(bar.open, pos.target_px) if vg else pos.target_px
                else:
                    vg = (not intrabar) and (bar.open < pos.target_px)
                    rpx = min(bar.open, pos.target_px) if vg else pos.target_px
                _close_leg(pos, pos.open_qty, rpx, bar.close_timestamp_ms)
                continue

            if pos.exit_cfg.trailing_atr_multiplier is not None and pos.open_qty > 0.0:
                native_close_info = native_bars_close_map.get(
                    (pos.symbol, pos.timeframe), {}
                ).get(bar.close_timestamp_ms)
                if native_close_info is not None:
                    ref_close, a_val = native_close_info
                    upd = update_trailing_stop_price(
                        side=pos.side,
                        current_stop_price=pos.stop_price,
                        reference_close=ref_close,
                        atr_value=a_val,
                        trailing_atr_multiplier=pos.exit_cfg.trailing_atr_multiplier,
                        tick_size=ct.tick_size,
                    )
                    if (pos.side == "LONG" and upd > pos.stop_price) or (
                        pos.side == "SHORT" and upd < pos.stop_price
                    ):
                        pos.stop_price = upd
                        pos.trailing_on = True
            still.append(pos)
        open_positions = still

        mtm_eq = cash + sum(
            p.margin_usdt
            + (
                ((bar_map[p.symbol].mark_close or bar_map[p.symbol].close) - p.entry_price)
                if p.side == "LONG"
                else (p.entry_price - (bar_map[p.symbol].mark_close or bar_map[p.symbol].close))
            )
            * p.open_qty
            if p.symbol in bar_map
            else p.margin_usdt
            for p in open_positions
        )
        if mtm_eq > peak_eq:
            peak_eq = mtm_eq
        elif peak_eq > 0.0:
            max_dd_pct = max(max_dd_pct, 100.0 * (peak_eq - mtm_eq) / peak_eq)

    cap = profile.capital_usdt
    nt = len(closed_trades)
    pnls = [t.net_pnl for t in closed_trades]
    rs = [t.r_mult for t in closed_trades]
    wins = sum(1 for v in pnls if v > 0.0)
    net = sum(pnls)
    st01 = sum(t.st01 for t in closed_trades)
    st03 = sum(t.st03 for t in closed_trades)

    long_net = sum(t.net_pnl for t in closed_trades if t.side == "LONG")
    short_net = sum(t.net_pnl for t in closed_trades if t.side == "SHORT")
    long_cnt = sum(1 for t in closed_trades if t.side == "LONG")
    short_cnt = sum(1 for t in closed_trades if t.side == "SHORT")

    return {
        "metrics": {
            "trades_closed": nt,
            "trades_per_month": round(nt / window_months, 2) if window_months > 0 else 0.0,
            "insufficient_evidence": nt < 30,
            "win_rate_pct": round(100.0 * wins / nt, 2) if nt else 0.0,
            "net_return_usdt": round(net, 4),
            "net_return_pct": round(100.0 * net / cap, 2),
            "profit_factor": _calc_pf(pnls),
            "expectancy_r": round(sum(rs) / nt, 4) if nt else 0.0,
            "max_drawdown_pct": round(max_dd_pct, 2),
            "liquidations": liqs,
            "stress_001_net_usdt": round(st01, 4),
            "stress_001_net_pct": round(100.0 * st01 / cap, 2),
            "stress_003_net_usdt": round(st03, 4),
            "stress_003_net_pct": round(100.0 * st03 / cap, 2),
            "long_trades": long_cnt,
            "short_trades": short_cnt,
            "long_net_usdt": round(long_net, 4),
            "short_net_usdt": round(short_net, 4),
            "rej_maxP": rej.get("MAX_POSITIONS_REACHED", 0),
            "rej_minQ": rej.get("BELOW_MIN_QTY", 0),
            "rej_minN": rej.get("BELOW_MIN_NOTIONAL", 0),
            "rej_liqS": rej.get("STOP_BEYOND_LIQUIDATION", 0),
            "rej_noM": rej.get("NO_AVAILABLE_MARGIN", 0),
            "rej_maxRisk": rej.get("MAX_TOTAL_RISK_REACHED", 0),
        },
        "closed_trades": closed_trades,
    }


def _pearson(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    n = len(xs)
    if n < 2 or n != len(ys):
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((a - mx) * (b - my) for a, b in zip(xs, ys, strict=True))
    dx = math.sqrt(sum((a - mx) ** 2 for a in xs))
    dy = math.sqrt(sum((b - my) ** 2 for b in ys))
    if dx <= 1e-12 or dy <= 1e-12:
        return None
    return round(num / (dx * dy), 4)


def build_return_correlation_matrices(
    trades_by_strategy: dict[str, Sequence[ClosedTradeRecord]],
    *,
    capital_usdt: float,
    start_ms: int,
    end_ms: int,
) -> tuple[dict[str, dict[str, float | None]], dict[str, dict[str, float | None]]]:
    """Calcula matrizes de correlação de Pearson dos retornos diários e semanais."""
    names = list(trades_by_strategy.keys())
    day_keys: list[str] = []
    week_keys_set: set[str] = set()
    cur = start_ms
    while cur < end_ms:
        dt = datetime.fromtimestamp(cur / 1000.0, tz=UTC)
        day_keys.append(dt.strftime("%Y-%m-%d"))
        iso = dt.isocalendar()
        week_keys_set.add(f"{iso.year}-W{iso.week:02d}")
        cur += 86_400_000
    week_keys = sorted(week_keys_set)

    daily_ret: dict[str, list[float]] = {}
    weekly_ret: dict[str, list[float]] = {}
    for name in names:
        d_map: dict[str, float] = defaultdict(float)
        w_map: dict[str, float] = defaultdict(float)
        for tr in trades_by_strategy[name]:
            dt = datetime.fromtimestamp(tr.exit_ts / 1000.0, tz=UTC)
            d_map[dt.strftime("%Y-%m-%d")] += tr.net_pnl / capital_usdt
            iso = dt.isocalendar()
            w_map[f"{iso.year}-W{iso.week:02d}"] += tr.net_pnl / capital_usdt
        daily_ret[name] = [d_map[k] for k in day_keys]
        weekly_ret[name] = [w_map[k] for k in week_keys]

    corr_daily: dict[str, dict[str, float | None]] = {}
    corr_weekly: dict[str, dict[str, float | None]] = {}
    for a in names:
        corr_daily[a] = {b: 1.0 if a == b else _pearson(daily_ret[a], daily_ret[b]) for b in names}
        corr_weekly[a] = {
            b: 1.0 if a == b else _pearson(weekly_ret[a], weekly_ret[b]) for b in names
        }
    return corr_daily, corr_weekly


def _percentile(sorted_vals: Sequence[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    pos = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = pos - lo
    return sorted_vals[lo] + frac * (sorted_vals[hi] - sorted_vals[lo])


def run_monte_carlo_bootstrap(
    pnls_usdt: Sequence[float],
    *,
    capital_usdt: float,
    simulations: int = MC_SIMULATIONS,
    seed: int = MC_SEED,
) -> dict[str, Any]:
    """Bootstrap com reposição (N sims, seed fixa) sobre PnLs líquidos dos trades fechados."""
    n = len(pnls_usdt)
    if n == 0 or capital_usdt <= 0.0:
        return {
            "trades_count": n,
            "simulations": simulations,
            "seed": seed,
            "p50_ret_pct": 0.0,
            "p05_ret_pct": 0.0,
            "max_dd_p95_pct": 0.0,
            "prob_loss_pct": 0.0,
        }
    rng = random.Random(seed)
    final_rets: list[float] = []
    max_dds: list[float] = []
    losses = 0
    for _ in range(simulations):
        sample = rng.choices(pnls_usdt, k=n)
        eq = capital_usdt
        peak = eq
        mdd = 0.0
        for p in sample:
            eq = max(0.0, eq + p)
            if eq > peak:
                peak = eq
            elif peak > 0.0:
                mdd = max(mdd, 100.0 * (peak - eq) / peak)
        ret = 100.0 * (eq - capital_usdt) / capital_usdt
        final_rets.append(ret)
        max_dds.append(mdd)
        if ret < 0.0:
            losses += 1
    final_rets.sort()
    max_dds.sort()
    return {
        "trades_count": n,
        "simulations": simulations,
        "seed": seed,
        "p50_ret_pct": round(_percentile(final_rets, 50.0), 2),
        "p05_ret_pct": round(_percentile(final_rets, 5.0), 2),
        "max_dd_p95_pct": round(_percentile(max_dds, 95.0), 2),
        "prob_loss_pct": round(100.0 * losses / simulations, 2),
    }


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", encoding="utf-8", newline="") as fp:
        w = csv.DictWriter(fp, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def _write_corr_csv(path: Path, matrix: dict[str, dict[str, float | None]]) -> None:
    names = list(matrix.keys())
    with path.open("w", encoding="utf-8", newline="") as fp:
        w = csv.writer(fp)
        w.writerow(["strategy", *names])
        for a in names:
            w.writerow([a, *["" if matrix[a][b] is None else matrix[a][b] for b in names]])


def run_batch19_study(*, cache_dir: Path, output_dir: Path) -> dict[str, Any]:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    output_dir.mkdir(parents=True, exist_ok=True)
    api = BitgetPublicClient(
        cache=MarketDataCache(cache_dir),
        http_get=_forbid_http,
        request_interval_seconds=0.0,
    )
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    specs_map = {s.name: s for s in BATCH19_STRATEGIES}

    part_a_rows: list[dict[str, Any]] = []
    part_b_ens_rows: list[dict[str, Any]] = []
    part_b_attr_rows: list[dict[str, Any]] = []
    part_c_mc_rows: list[dict[str, Any]] = []
    corr_summary: dict[str, Any] = {}
    symbols_by_window: dict[str, int] = {}

    cache_candles_dir = cache_dir / "candles"
    all_symbols = sorted(p.name for p in cache_candles_dir.iterdir() if p.is_dir())
    for win in BATCH13_WINDOWS:
        wid = win.window_id
        window_months = (win.end_ms - win.start_ms) / (30.4375 * 86_400_000)
        bundles: dict[str, dict[str, Any]] = {}
        for sym in all_symbols:
            if sym not in contracts:
                continue
            sym_dir = cache_candles_dir / sym
            req_30 = sym_dir / f"{sym}_30m_market_{win.start_ms}_{win.end_ms}.json"
            req_1h = sym_dir / f"{sym}_1H_market_{win.start_ms}_{win.end_ms}.json"
            if not req_30.exists() or not req_1h.exists():
                continue
            b = _load_symbol_bundle(api, sym, win.start_ms, win.end_ms)
            if b["series"]["30m"] and b["series"]["2H"]:
                bundles[sym] = b
        symbols_by_window[wid] = len(bundles)
        print(f"[Lote 19 {wid}] symbols={len(bundles)} months={window_months:.2f}", flush=True)

        # Pré-gera sinais nativos e mapas de fechamento nativo por (symbol, tf)
        native_close_map: dict[tuple[str, str], dict[int, tuple[float, float]]] = {}
        for sym, b in bundles.items():
            for tf in ("30m", "2H", "4H", "6H", "12H"):
                brs = b["series"][tf]
                av = b["atrs"][tf]
                native_close_map[(sym, tf)] = {
                    br.close_timestamp_ms: (br.close, av[i])
                    for i, br in enumerate(brs)
                    if math.isfinite(av[i]) and av[i] > 0.0
                }

        armed_native_by_strat: dict[str, list[_EnsArmed]] = {}
        armed_atr_by_strat: dict[tuple[str, float], list[_EnsArmed]] = {}

        for spec in BATCH19_STRATEGIES:
            exit_cfg = spec.exit_mode.to_exit_config(spec.timeframe)
            lookback = BARS_PER_24H[spec.timeframe]
            tf_ms = TF_MS[spec.timeframe]
            ev_native: list[_EnsArmed] = []
            ev_atrs: dict[float, list[_EnsArmed]] = {m: [] for m in ATR_MULTIPLIERS}

            for sym, b in sorted(bundles.items()):
                brs = b["series"][spec.timeframe]
                av = b["atrs"][spec.timeframe]
                pq = b["qvols"][spec.timeframe]
                if len(brs) < 30:
                    continue
                raw_e, _ = generate_strategy_signals(
                    strategy_id=spec.strategy_id,
                    bars=brs,
                    side_mode=spec.side_mode,
                    stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                    exit_config=ExitManagementConfig(
                        target_r_multiple=2.0, allow_signal_exit=False
                    ),
                )
                filt_e = apply_causal_filter(raw_e, brs, b["macro_4h"], spec.filter_mode)
                for sig in filt_e:
                    si = sig.signal_bar_index
                    if not (0 <= si < len(brs) - 1):
                        continue
                    a_val = av[si]
                    if not math.isfinite(a_val) or a_val <= 0.0:
                        continue
                    score = pq[si + 1] - pq[max(0, si - lookback + 1)]
                    arm_ts = brs[si].close_timestamp_ms
                    eb = 1 if sig.order_type == "MARKET_NEXT_OPEN" else sig.expiry_bars
                    exp_ts = arm_ts + eb * tf_ms
                    ev_native.append(
                        _EnsArmed(
                            spec.name, sym, sig, exit_cfg, spec.timeframe, arm_ts, exp_ts,
                            a_val, score,
                        )
                    )
                    for m in ATR_MULTIPLIERS:
                        ev_atrs[m].append(
                            _EnsArmed(
                                spec.name,
                                sym,
                                override_signal_atr_stop(sig, m),
                                exit_cfg,
                                spec.timeframe,
                                arm_ts,
                                exp_ts,
                                a_val,
                                score,
                            )
                        )
            armed_native_by_strat[spec.name] = ev_native
            for m in ATR_MULTIPLIERS:
                armed_atr_by_strat[(spec.name, m)] = ev_atrs[m]

        # ---- PARTE A: Sensibilidade Stop ATR(14) (1.5x, 2.0x, 2.5x) + native_explicit ----
        native_trades_ref50: dict[str, list[ClosedTradeRecord]] = {}
        for spec in BATCH19_STRATEGIES:
            exec_bars = {sym: (contracts[sym], bundles[sym]["series"][spec.timeframe])
                         for sym in sorted(bundles)}
            stop_variants: list[tuple[str, list[_EnsArmed]]] = [
                (f"atr_{m:.1f}x", armed_atr_by_strat[(spec.name, m)]) for m in ATR_MULTIPLIERS
            ]
            if spec.is_candle_native_explicit:
                stop_variants.append(("native_explicit", armed_native_by_strat[spec.name]))
            for stop_label, evs in stop_variants:
                for prof in _PROFILES:
                    res = simulate_multi_tf_portfolio(
                        exec_bars_by_sym=exec_bars,
                        exec_timeframe=spec.timeframe,
                        armed_events=evs,
                        native_bars_close_map=native_close_map,
                        profile=prof,
                        exec_mode="taker_taker",
                        window_months=window_months,
                    )
                    m_row = {
                        "window_id": wid,
                        "symbols_count": len(bundles),
                        "strategy_name": spec.name,
                        "timeframe": spec.timeframe,
                        "side_mode": spec.side_mode,
                        "stop_variant": stop_label,
                        "is_native_stop": (
                            stop_label == "native_explicit"
                            if spec.is_candle_native_explicit
                            else stop_label == "atr_2.0x"
                        ),
                        "profile_id": prof.id,
                        **res["metrics"],
                    }
                    part_a_rows.append(m_row)

                    # Coleta trades nativos para correlação (ref_50_5x)
                    if prof.id == "reference_50_5x" and m_row["is_native_stop"]:
                        native_trades_ref50[spec.name] = res["closed_trades"]

                    # Parte C — Monte Carlo para ATR 2.0x (baseline pedido) e native_explicit
                    if stop_label == "atr_2.0x" or (
                        spec.is_candle_native_explicit and stop_label == "native_explicit"
                    ):
                        mc = run_monte_carlo_bootstrap(
                            [t.net_pnl for t in res["closed_trades"]],
                            capital_usdt=prof.capital_usdt,
                        )
                        part_c_mc_rows.append(
                            {
                                "window_id": wid,
                                "subject_type": "strategy",
                                "subject_name": spec.name,
                                "stop_variant": stop_label,
                                "profile_id": prof.id,
                                "actual_ret_pct": res["metrics"]["net_return_pct"],
                                "actual_max_dd_pct": res["metrics"]["max_drawdown_pct"],
                                **mc,
                            }
                        )

        # ---- PARTE B: Correlação (diária & semanal) ----
        c_daily, c_weekly = build_return_correlation_matrices(
            native_trades_ref50,
            capital_usdt=50.0,
            start_ms=win.start_ms,
            end_ms=win.end_ms,
        )
        tag = "W1" if wid.startswith("W1") else "W2"
        _write_corr_csv(output_dir / f"part_b_corr_daily_{tag}.csv", c_daily)
        _write_corr_csv(output_dir / f"part_b_corr_weekly_{tag}.csv", c_weekly)
        corr_summary[wid] = {"daily": c_daily, "weekly": c_weekly}

        # ---- PARTE B: 3 Ensembles Causais (2 slots, 5x, volume_24h, taker_taker) ----
        exec_30m = {sym: (contracts[sym], bundles[sym]["series"]["30m"]) for sym in sorted(bundles)}
        for ens_id, members in BATCH19_ENSEMBLES.items():
            combined_evs: list[_EnsArmed] = []
            for mname in members:
                combined_evs.extend(armed_native_by_strat[mname])
            for prof in _PROFILES:
                res = simulate_multi_tf_portfolio(
                    exec_bars_by_sym=exec_30m,
                    exec_timeframe="30m",
                    armed_events=combined_evs,
                    native_bars_close_map=native_close_map,
                    profile=prof,
                    exec_mode="taker_taker",
                    window_months=window_months,
                )
                part_b_ens_rows.append(
                    {
                        "window_id": wid,
                        "symbols_count": len(bundles),
                        "ensemble_id": ens_id,
                        "members_count": len(members),
                        "profile_id": prof.id,
                        **res["metrics"],
                    }
                )
                # Atribuição por estratégia
                tot_tr = len(res["closed_trades"])
                tot_abs = sum(abs(t.net_pnl) for t in res["closed_trades"])
                for mname in members:
                    sub = [t for t in res["closed_trades"] if t.strategy_name == mname]
                    spnl = sum(t.net_pnl for t in sub)
                    sabs = sum(abs(t.net_pnl) for t in sub)
                    part_b_attr_rows.append(
                        {
                            "window_id": wid,
                            "ensemble_id": ens_id,
                            "profile_id": prof.id,
                            "strategy_name": mname,
                            "timeframe": specs_map[mname].timeframe,
                            "trades": len(sub),
                            "trade_share_pct": round(100.0 * len(sub) / tot_tr, 2)
                            if tot_tr
                            else 0.0,
                            "net_pnl_usdt": round(spnl, 4),
                            "abs_pnl_share_pct": round(100.0 * sabs / tot_abs, 2)
                            if tot_abs
                            else 0.0,
                            "win_rate_pct": round(
                                100.0 * sum(1 for t in sub if t.net_pnl > 0) / len(sub), 2
                            )
                            if sub
                            else 0.0,
                        }
                    )

                # Parte C — Monte Carlo dos Ensembles
                mc = run_monte_carlo_bootstrap(
                    [t.net_pnl for t in res["closed_trades"]],
                    capital_usdt=prof.capital_usdt,
                )
                part_c_mc_rows.append(
                    {
                        "window_id": wid,
                        "subject_type": "ensemble",
                        "subject_name": ens_id,
                        "stop_variant": "native_production",
                        "profile_id": prof.id,
                        "actual_ret_pct": res["metrics"]["net_return_pct"],
                        "actual_max_dd_pct": res["metrics"]["max_drawdown_pct"],
                        **mc,
                    }
                )

    _write_csv(output_dir / "part_a_atr_sensitivity.csv", part_a_rows)
    _write_csv(output_dir / "part_b_ensembles.csv", part_b_ens_rows)
    _write_csv(output_dir / "part_b_ensemble_attribution.csv", part_b_attr_rows)
    _write_csv(output_dir / "part_c_monte_carlo.csv", part_c_mc_rows)

    git_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    manifest = {
        "batch": "lote_empirico_19_ensemble_robustez",
        "git_commit_sha": git_sha,
        "generated_at_utc": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_trading_enabled": False,
        "bitget_api_calls": 0,
        "holdout_unlocked": False,
        "exec_mode": "taker_taker",
        "leverage": 5.0,
        "max_simultaneous_positions": 2,
        "tie_breaker": "volume_24h",
        "atr_multipliers": list(ATR_MULTIPLIERS),
        "mc_simulations": MC_SIMULATIONS,
        "mc_seed": MC_SEED,
        "symbols_by_window": symbols_by_window,
        "strategies": [s.name for s in BATCH19_STRATEGIES],
        "ensembles": {k: list(v) for k, v in BATCH19_ENSEMBLES.items()},
        "counts": {
            "part_a_rows": len(part_a_rows),
            "part_b_ensemble_rows": len(part_b_ens_rows),
            "part_b_attribution_rows": len(part_b_attr_rows),
            "part_c_mc_rows": len(part_c_mc_rows),
        },
        "caveats": [
            "offline_cache_only: zero chamadas HTTP à Bitget; 100% cache local do Lote 13.",
            "candle_native_explicit_stop: C05/C34/C51/C35/C43 usam stop explícito nativo em "
            "produção; na Parte A o stop foi substituído por ATR(14)*m para sensibilidade real e "
            "também reportado como native_explicit.",
            "mixed_tf_execution_grid: ensembles multi-TF executam na grade fechada de 30m com "
            "arm_ts = close_timestamp_ms da barra nativa e trailing atualizado apenas no "
            "fechamento da barra nativa.",
            "availability_2024: INITUSDT, HOMEUSDT e SKYAIUSDT ausentes em W2_2024 (zero "
            "imputação).",
        ],
        "correlation_matrices": corr_summary,
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    _write_readme(
        output_dir / "README.md",
        manifest=manifest,
        part_a=part_a_rows,
        part_b_ens=part_b_ens_rows,
        part_c_mc=part_c_mc_rows,
    )
    return manifest


def _write_readme(
    path: Path,
    *,
    manifest: dict[str, Any],
    part_a: list[dict[str, Any]],
    part_b_ens: list[dict[str, Any]],
    part_c_mc: list[dict[str, Any]],
) -> None:
    lines = [
        "# Lote Empírico 19 — Sensibilidade Stop ATR(14), Correlação, Ensembles & Monte Carlo",
        "",
        f"- **Gerado em (UTC):** `{manifest['generated_at_utc']}` | **Commit:** "
        f"`{manifest['git_commit_sha'][:7]}`",
        "- **Travas:** `LIVE_TRADING_ENABLED = False`, `bitget_api_calls = 0`, "
        "`holdout_unlocked = false`.",
        "- **Configuração:** `taker_taker`, `5x`, `2` slots globais, `tie_breaker=\"volume_24h\"`.",
        f"- **Cobertura:** `{manifest['symbols_by_window']}`.",
        "",
        "## Parte A — Sensibilidade Stop ATR(14) (`reference_50_5x`)",
        "",
        "| Janela | Estrat. | Stop | Tr | WR% | Ret% | PF | E[R] | DD% | St03% | Liq |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in part_a:
        if r["profile_id"] != "reference_50_5x":
            continue
        lines.append(
            f"| `{r['window_id'][:2]}` | `{r['strategy_name']}` | `{r['stop_variant']}` | "
            f"{r['trades_closed']}{'*' if r['insufficient_evidence'] else ''} | "
            f"{r['win_rate_pct']}% | {r['net_return_pct']}% | {r['profit_factor']} | "
            f"{r['expectancy_r']} | {r['max_drawdown_pct']}% | {r['stress_003_net_pct']}% | "
            f"{r['liquidations']} |"
        )

    lines.extend(
        [
            "",
            "## Parte B — Ensembles Causais (2 slots, `5x`, `volume_24h`, `taker_taker`)",
            "",
            "| Janela | Perfil | Ensemble | Tr (tr/mês) | WR% | Ret% | PF | E[R] | DD% | St03% | "
            "L/S PnL | Liq |",
            "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|---:|",
        ]
    )
    for r in part_b_ens:
        lines.append(
            f"| `{r['window_id'][:2]}` | `{r['profile_id']}` | `{r['ensemble_id']}` | "
            f"{r['trades_closed']} ({r['trades_per_month']}) | {r['win_rate_pct']}% | "
            f"{r['net_return_pct']}% | {r['profit_factor']} | {r['expectancy_r']} | "
            f"{r['max_drawdown_pct']}% | {r['stress_003_net_pct']}% | "
            f"{r['long_net_usdt']:+.2f}/{r['short_net_usdt']:+.2f} | {r['liquidations']} |"
        )

    lines.extend(
        [
            "",
            "## Parte C — Monte Carlo (`1.000` bootstrap sims, seed `20261230`, `reference_50_5x`)",
            "",
            "| Janela | Tipo | Nome | Stop | Tr | Atual% | p50% | p05% | DD p95% | P(loss)% |",
            "|---|---|---|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for r in part_c_mc:
        if r["profile_id"] != "reference_50_5x":
            continue
        lines.append(
            f"| `{r['window_id'][:2]}` | `{r['subject_type']}` | `{r['subject_name']}` | "
            f"`{r['stop_variant']}` | {r['trades_count']} | {r['actual_ret_pct']}% | "
            f"{r['p50_ret_pct']}% | {r['p05_ret_pct']}% | {r['max_dd_p95_pct']}% | "
            f"{r['prob_loss_pct']}% |"
        )

    lines.extend(["", "## Ressalvas", ""])
    for c in manifest["caveats"]:
        lines.append(f"- {c}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
