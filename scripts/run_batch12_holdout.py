"""Fechamento do Lote Empírico 12 — Holdout Final de Uso Único (2026-10-12T23:55Z..2026-12-25).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; zero API keys; isolamento absoluto do bitget-ai-trader.
- Sem alterações nos 6 workflows de paper trading, painel unificado ou branches paper-state/*.
- Desbloqueio ÚNICO via `split.unlock_holdout_for_final_test()` (`holdout_unlock_count == 1`).
- Exclusivamente os 5 finalistas aprovados (parâmetros 100% congelados; zero recalibração):
  1. C34_LONG | 30m | fixed_3_5r
  2. C34_LONG | 15m | fixed_3_5r
  3. C51_SHORT | 30m | fixed_3_5r
  4. C35_SHORT | 30m | hybrid_p50_2_0r_be_trail
  5. S20_SHORT | 30m | hybrid_p50_2_0r_be_trail
- Funding real da Bitget + estresse conservador de 0,01% e 0,03%/8h.
- Lado a lado: `taker_taker` vs `maker_taker` realista (TODAS as saídas sempre taker).
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import AccountProfile, load_lab_config
from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.engine import EntrySignal, FundingEvent, OHLCVBar
from bitget_lab.metrics import resolve_git_commit_sha, split_dataset_chronologically
from bitget_lab.research.batch2_multiregime import apply_macro_regime_filter
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch5_maker_taker import _collect_ltf_symbol
from bitget_lab.research.batch6_new_templates import SPLIT_CONFIG_60_20_20
from bitget_lab.research.batch11_exits import (
    MAKER_FEE,
    TAKER_FEE,
    TAKER_ONE_WAY_SLIP_RATE,
    ExecMode,
    ExitModeSpec,
    _compute_atr_filled,
    _funding_events_count,
    _taker_cost_model,
    iso_utc,
    write_csv,
)
from bitget_lab.research.batch12_ltf_scan import (
    BATCH12_CAVEATS,
    BATCH12_EXEC_MODES,
    BATCH12_SYMBOLS,
)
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
from bitget_lab.strategies import generate_strategy_signals

_BARS_PER_24H: dict[str, int] = {"15m": 96, "30m": 48, "1H": 24, "2H": 12}
_EIGHT_HOURS_MS = 8 * 3_600_000


@dataclass(frozen=True)
class FinalistSpec:
    """Especificação congelada de um dos 5 finalistas do Lote 12."""

    finalist_id: str
    arm_id: str
    strategy_id: str
    side: Literal["LONG", "SHORT"]
    timeframe: Literal["15m", "30m"]
    exit_mode: ExitModeSpec


_FIXED_3_5R = ExitModeSpec(
    "fixed_3_5r", "2_extended_r", "Alvo estendido 3.5R", target_r_multiple=3.5
)
_HYB_2_0R = ExitModeSpec(
    "hybrid_p50_2_0r_be_trail",
    "4_hybrid",
    "Híbrido 50% 2.0R + BE + Trail 2.0x",
    target_r_multiple=None,
    partial_exit_r_multiple=2.0,
    partial_exit_fraction=0.5,
    move_stop_to_breakeven_on_partial=True,
    trailing_atr_multiplier=2.0,
)

BATCH12_FINALISTS: tuple[FinalistSpec, ...] = (
    FinalistSpec("C34_LONG|30m|fixed_3_5r", "C34_LONG", "C34", "LONG", "30m", _FIXED_3_5R),
    FinalistSpec("C34_LONG|15m|fixed_3_5r", "C34_LONG", "C34", "LONG", "15m", _FIXED_3_5R),
    FinalistSpec("C51_SHORT|30m|fixed_3_5r", "C51_SHORT", "C51", "SHORT", "30m", _FIXED_3_5R),
    FinalistSpec(
        "C35_SHORT|30m|hybrid_p50_2_0r_be_trail",
        "C35_SHORT",
        "C35",
        "SHORT",
        "30m",
        _HYB_2_0R,
    ),
    FinalistSpec(
        "S20_SHORT|30m|hybrid_p50_2_0r_be_trail",
        "S20_SHORT",
        "S20",
        "SHORT",
        "30m",
        _HYB_2_0R,
    ),
)


def _ms(date_str: str) -> int:
    return int(datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=UTC).timestamp() * 1000)


def _calc_pf(vals: Sequence[float]) -> float | None:
    w = sum(v for v in vals if v > 0.0)
    lo = abs(sum(v for v in vals if v < 0.0))
    return round(w / lo, 4) if lo > 0.0 else None


def _apply_real_funding_for_leg(
    *,
    funding_events: Sequence[FundingEvent],
    entry_ts: int,
    exit_ts: int,
    side: Literal["LONG", "SHORT"],
    qty: float,
    ref_px: float,
) -> tuple[float, int]:
    """Calcula PnL de funding real (Bitget) no intervalo (entry_ts, exit_ts]."""
    pnl = 0.0
    cnt = 0
    for fev in funding_events:
        if entry_ts < fev.timestamp_ms <= exit_ts:
            signed_rate = -fev.rate if side == "LONG" else fev.rate
            pnl += qty * ref_px * signed_rate
            cnt += 1
    return pnl, cnt


@dataclass
class _ArmedOrd:
    symbol: str
    sig: EntrySignal
    armed_bar: int
    expiry_bar: int
    atr_val: float
    score: float


@dataclass
class _OpenPos:
    symbol: str
    side: Literal["LONG", "SHORT"]
    entry_bar_idx: int
    entry_ts: int
    entry_price: float
    initial_qty: float
    open_qty: float
    margin_usdt: float
    stop_price: float
    partial_px: float | None
    target_px: float | None
    liq_px: float
    entry_fee: float
    exit_fees: float = 0.0
    slip_usdt: float = 0.0
    initial_risk_usdt: float = 0.0
    risk_usdt: float = 0.0
    realized_leg_net: float = 0.0
    real_funding_usdt: float = 0.0
    real_funding_events: int = 0
    partial_done: bool = False
    trailing_on: bool = False
    intrabar_entry_bar: int = -1
    legs_info: list[tuple[int, float, float]] = field(default_factory=list)


def simulate_holdout_single_symbol(
    *,
    contract: ContractSpec,
    bars: Sequence[OHLCVBar],
    atr14: Sequence[float],
    entries: Sequence[EntrySignal],
    exit_mode: ExitModeSpec,
    timeframe: str,
    funding_events: Sequence[FundingEvent],
    exec_mode: ExecMode,
    risk_unit_usdt: float = 100.0,
    leverage: float = 5.0,
) -> dict[str, Any]:
    """Simulação causal de 1 ativo no holdout com funding real (agregado 20 moedas)."""
    exit_cfg = exit_mode.to_exit_config(timeframe)
    entry_is_maker = exec_mode == "maker_taker"
    entry_fee_rate = MAKER_FEE if entry_is_maker else TAKER_FEE
    entry_slip_rate = 0.0 if entry_is_maker else TAKER_ONE_WAY_SLIP_RATE

    n = len(bars)
    by_bar: dict[int, list[EntrySignal]] = {}
    for sig in entries:
        if 0 <= sig.signal_bar_index < n - 1:
            by_bar.setdefault(sig.signal_bar_index, []).append(sig)

    armed: list[_ArmedOrd] = []
    pos: _OpenPos | None = None
    pnls: list[float] = []
    r_mults: list[float] = []
    st01s: list[float] = []
    st03s: list[float] = []
    tot_fund = 0.0
    tot_fund_ev = 0
    liqs = 0

    def _close_leg(
        p: _OpenPos, leg_qty: float, raw_px: float, exit_ts: int, is_liq: bool = False
    ) -> None:
        nonlocal tot_fund, tot_fund_ev, liqs
        if is_liq:
            exec_px = p.liq_px
            fee_u = leg_qty * exec_px * TAKER_FEE
            margin_share = (leg_qty / p.initial_qty) * p.margin_usdt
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
            margin_cap = (leg_qty / p.initial_qty) * p.margin_usdt
            net_exec = max(-margin_cap, gross - fee_u)
            p.slip_usdt += leg_qty * abs(exec_px - raw_px)

        ref_px = 0.5 * (p.entry_price + exec_px)
        f_pnl, f_cnt = _apply_real_funding_for_leg(
            funding_events=funding_events,
            entry_ts=p.entry_ts,
            exit_ts=exit_ts,
            side=p.side,
            qty=leg_qty,
            ref_px=ref_px,
        )
        p.exit_fees += fee_u
        p.realized_leg_net += net_exec
        p.real_funding_usdt += f_pnl
        p.real_funding_events += f_cnt
        tot_fund += f_pnl
        tot_fund_ev += f_cnt
        p.open_qty = max(0.0, round(p.open_qty - leg_qty, 12))
        p.legs_info.append((exit_ts, leg_qty * ref_px, net_exec))

        if p.open_qty <= 1e-12:
            total_net = p.realized_leg_net - p.entry_fee + p.real_funding_usdt
            st01 = -p.entry_fee
            st03 = -p.entry_fee
            for lts, rnot, lnet in p.legs_info:
                ec = _funding_events_count(p.entry_ts, lts)
                st01 += lnet - ec * rnot * 0.0001
                st03 += lnet - ec * rnot * 0.0003
            pnls.append(total_net)
            r_mults.append((total_net / p.initial_risk_usdt) if p.initial_risk_usdt > 0 else 0.0)
            st01s.append(st01)
            st03s.append(st03)

    for i in range(n):
        bar = bars[i]
        a_val = atr14[i]
        intrabar = False
        if pos is None and armed:
            nxt: list[_ArmedOrd] = []
            for ord_req in armed:
                if pos is not None:
                    break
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
                    if i < ord_req.expiry_bar:
                        nxt.append(ord_req)
                    continue
                entry_px = (
                    raw_fill * (1.0 + entry_slip_rate)
                    if sig.side == "LONG"
                    else raw_fill * (1.0 - entry_slip_rate)
                )
                try:
                    stop_px = compute_initial_stop_price(
                        side=sig.side,
                        entry_price=entry_px,
                        tick_size=contract.tick_size,
                        stop_config=sig.stop_config,
                        atr_value=a_val,
                        structural_level=sig.structural_stop_level,
                        explicit_stop_price=sig.explicit_stop_price,
                    )
                    tp_px = (
                        compute_r_target_price(
                            side=sig.side,
                            entry_price=entry_px,
                            initial_stop_price=stop_px,
                            r_multiple=exit_cfg.target_r_multiple,
                            tick_size=contract.tick_size,
                        )
                        if exit_cfg.target_r_multiple is not None
                        else None
                    )
                    part_px = (
                        compute_r_target_price(
                            side=sig.side,
                            entry_price=entry_px,
                            initial_stop_price=stop_px,
                            r_multiple=exit_cfg.partial_exit_r_multiple,
                            tick_size=contract.tick_size,
                        )
                        if exit_cfg.partial_exit_r_multiple is not None
                        else None
                    )
                except ValueError:
                    continue
                dist = abs(entry_px - stop_px)
                if dist <= 0.0:
                    continue
                qty = floor_qty_to_lot(risk_unit_usdt / dist, contract.lot_size)
                if qty < contract.min_qty:
                    continue
                enot = qty * entry_px
                mmr = contract.maintenance_margin_rate
                liq_px = (
                    entry_px * (1.0 - (1.0 / leverage) + mmr)
                    if sig.side == "LONG"
                    else entry_px * (1.0 + (1.0 / leverage) - mmr)
                )
                if (sig.side == "LONG" and stop_px <= liq_px) or (
                    sig.side == "SHORT" and stop_px >= liq_px
                ):
                    continue
                pos = _OpenPos(
                    symbol=contract.symbol,
                    side=sig.side,
                    entry_bar_idx=i,
                    entry_ts=bar.timestamp_ms if vg else (bar.timestamp_ms + 1),
                    entry_price=entry_px,
                    initial_qty=qty,
                    open_qty=qty,
                    margin_usdt=enot / leverage,
                    stop_price=stop_px,
                    partial_px=part_px,
                    target_px=tp_px,
                    liq_px=liq_px,
                    entry_fee=enot * entry_fee_rate,
                    initial_risk_usdt=dist * qty,
                    risk_usdt=dist * qty,
                    intrabar_entry_bar=i if (sig.order_type == "STOP_ENTRY" and not vg) else -1,
                )
                intrabar = pos.intrabar_entry_bar == i
            armed = nxt if pos is None else []
        elif pos is not None:
            armed = []

        if pos is not None:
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
                pos = None
            elif stop_hit:
                if pos.side == "LONG":
                    vg = (not intrabar) and (bar.open < pos.stop_price)
                    rpx = min(bar.open, pos.stop_price) if vg else pos.stop_price
                else:
                    vg = (not intrabar) and (bar.open > pos.stop_price)
                    rpx = max(bar.open, pos.stop_price) if vg else pos.stop_price
                _close_leg(pos, pos.open_qty, rpx, bar.close_timestamp_ms)
                pos = None
            else:
                if part_hit and pos.partial_px is not None:
                    pqty = floor_qty_to_lot(
                        pos.open_qty * exit_cfg.partial_exit_fraction, contract.lot_size
                    )
                    rqty = round(pos.open_qty - pqty, 12)
                    if pqty >= contract.min_qty and rqty >= contract.min_qty:
                        if pos.side == "LONG":
                            vg = (not intrabar) and (bar.open > pos.partial_px)
                            rpx = max(bar.open, pos.partial_px) if vg else pos.partial_px
                        else:
                            vg = (not intrabar) and (bar.open < pos.partial_px)
                            rpx = min(bar.open, pos.partial_px) if vg else pos.partial_px
                        _close_leg(pos, pqty, rpx, bar.close_timestamp_ms)
                        pos.partial_done = True
                        if exit_cfg.move_stop_to_breakeven_on_partial:
                            mode_r = "up" if pos.side == "LONG" else "down"
                            be = round_price_to_tick(
                                pos.entry_price, contract.tick_size, mode=mode_r
                            )
                            pos.stop_price = (
                                max(pos.stop_price, be)
                                if pos.side == "LONG"
                                else min(pos.stop_price, be)
                            )
                if tp_hit and pos.target_px is not None and pos.open_qty > 0.0:
                    if pos.side == "LONG":
                        vg = (not intrabar) and (bar.open > pos.target_px)
                        rpx = max(bar.open, pos.target_px) if vg else pos.target_px
                    else:
                        vg = (not intrabar) and (bar.open < pos.target_px)
                        rpx = min(bar.open, pos.target_px) if vg else pos.target_px
                    _close_leg(pos, pos.open_qty, rpx, bar.close_timestamp_ms)
                    pos = None
                elif exit_cfg.trailing_atr_multiplier is not None and pos.open_qty > 0.0:
                    upd = update_trailing_stop_price(
                        side=pos.side,
                        current_stop_price=pos.stop_price,
                        reference_close=bar.close,
                        atr_value=a_val,
                        trailing_atr_multiplier=exit_cfg.trailing_atr_multiplier,
                        tick_size=contract.tick_size,
                    )
                    if (pos.side == "LONG" and upd > pos.stop_price) or (
                        pos.side == "SHORT" and upd < pos.stop_price
                    ):
                        pos.stop_price = upd
                        pos.trailing_on = True

        if pos is None and i in by_bar:
            for sig in by_bar[i]:
                eb = 1 if sig.order_type == "MARKET_NEXT_OPEN" else sig.expiry_bars
                armed.append(_ArmedOrd(contract.symbol, sig, i, i + eb, a_val, 0.0))

    return {
        "pnls": pnls,
        "r_mults": r_mults,
        "st01s": st01s,
        "st03s": st03s,
        "real_funding_usdt": tot_fund,
        "real_funding_events": tot_fund_ev,
        "liquidations": liqs,
    }


def simulate_holdout_portfolio(
    *,
    assets_data: dict[str, tuple[ContractSpec, Sequence[OHLCVBar]]],
    signals_by_sym: dict[str, Sequence[EntrySignal]],
    funding_by_sym: dict[str, Sequence[FundingEvent]],
    atr_by_sym: dict[str, list[float]],
    qvol_by_sym: dict[str, list[float]],
    exit_mode: ExitModeSpec,
    timeframe: str,
    profile: AccountProfile,
    exec_mode: ExecMode,
    tie_breaker: Literal["volume_24h", "alphabetical"] = "volume_24h",
) -> dict[str, Any]:
    """Simulador causal de carteira multi-ativo (2 slots, 5x) com funding real da Bitget."""
    exit_cfg = exit_mode.to_exit_config(timeframe)
    costs = _taker_cost_model()
    lookback = _BARS_PER_24H.get(timeframe, 48)
    entry_is_maker = exec_mode == "maker_taker"
    entry_fee_rate = MAKER_FEE if entry_is_maker else TAKER_FEE
    entry_slip_rate = 0.0 if entry_is_maker else TAKER_ONE_WAY_SLIP_RATE

    bars_by_ts_sym: dict[int, dict[str, OHLCVBar]] = {}
    idx_by_ts_sym: dict[int, dict[str, int]] = {}
    contracts_map: dict[str, ContractSpec] = {}
    entries_by_arm_ts: dict[int, list[tuple[str, EntrySignal, int]]] = {}
    all_ts: set[int] = set()

    for sym in sorted(assets_data):
        ct, bars = assets_data[sym]
        contracts_map[sym] = ct
        for bi, b in enumerate(bars):
            all_ts.add(b.timestamp_ms)
            bars_by_ts_sym.setdefault(b.timestamp_ms, {})[sym] = b
            idx_by_ts_sym.setdefault(b.timestamp_ms, {})[sym] = bi
        for sig in signals_by_sym.get(sym, ()):
            if 0 <= sig.signal_bar_index < len(bars) - 1:
                ts_sig = bars[sig.signal_bar_index].timestamp_ms
                entries_by_arm_ts.setdefault(ts_sig, []).append((sym, sig, sig.signal_bar_index))

    cash = profile.capital_usdt
    peak_eq = cash
    max_dd_pct = 0.0
    armed_orders: list[_ArmedOrd] = []
    open_positions: list[_OpenPos] = []
    pnls: list[float] = []
    r_mults: list[float] = []
    st01s: list[float] = []
    st03s: list[float] = []
    rej: Counter[str] = Counter()
    tot_fund = 0.0
    tot_fund_ev = 0
    liqs = 0
    syms_traded: set[str] = set()
    bar_counter = 0

    def _close_leg(
        p: _OpenPos, leg_qty: float, raw_px: float, exit_ts: int, is_liq: bool = False
    ) -> None:
        nonlocal cash, tot_fund, tot_fund_ev, liqs
        if is_liq:
            exec_px = p.liq_px
            fee_u = leg_qty * exec_px * TAKER_FEE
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
            p.slip_usdt += leg_qty * abs(exec_px - raw_px)

        ref_px = 0.5 * (p.entry_price + exec_px)
        f_pnl, f_cnt = _apply_real_funding_for_leg(
            funding_events=funding_by_sym.get(p.symbol, ()),
            entry_ts=p.entry_ts,
            exit_ts=exit_ts,
            side=p.side,
            qty=leg_qty,
            ref_px=ref_px,
        )
        cash += margin_share + net_exec + f_pnl
        p.margin_usdt = max(0.0, p.margin_usdt - margin_share)
        p.open_qty = max(0.0, round(p.open_qty - leg_qty, 12))
        p.exit_fees += fee_u
        p.realized_leg_net += net_exec
        p.real_funding_usdt += f_pnl
        p.real_funding_events += f_cnt
        tot_fund += f_pnl
        tot_fund_ev += f_cnt
        p.legs_info.append((exit_ts, leg_qty * ref_px, net_exec))

        if p.open_qty <= 1e-12:
            total_net = p.realized_leg_net - p.entry_fee + p.real_funding_usdt
            st01 = -p.entry_fee
            st03 = -p.entry_fee
            for lts, rnot, lnet in p.legs_info:
                ec = _funding_events_count(p.entry_ts, lts)
                st01 += lnet - ec * rnot * 0.0001
                st03 += lnet - ec * rnot * 0.0003
            pnls.append(total_net)
            r_mults.append((total_net / p.initial_risk_usdt) if p.initial_risk_usdt > 0 else 0.0)
            st01s.append(st01)
            st03s.append(st03)

    for ts in sorted(all_ts):
        bar_map = bars_by_ts_sym.get(ts, {})
        idx_map = idx_by_ts_sym.get(ts, {})
        bar_counter += 1

        ordered = (
            sorted(armed_orders, key=lambda o: (o.armed_bar, o.symbol))
            if tie_breaker == "alphabetical"
            else sorted(armed_orders, key=lambda o: (o.armed_bar, -o.score, o.symbol))
        )
        next_armed: list[_ArmedOrd] = []
        open_syms = {p.symbol for p in open_positions}
        new_pos_bar: list[_OpenPos] = []

        for ord_req in ordered:
            bar = bar_map.get(ord_req.symbol)
            if bar is None:
                if bar_counter <= ord_req.expiry_bar:
                    next_armed.append(ord_req)
                continue
            cur_idx = idx_map[ord_req.symbol]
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
                if cur_idx < ord_req.expiry_bar:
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
                        r_multiple=exit_cfg.target_r_multiple,
                        tick_size=ct.tick_size,
                    )
                    if exit_cfg.target_r_multiple is not None
                    else None
                )
                part_px = (
                    compute_r_target_price(
                        side=sig.side,
                        entry_price=entry_px,
                        initial_stop_price=stop_px,
                        r_multiple=exit_cfg.partial_exit_r_multiple,
                        tick_size=ct.tick_size,
                    )
                    if exit_cfg.partial_exit_r_multiple is not None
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
            pos = _OpenPos(
                symbol=ord_req.symbol,
                side=sig.side,
                entry_bar_idx=cur_idx,
                entry_ts=bar.timestamp_ms if vg else (bar.timestamp_ms + 1),
                entry_price=entry_px,
                initial_qty=sizing.qty,
                open_qty=sizing.qty,
                margin_usdt=sizing.required_margin_usdt,
                stop_price=stop_px,
                partial_px=part_px,
                target_px=tp_px,
                liq_px=sizing.liquidation_price,
                entry_fee=efee,
                initial_risk_usdt=sizing.estimated_risk_usdt,
                risk_usdt=sizing.estimated_risk_usdt,
                intrabar_entry_bar=cur_idx if (sig.order_type == "STOP_ENTRY" and not vg) else -1,
            )
            open_positions.append(pos)
            new_pos_bar.append(pos)
            open_syms.add(ord_req.symbol)
            syms_traded.add(ord_req.symbol)

        armed_orders = next_armed

        still: list[_OpenPos] = []
        for pos in open_positions:
            bar = bar_map.get(pos.symbol)
            if bar is None:
                still.append(pos)
                continue
            cur_idx = idx_map[pos.symbol]
            ct = contracts_map[pos.symbol]
            a_val = atr_by_sym[pos.symbol][cur_idx]
            intrabar = pos in new_pos_bar and pos.intrabar_entry_bar == cur_idx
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
                pqty = floor_qty_to_lot(pos.open_qty * exit_cfg.partial_exit_fraction, ct.lot_size)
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
                    if exit_cfg.move_stop_to_breakeven_on_partial:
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

            if exit_cfg.trailing_atr_multiplier is not None and pos.open_qty > 0.0:
                upd = update_trailing_stop_price(
                    side=pos.side,
                    current_stop_price=pos.stop_price,
                    reference_close=bar.close,
                    atr_value=a_val,
                    trailing_atr_multiplier=exit_cfg.trailing_atr_multiplier,
                    tick_size=ct.tick_size,
                )
                if (pos.side == "LONG" and upd > pos.stop_price) or (
                    pos.side == "SHORT" and upd < pos.stop_price
                ):
                    pos.stop_price = upd
                    pos.trailing_on = True
            still.append(pos)
        open_positions = still

        for sym, sig, si in entries_by_arm_ts.get(ts, ()):
            pq = qvol_by_sym[sym]
            score = pq[si + 1] - pq[max(0, si - lookback + 1)]
            eb = 1 if sig.order_type == "MARKET_NEXT_OPEN" else sig.expiry_bars
            armed_orders.append(_ArmedOrd(sym, sig, si, si + eb, atr_by_sym[sym][si], score))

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

    n_tr = len(pnls)
    net_sum = sum(pnls)
    wins = sum(1 for v in pnls if v > 0.0)
    return {
        "profile_id": profile.id,
        "exec_mode": exec_mode,
        "trades_closed": n_tr,
        "insufficient_evidence": n_tr < 30,
        "unique_symbols_traded": len(syms_traded),
        "win_rate_pct": round(100.0 * wins / n_tr, 2) if n_tr else 0.0,
        "net_return_usdt": round(net_sum, 4),
        "net_return_pct": round(100.0 * net_sum / profile.capital_usdt, 2),
        "profit_factor": _calc_pf(pnls),
        "expectancy_r": round(sum(r_mults) / n_tr, 4) if n_tr else 0.0,
        "max_drawdown_pct": round(max_dd_pct, 2),
        "liquidations": liqs,
        "real_funding_usdt": round(tot_fund, 4),
        "real_funding_events_applied": tot_fund_ev,
        "stress_001_net_usdt": round(sum(st01s), 4),
        "stress_003_net_usdt": round(sum(st03s), 4),
        "rej_maxP": rej.get("MAX_POSITIONS_REACHED", 0),
        "rej_minQ": rej.get("BELOW_MIN_QTY", 0),
        "rej_minN": rej.get("BELOW_MIN_NOTIONAL", 0),
        "rej_liqS": rej.get("STOP_BEYOND_LIQUIDATION", 0),
        "rej_noM": rej.get("NO_AVAILABLE_MARGIN", 0),
        "rej_maxRisk": rej.get("MAX_TOTAL_RISK_REACHED", 0),
    }


def main() -> None:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--cache-dir",
        default="/home/antigravity/.gemini/jetski/brain/v1/default/"
        "jetski_remote_agents_3p_devbox/a2b7371d-3bd7-43fa-bfa9-3b551221672b/"
        "scratch/batch12_cache",
    )
    ap.add_argument("--output-dir", default="reports/lote_12_holdout")
    ap.add_argument("--start", default="2025-12-25")
    ap.add_argument("--end", default="2026-12-25")
    args = ap.parse_args()

    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    cache = MarketDataCache(args.cache_dir)
    api = BitgetPublicClient(cache=cache, request_interval_seconds=0.10)
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    cfg = load_lab_config()
    p20, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    start_ms, end_ms = _ms(args.start), _ms(args.end)

    needed_tfs = ("15m", "30m")
    ho_assets: dict[str, dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]]] = {
        tf: {} for tf in needed_tfs
    }
    full_bars_map: dict[str, dict[str, tuple[OHLCVBar, ...]]] = {tf: {} for tf in needed_tfs}
    cal_lens: dict[str, dict[str, int]] = {tf: {} for tf in needed_tfs}
    macro_4h_map: dict[str, tuple[OHLCVBar, ...]] = {}
    atr_ho_map: dict[str, dict[str, list[float]]] = {tf: {} for tf in needed_tfs}
    qvol_ho_map: dict[str, dict[str, list[float]]] = {tf: {} for tf in needed_tfs}
    funding_map: dict[str, tuple[FundingEvent, ...]] = {}
    unlock_audit: list[dict[str, Any]] = []
    funding_audit: list[dict[str, Any]] = []

    ho_start_ms_global: int | None = None
    ho_end_ms_global: int | None = None

    for sym in BATCH12_SYMBOLS:
        ct = contracts[sym]
        ser, _ = _collect_ltf_symbol(
            client=api,
            symbol=sym,
            start_ms=start_ms,
            end_ms=end_ms,
            timeframes=needed_tfs,
            macro_warmup_days=45,
        )
        macro_4h_map[sym] = ser["4H"]

        for tf in needed_tfs:
            sp = split_dataset_chronologically(ser[tf], config=SPLIT_CONFIG_60_20_20)
            assert sp.holdout_is_untouched and sp.holdout_unlock_count == 0
            # DESBLOQUEIO ÚNICO DO HOLDOUT FINAL
            ho_bars = sp.unlock_holdout_for_final_test()
            assert sp.holdout_unlock_count == 1
            if ho_start_ms_global is None:
                ho_start_ms_global = ho_bars[0].timestamp_ms
                ho_end_ms_global = ho_bars[-1].close_timestamp_ms
            cal_bars = sp.calibration_bars
            ho_assets[tf][sym] = (ct, ho_bars)
            full_bars_map[tf][sym] = (*cal_bars, *ho_bars)
            cal_lens[tf][sym] = len(cal_bars)
            atr_ho_map[tf][sym] = _compute_atr_filled(ho_bars, ct.tick_size, 14)
            pq = [0.0] * (len(ho_bars) + 1)
            for bi, b in enumerate(ho_bars):
                pq[bi + 1] = pq[bi] + max(0.0, b.volume * b.close)
            qvol_ho_map[tf][sym] = pq
            unlock_audit.append(
                {
                    "symbol": sym,
                    "timeframe": tf,
                    "calibration_bars": len(cal_bars),
                    "holdout_bars": len(ho_bars),
                    "holdout_start_utc": iso_utc(ho_bars[0].timestamp_ms),
                    "holdout_end_utc": iso_utc(ho_bars[-1].close_timestamp_ms),
                    "holdout_unlock_count": sp.holdout_unlock_count,
                }
            )

        assert ho_start_ms_global is not None and ho_end_ms_global is not None
        f_events = api.fetch_funding_history(
            symbol=sym,
            start_ms=ho_start_ms_global,
            end_ms=ho_end_ms_global,
            use_cache=True,
        )
        funding_map[sym] = tuple(sorted(f_events, key=lambda e: e.timestamp_ms))
        expected_slots = max(1, (ho_end_ms_global - ho_start_ms_global) // _EIGHT_HOURS_MS)
        cov_pct = min(100.0, 100.0 * len(funding_map[sym]) / expected_slots)
        mean_rate_bps = (
            10_000.0 * statistics.mean(e.rate for e in funding_map[sym])
            if funding_map[sym]
            else 0.0
        )
        funding_audit.append(
            {
                "symbol": sym,
                "events_fetched": len(funding_map[sym]),
                "expected_8h_slots": expected_slots,
                "coverage_pct": round(cov_pct, 2),
                "mean_rate_bps_per_8h": round(mean_rate_bps, 4),
            }
        )
        print(
            f"[{sym}] holdout unlocked once | funding={len(funding_map[sym])}/{expected_slots} "
            f"({cov_pct:.1f}%)",
            flush=True,
        )

    agg_rows: list[dict[str, Any]] = []
    port_rows: list[dict[str, Any]] = []

    for fin in BATCH12_FINALISTS:
        tf = fin.timeframe
        # Gera sinais causais com warmup da calibração e executa SOMENTE no holdout
        ho_sigs: dict[str, list[EntrySignal]] = {}
        for sym in BATCH12_SYMBOLS:
            fb = full_bars_map[tf][sym]
            cl = cal_lens[tf][sym]
            raw_e, _ = generate_strategy_signals(
                strategy_id=fin.strategy_id,
                bars=fb,
                side_mode=fin.side,
                stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                exit_config=ExitManagementConfig(target_r_multiple=2.0, allow_signal_exit=False),
            )
            filt_e = apply_macro_regime_filter(raw_e, fb, macro_4h_map[sym], ema_period=200)
            ho_sigs[sym] = [
                EntrySignal(
                    strategy_id=s.strategy_id,
                    signal_bar_index=s.signal_bar_index - cl,
                    side=s.side,
                    order_type=s.order_type,
                    trigger_price=s.trigger_price,
                    invalidation_price=s.invalidation_price,
                    expiry_bars=s.expiry_bars,
                    stop_config=s.stop_config,
                    exit_config=s.exit_config,
                    structural_stop_level=s.structural_stop_level,
                    explicit_stop_price=s.explicit_stop_price,
                )
                for s in filt_e
                if s.signal_bar_index >= cl
            ]

        # 1. Agregado 20 moedas (research_unconstrained, funding real)
        for em in BATCH12_EXEC_MODES:
            all_pnls: list[float] = []
            all_rs: list[float] = []
            all_st01: list[float] = []
            all_st03: list[float] = []
            tot_f = 0.0
            tot_fe = 0
            tot_liq = 0
            pos_syms = 0
            for sym in BATCH12_SYMBOLS:
                ct, ho_bars = ho_assets[tf][sym]
                sr = simulate_holdout_single_symbol(
                    contract=ct,
                    bars=ho_bars,
                    atr14=atr_ho_map[tf][sym],
                    entries=ho_sigs[sym],
                    exit_mode=fin.exit_mode,
                    timeframe=tf,
                    funding_events=funding_map[sym],
                    exec_mode=em,
                )
                all_pnls.extend(sr["pnls"])
                all_rs.extend(sr["r_mults"])
                all_st01.extend(sr["st01s"])
                all_st03.extend(sr["st03s"])
                tot_f += sr["real_funding_usdt"]
                tot_fe += sr["real_funding_events"]
                tot_liq += sr["liquidations"]
                if sum(sr["pnls"]) > 0.0:
                    pos_syms += 1
            n_tr = len(all_pnls)
            wins = sum(1 for v in all_pnls if v > 0.0)
            agg_rows.append(
                {
                    "finalist_id": fin.finalist_id,
                    "arm_id": fin.arm_id,
                    "timeframe": tf,
                    "side": fin.side,
                    "exit_mode": fin.exit_mode.mode_id,
                    "exec_mode": em,
                    "symbols_count": len(BATCH12_SYMBOLS),
                    "trades_closed": n_tr,
                    "insufficient_evidence": n_tr < 30,
                    "pct_symbols_positive": round(100.0 * pos_syms / len(BATCH12_SYMBOLS), 2),
                    "win_rate_pct": round(100.0 * wins / n_tr, 2) if n_tr else 0.0,
                    "net_sum_usdt": round(sum(all_pnls), 2),
                    "profit_factor": _calc_pf(all_pnls),
                    "expectancy_r": round(sum(all_rs) / n_tr, 4) if n_tr else 0.0,
                    "liquidations": tot_liq,
                    "real_funding_usdt": round(tot_f, 2),
                    "real_funding_events_applied": tot_fe,
                    "stress_001_net_usdt": round(sum(all_st01), 2),
                    "stress_003_net_usdt": round(sum(all_st03), 2),
                }
            )

        # 2. Carteiras multi-ativo (reference_50_5x e reference_20_5x, 2 slots, 5x, volume_24h)
        for prof in (p50, p20):
            for em in BATCH12_EXEC_MODES:
                pm = simulate_holdout_portfolio(
                    assets_data=ho_assets[tf],
                    signals_by_sym=ho_sigs,
                    funding_by_sym=funding_map,
                    atr_by_sym=atr_ho_map[tf],
                    qvol_by_sym=qvol_ho_map[tf],
                    exit_mode=fin.exit_mode,
                    timeframe=tf,
                    profile=prof,
                    exec_mode=em,
                    tie_breaker="volume_24h",
                )
                port_rows.append(
                    {
                        "finalist_id": fin.finalist_id,
                        "arm_id": fin.arm_id,
                        "timeframe": tf,
                        "side": fin.side,
                        "exit_mode": fin.exit_mode.mode_id,
                        **pm,
                    }
                )

    write_csv(out / "holdout_aggregate_20.csv", agg_rows)
    write_csv(out / "holdout_portfolio.csv", port_rows)
    write_csv(out / "holdout_unlock_audit.csv", unlock_audit)
    write_csv(out / "funding_coverage_audit.csv", funding_audit)

    mean_cov = round(statistics.mean(r["coverage_pct"] for r in funding_audit), 2)
    max_unlock = max(r["holdout_unlock_count"] for r in unlock_audit)
    manifest = {
        "batch": "lote_empirico_12_holdout_uso_unico",
        "git_commit_sha": resolve_git_commit_sha(),
        "generated_at_utc": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "holdout_unlock_count": max_unlock,
        "single_use_verified": max_unlock == 1 and all(
            r["holdout_unlock_count"] == 1 for r in unlock_audit
        ),
        "holdout_start_utc": iso_utc(ho_start_ms_global),
        "holdout_end_utc": iso_utc(ho_end_ms_global),
        "symbols_count": len(BATCH12_SYMBOLS),
        "symbols": list(BATCH12_SYMBOLS),
        "finalists": [f.finalist_id for f in BATCH12_FINALISTS],
        "discarded_from_batch12": ["C08_LONG", "C15_SHORT", "C43_SHORT"],
        "real_funding_mean_coverage_pct": mean_cov,
        "caveats": list(BATCH12_CAVEATS),
        "counts": {
            "holdout_aggregate_rows": len(agg_rows),
            "holdout_portfolio_rows": len(port_rows),
            "unlock_audit_rows": len(unlock_audit),
            "funding_audit_rows": len(funding_audit),
        },
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Done! Holdout single-use reports exported to {out} (mean_funding_cov={mean_cov}%)",
          flush=True)


if __name__ == "__main__":
    main()
