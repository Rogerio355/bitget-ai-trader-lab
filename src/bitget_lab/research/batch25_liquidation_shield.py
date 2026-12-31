"""Lote Empírico 25 — Blindagem contra Liquidação em Stops Curtos e Tie-Breakers.

Estudo 100% offline (`_forbid_http`) sobre o cache local SHA-256 do Lote 13
(`W1_2025_2026_BEAR_MIX` e `W2_2024_BULL_MIX`, zero imputação).
Testa 1 regra por vez contra o baseline `NONE` (`tie_breaker="volume_24h"`) nos 5 campeões:
- `C43_LS_2R` (`2H`, `LONG_AND_SHORT`, `fixed_2_0r`, stop nativo/explícito)
- `C05_LONG_HYBRID` (`4H`, `LONG`, `hybrid_p50_2_0r_be_trail`, stop nativo)
- `C05_LONG_HYBRID_SWING5` (`4H`, `LONG`, `hybrid_p50_2_0r_be_trail`, stop `swing5_cap_3atr`)
- `S32_LS_HYBRID` (`6H`, `LONG_AND_SHORT`, `hybrid_p50_2_0r_be_trail`, stop nativo)
- `S14_LS_2R` (`6H`, `LONG_AND_SHORT`, `fixed_2_0r`, stop nativo)

Regras avaliadas (1 por vez):
- `NONE`: baseline exato (`tie_breaker="volume_24h"`).
- `MIN_STOP_1_5PCT`: rejeita entrada se `|entry - stop| / entry < 1.5%`.
- `MIN_STOP_2_5PCT`: rejeita entrada se `|entry - stop| / entry < 2.5%`.
- `CAP_MARGIN_50PCT`: limita margem alocada (+ taxa entrada) a <= 50% do caixa livre por slot,
  reduzindo `qty` sem alterar o stop.
- `TIE_LOW_ATR_PCT`: quando >2 sinais disputam a barra, prioriza menor `ATR14 / close` causal.

Trava rígida: `LIVE_TRADING_ENABLED = False`, zero API keys e zero alteração em scanners ativos.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import AccountProfile, load_lab_config
from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.engine.types import TradeSide
from bitget_lab.metrics import resolve_git_commit_sha
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch5_maker_taker import _merge_mark_bars
from bitget_lab.research.batch11_exits import (
    TAKER_FEE,
    TAKER_ONE_WAY_SLIP_RATE,
    ExitModeSpec,
    _compute_atr_filled,
    _funding_events_count,
    _taker_cost_model,
    write_csv,
)
from bitget_lab.research.batch12_ltf_scan import BATCH12_SYMBOLS
from bitget_lab.research.batch13_bidirectional import BATCH13_WINDOWS, apply_causal_filter
from bitget_lab.research.batch15_htf import aggregate_1h_to_htf
from bitget_lab.research.batch23_confluences_exits import (
    _BARS_PER_24H,
    _FIXED_2R,
    _HOURS_BY_TF,
    _HYB_2R,
    BATCH23_TIMEFRAMES,
    W1_ID,
    W2_ID,
    Batch23Tf,
    StopOverride,
    _calc_pf,
    _forbid_http,
    _OpenPos,
    compute_swing5_structural_stop,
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
from bitget_lab.strategies import SideMode, generate_strategy_signals

TieBreakerMode = Literal["volume_24h", "low_atr_pct"]
RuleId = Literal[
    "NONE",
    "MIN_STOP_1_5PCT",
    "MIN_STOP_2_5PCT",
    "CAP_MARGIN_50PCT",
    "TIE_LOW_ATR_PCT",
]


@dataclass(frozen=True)
class Batch25ChampionSpec:
    champion_id: str
    strategy_id: str
    timeframe: Batch23Tf
    side_mode: SideMode
    exit_mode: ExitModeSpec
    stop_override: StopOverride = "native"


@dataclass(frozen=True)
class ShieldRuleSpec:
    rule_id: RuleId
    category: Literal["baseline", "rule_a_min_stop", "rule_b_cap_margin", "rule_c_tie_breaker"]
    min_stop_pct: float | None = None
    max_margin_fraction_of_cash: float | None = None
    tie_breaker: TieBreakerMode = "volume_24h"


BATCH25_CHAMPIONS: tuple[Batch25ChampionSpec, ...] = (
    Batch25ChampionSpec("C43_LS_2R", "C43", "2H", "LONG_AND_SHORT", _FIXED_2R, "native"),
    Batch25ChampionSpec("C05_LONG_HYBRID", "C05", "4H", "LONG", _HYB_2R, "native"),
    Batch25ChampionSpec(
        "C05_LONG_HYBRID_SWING5", "C05", "4H", "LONG", _HYB_2R, "swing5_cap_3atr"
    ),
    Batch25ChampionSpec("S32_LS_HYBRID", "S32", "6H", "LONG_AND_SHORT", _HYB_2R, "native"),
    Batch25ChampionSpec("S14_LS_2R", "S14", "6H", "LONG_AND_SHORT", _FIXED_2R, "native"),
)

BATCH25_RULES: tuple[ShieldRuleSpec, ...] = (
    ShieldRuleSpec("NONE", "baseline"),
    ShieldRuleSpec("MIN_STOP_1_5PCT", "rule_a_min_stop", min_stop_pct=0.015),
    ShieldRuleSpec("MIN_STOP_2_5PCT", "rule_a_min_stop", min_stop_pct=0.025),
    ShieldRuleSpec("CAP_MARGIN_50PCT", "rule_b_cap_margin", max_margin_fraction_of_cash=0.50),
    ShieldRuleSpec("TIE_LOW_ATR_PCT", "rule_c_tie_breaker", tie_breaker="low_atr_pct"),
)

BATCH25_CAVEATS: tuple[str, ...] = (
    "offline_cache_only: zero chamadas HTTP (`_forbid_http`); cache SHA-256 do Lote 13 "
    "(batch13-shard-0..4, Run 52400568469).",
    "zero_imputation: INITUSDT, HOMEUSDT e SKYAIUSDT inexistem em W2_2024_BULL_MIX (17 moedas).",
    "taker_taker_5x_isolated: 2 slots globais, custos taker/taker e estresse de funding "
    "0.01% e 0.03%/8h contra a posição.",
    "cap_margin_50pct: limita `available_margin_usdt` a 50% do caixa livre antes de "
    "`size_position`, reduzindo `qty` sem alterar `stop_price` nem `liq_price`.",
    "tie_low_atr_pct: usa `ATR(14) / close` no fechamento causal da barra de sinal `i`.",
)


@dataclass
class _ArmedOrd25:
    symbol: str
    sig: EntrySignal
    armed_bar: int
    expiry_bar: int
    atr_val: float
    score_vol24h: float
    atr_pct: float
    swing_level: float | None


def simulate_batch25_portfolio(
    *,
    assets_data: dict[str, tuple[ContractSpec, Sequence[OHLCVBar]]],
    signals_by_sym: dict[str, Sequence[EntrySignal]],
    atr_by_sym: dict[str, list[float]],
    qvol_by_sym: dict[str, list[float]],
    exit_mode: ExitModeSpec,
    timeframe: Batch23Tf,
    profile: AccountProfile,
    stop_override: StopOverride = "native",
    min_stop_pct: float | None = None,
    max_margin_fraction_of_cash: float | None = None,
    tie_breaker: TieBreakerMode = "volume_24h",
) -> dict[str, Any]:
    """Simulador causal unificado com regras de blindagem contra liquidação e tie-breakers."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")

    exit_cfg = exit_mode.to_exit_config(timeframe)
    costs = _taker_cost_model()
    lookback = _BARS_PER_24H[timeframe]

    bars_by_ts_sym: dict[int, dict[str, OHLCVBar]] = {}
    idx_by_ts_sym: dict[int, dict[str, int]] = {}
    contracts_map: dict[str, ContractSpec] = {}
    entries_by_arm_ts: dict[int, list[tuple[str, EntrySignal, int, float | None]]] = {}
    all_ts: set[int] = set()

    for sym in sorted(assets_data):
        ct, bars = assets_data[sym]
        contracts_map[sym] = ct
        for bi, b in enumerate(bars):
            all_ts.add(b.timestamp_ms)
            bars_by_ts_sym.setdefault(b.timestamp_ms, {})[sym] = b
            idx_by_ts_sym.setdefault(b.timestamp_ms, {})[sym] = bi
        for sig in signals_by_sym.get(sym, ()):
            si = sig.signal_bar_index
            if 0 <= si < len(bars) - 1:
                swing_lvl: float | None = None
                if stop_override == "swing5_cap_3atr":
                    lo_i = max(0, si - 4)
                    window_slice = bars[lo_i : si + 1]
                    swing_lvl = (
                        min(b.low for b in window_slice)
                        if sig.side == "LONG"
                        else max(b.high for b in window_slice)
                    )
                ts_sig = bars[si].timestamp_ms
                entries_by_arm_ts.setdefault(ts_sig, []).append((sym, sig, si, swing_lvl))

    cash = profile.capital_usdt
    peak_eq = cash
    max_dd_pct = 0.0
    open_positions: list[_OpenPos] = []
    armed_orders: list[_ArmedOrd25] = []
    closed_records: list[tuple[TradeSide, float, float, float, float]] = []
    rej: Counter[str] = Counter()
    liqs = 0
    liqs_by_side: Counter[str] = Counter()
    cap_margin_applied = 0
    bar_counter = 0

    def _close_leg(
        p: _OpenPos, leg_qty: float, raw_px: float, exit_ts: int, *, is_liq: bool = False
    ) -> None:
        nonlocal cash, liqs
        if leg_qty <= 0.0:
            return
        if is_liq:
            exec_px = raw_px
        else:
            exec_px = (
                raw_px * (1.0 - TAKER_ONE_WAY_SLIP_RATE)
                if p.side == "LONG"
                else raw_px * (1.0 + TAKER_ONE_WAY_SLIP_RATE)
            )
        margin_share = p.margin_usdt * (leg_qty / p.open_qty) if p.open_qty > 0.0 else p.margin_usdt
        gross = (
            (exec_px - p.entry_price) * leg_qty
            if p.side == "LONG"
            else (p.entry_price - exec_px) * leg_qty
        )
        fee_u = abs(exec_px * leg_qty) * TAKER_FEE
        if is_liq:
            net_exec = -margin_share
            liqs += 1
            liqs_by_side[p.side] += 1
        else:
            net_exec = max(-margin_share, gross - fee_u)

        ref_px = 0.5 * (p.entry_price + exec_px)
        cash += margin_share + net_exec
        p.margin_usdt = max(0.0, p.margin_usdt - margin_share)
        p.open_qty = max(0.0, round(p.open_qty - leg_qty, 12))
        p.exit_fees += fee_u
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
            closed_records.append((p.side, total_net, rm, st01, st03))

    for ts in sorted(all_ts):
        bar_map = bars_by_ts_sym.get(ts, {})
        idx_map = idx_by_ts_sym.get(ts, {})
        bar_counter += 1

        if tie_breaker == "low_atr_pct":
            ordered = sorted(armed_orders, key=lambda o: (o.armed_bar, o.atr_pct, o.symbol))
        else:
            ordered = sorted(armed_orders, key=lambda o: (o.armed_bar, -o.score_vol24h, o.symbol))

        next_armed: list[_ArmedOrd25] = []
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
                raw_fill * (1.0 + TAKER_ONE_WAY_SLIP_RATE)
                if sig.side == "LONG"
                else raw_fill * (1.0 - TAKER_ONE_WAY_SLIP_RATE)
            )
            try:
                if stop_override == "swing5_cap_3atr":
                    assert ord_req.swing_level is not None
                    stop_px = compute_swing5_structural_stop(
                        side=sig.side,
                        entry_price=entry_px,
                        swing_level=ord_req.swing_level,
                        atr_value=ord_req.atr_val,
                        tick_size=ct.tick_size,
                        atr_cap_mult=3.0,
                    )
                else:
                    stop_px = compute_initial_stop_price(
                        side=sig.side,
                        entry_price=entry_px,
                        tick_size=ct.tick_size,
                        stop_config=sig.stop_config,
                        atr_value=ord_req.atr_val,
                        structural_level=sig.structural_stop_level,
                        explicit_stop_price=sig.explicit_stop_price,
                    )
                # Regra A: piso mínimo de distância de stop em % do preço de entrada
                if min_stop_pct is not None and entry_px > 0.0:
                    stop_dist_pct = abs(entry_px - stop_px) / entry_px
                    if stop_dist_pct < min_stop_pct:
                        rej["MIN_STOP_TOO_TIGHT"] += 1
                        continue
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
            free_cash = max(0.0, cash)
            eff_avail_margin = free_cash
            if max_margin_fraction_of_cash is not None:
                eff_avail_margin = free_cash * max_margin_fraction_of_cash
                uncapped = size_position(
                    side=sig.side,
                    entry_price=entry_px,
                    stop_price=stop_px,
                    equity_usdt=max(0.0, cur_eq),
                    available_margin_usdt=free_cash,
                    open_positions_count=len(open_positions),
                    current_open_risk_usdt=sum(p.risk_usdt for p in open_positions),
                    profile=profile,
                    contract=ct,
                    cost_config=costs,
                    entry_is_maker=False,
                )
            else:
                uncapped = None

            sizing = size_position(
                side=sig.side,
                entry_price=entry_px,
                stop_price=stop_px,
                equity_usdt=max(0.0, cur_eq),
                available_margin_usdt=eff_avail_margin,
                open_positions_count=len(open_positions),
                current_open_risk_usdt=sum(p.risk_usdt for p in open_positions),
                profile=profile,
                contract=ct,
                cost_config=costs,
                entry_is_maker=False,
            )
            if not sizing.approved:
                rej[sizing.rejection_reason or "REJECTED"] += 1
                continue
            if uncapped is not None and uncapped.approved and sizing.qty < uncapped.qty:
                cap_margin_applied += 1

            efee = abs(entry_px * sizing.qty) * TAKER_FEE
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

        for sym, sig, si, swing_lvl in entries_by_arm_ts.get(ts, ()):
            pq = qvol_by_sym[sym]
            score_v = pq[si + 1] - pq[max(0, si - lookback + 1)]
            sig_bar = assets_data[sym][1][si]
            a_val = atr_by_sym[sym][si]
            atr_pct = (
                (a_val / sig_bar.close)
                if (math.isfinite(a_val) and sig_bar.close > 0.0)
                else float("inf")
            )
            eb = 1 if sig.order_type == "MARKET_NEXT_OPEN" else sig.expiry_bars
            armed_orders.append(
                _ArmedOrd25(sym, sig, si, si + eb, a_val, score_v, atr_pct, swing_lvl)
            )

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
    tot_abs_pnl = sum(abs(x[1]) for x in closed_records)

    def _side_stats(
        label: str, recs: list[tuple[TradeSide, float, float, float, float]]
    ) -> dict[str, Any]:
        nt = len(recs)
        pnls = [x[1] for x in recs]
        rs = [x[2] for x in recs]
        st01 = sum(x[3] for x in recs)
        st03 = sum(x[4] for x in recs)
        wins = sum(1 for v in pnls if v > 0.0)
        net = sum(pnls)
        abs_share = (100.0 * sum(abs(v) for v in pnls) / tot_abs_pnl) if tot_abs_pnl > 0 else 0.0
        return {
            "side_slice": label,
            "trades_closed": nt,
            "insufficient_evidence": nt < 30,
            "win_rate_pct": round(100.0 * wins / nt, 2) if nt else 0.0,
            "net_return_usdt": round(net, 4),
            "net_return_pct": round(100.0 * net / cap, 2),
            "profit_factor": _calc_pf(pnls),
            "expectancy_r": round(sum(rs) / nt, 4) if nt else 0.0,
            "abs_pnl_share_pct": round(abs_share, 2),
            "stress_001_net_usdt": round(st01, 4),
            "stress_001_net_pct": round(100.0 * st01 / cap, 2),
            "stress_003_net_usdt": round(st03, 4),
            "stress_003_net_pct": round(100.0 * st03 / cap, 2),
            "max_drawdown_pct": round(max_dd_pct, 2) if label == "TOTAL" else None,
            "liquidations": liqs if label == "TOTAL" else liqs_by_side.get(label, 0),
            "cap_margin_applied": cap_margin_applied if label == "TOTAL" else None,
            "rej_maxP": rej.get("MAX_POSITIONS_REACHED", 0) if label == "TOTAL" else None,
            "rej_minQ": rej.get("BELOW_MIN_QTY", 0) if label == "TOTAL" else None,
            "rej_minN": rej.get("BELOW_MIN_NOTIONAL", 0) if label == "TOTAL" else None,
            "rej_liqS": rej.get("STOP_BEYOND_LIQUIDATION", 0) if label == "TOTAL" else None,
            "rej_noM": rej.get("NO_AVAILABLE_MARGIN", 0) if label == "TOTAL" else None,
            "rej_maxRisk": rej.get("MAX_TOTAL_RISK_REACHED", 0) if label == "TOTAL" else None,
            "rej_invalidStop": rej.get("INVALID_STOP_LEVEL", 0) if label == "TOTAL" else None,
            "rej_minStop": rej.get("MIN_STOP_TOO_TIGHT", 0) if label == "TOTAL" else None,
        }

    return {
        "rows": [
            _side_stats("TOTAL", closed_records),
            _side_stats("LONG", [x for x in closed_records if x[0] == "LONG"]),
            _side_stats("SHORT", [x for x in closed_records if x[0] == "SHORT"]),
        ]
    }


def _load_window_tf_data_safe(
    api: BitgetPublicClient,
    contracts: dict[str, ContractSpec],
    start_ms: int,
    end_ms: int,
    macro_warmup_days: int = 45,
) -> tuple[
    dict[Batch23Tf, dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]]],
    dict[str, tuple[OHLCVBar, ...]],
    dict[Batch23Tf, dict[str, list[float]]],
    dict[Batch23Tf, dict[str, list[float]]],
]:
    """Carrega cache local 1H/4H sem falhar em ativos não listados em W2."""
    assets_tf: dict[Batch23Tf, dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]]] = {
        tf: {} for tf in BATCH23_TIMEFRAMES
    }
    macro_map: dict[str, tuple[OHLCVBar, ...]] = {}
    atr_tf: dict[Batch23Tf, dict[str, list[float]]] = {tf: {} for tf in BATCH23_TIMEFRAMES}
    qvol_tf: dict[Batch23Tf, dict[str, list[float]]] = {tf: {} for tf in BATCH23_TIMEFRAMES}

    start_4h = start_ms - macro_warmup_days * 24 * 3_600_000
    for sym in BATCH12_SYMBOLS:
        if sym not in contracts:
            continue
        mkt_1h, _ = api.fetch_candles(
            symbol=sym, timeframe="1H", start_ms=start_ms, end_ms=end_ms, is_mark_price=False
        )
        if len(mkt_1h) < 100:
            continue
        mark_1h, _ = api.fetch_candles(
            symbol=sym, timeframe="1H", start_ms=start_ms, end_ms=end_ms, is_mark_price=True
        )
        merged_1h = _merge_mark_bars(mkt_1h, mark_1h)
        if len(merged_1h) < 100:
            continue
        m4h, _ = api.fetch_candles(
            symbol=sym, timeframe="4H", start_ms=start_4h, end_ms=end_ms, is_mark_price=False
        )
        macro_map[sym] = m4h
        ct = contracts[sym]
        for tf in BATCH23_TIMEFRAMES:
            bars, _ = aggregate_1h_to_htf(merged_1h, hours=_HOURS_BY_TF[tf])
            if len(bars) < 50:
                continue
            assets_tf[tf][sym] = (ct, bars)
            atr_tf[tf][sym] = _compute_atr_filled(bars, ct.tick_size, 14)
            pq = [0.0] * (len(bars) + 1)
            for bi, b in enumerate(bars):
                pq[bi + 1] = pq[bi] + max(0.0, b.volume * b.close)
            qvol_tf[tf][sym] = pq
    return assets_tf, macro_map, atr_tf, qvol_tf


def _write_readme(
    output_dir: Path,
    manifest: dict[str, Any],
    delta_rows: list[dict[str, Any]],
) -> None:
    lines = [
        "# Lote Empírico 25 — Blindagem contra Liquidação em Stops Curtos e Tie-Breakers",
        "",
        f"- **Gerado em (UTC):** `{manifest['generated_at_utc']}`",
        f"- **Commit SHA:** `{manifest['git_commit_sha']}`",
        f"- **Fonte de cache:** `{manifest['cache_source']}` (`_forbid_http`, 0 chamadas API)",
        "- **Trava:** `LIVE_TRADING_ENABLED = False` | `taker_taker` | `5x` isolado | `2` slots",
        "",
        "## Deltas vs Baseline `NONE` (`reference_50_5x`)",
        "",
        (
            "| Campeão | TF | Regra | W1 Ret% (tr / DD / liq) | W2 Ret% (tr / DD / liq) | "
            "ΔMinRet | ΔMaxDD | ΔLiqs | minStop (W1/W2) | cap50 (W1/W2) |"
        ),
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in delta_rows:
        if r["profile_id"] != "reference_50_5x":
            continue
        f1 = "*" if r["w1_trades"] < 30 else ""
        f2 = "*" if r["w2_trades"] < 30 else ""
        lines.append(
            f"| `{r['champion_id']}` | `{r['timeframe']}` | `{r['rule_id']}` | "
            f"{r['w1_net_return_pct']:+.2f}% ({r['w1_trades']}{f1}/{r['w1_dd_pct']:.2f}%/"
            f"{r['w1_liqs']}) | "
            f"{r['w2_net_return_pct']:+.2f}% ({r['w2_trades']}{f2}/{r['w2_dd_pct']:.2f}%/"
            f"{r['w2_liqs']}) | "
            f"{r['delta_min_ret_pct']:+.2f}% | {r['delta_max_dd_pct']:+.2f}% | "
            f"{r['delta_total_liqs']:+d} | {r['w1_rej_minStop']}/{r['w2_rej_minStop']} | "
            f"{r['w1_cap_margin_applied']}/{r['w2_cap_margin_applied']} |"
        )
    lines.extend(
        [
            "",
            "## Deltas vs Baseline `NONE` (`reference_20_5x`)",
            "",
            (
                "| Campeão | TF | Regra | W1 Ret% (tr / DD / liq) | W2 Ret% (tr / DD / liq) | "
                "ΔMinRet | ΔMaxDD | ΔLiqs | minStop (W1/W2) | cap50 (W1/W2) |"
            ),
            "|---|---|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for r in delta_rows:
        if r["profile_id"] != "reference_20_5x":
            continue
        f1 = "*" if r["w1_trades"] < 30 else ""
        f2 = "*" if r["w2_trades"] < 30 else ""
        lines.append(
            f"| `{r['champion_id']}` | `{r['timeframe']}` | `{r['rule_id']}` | "
            f"{r['w1_net_return_pct']:+.2f}% ({r['w1_trades']}{f1}/{r['w1_dd_pct']:.2f}%/"
            f"{r['w1_liqs']}) | "
            f"{r['w2_net_return_pct']:+.2f}% ({r['w2_trades']}{f2}/{r['w2_dd_pct']:.2f}%/"
            f"{r['w2_liqs']}) | "
            f"{r['delta_min_ret_pct']:+.2f}% | {r['delta_max_dd_pct']:+.2f}% | "
            f"{r['delta_total_liqs']:+d} | {r['w1_rej_minStop']}/{r['w2_rej_minStop']} | "
            f"{r['w1_cap_margin_applied']}/{r['w2_cap_margin_applied']} |"
        )
    lines.append("")
    lines.append("_`*` indica `insufficient_evidence` (`< 30` trades fechados)._")
    (output_dir / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_batch25_liquidation_shield_study(
    *,
    cache_dir: Path,
    output_dir: Path,
    cache_source_label: str = "batch13-shard-0..4 (Run 52400568469)",
) -> dict[str, Any]:
    """Executa o Lote Empírico 25 100% offline (`_forbid_http`)."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    if not cache_dir.exists():
        raise FileNotFoundError(f"Cache directory not found: {cache_dir}")

    output_dir.mkdir(parents=True, exist_ok=True)
    api = BitgetPublicClient(
        cache=MarketDataCache(cache_dir),
        http_get=_forbid_http,
        request_interval_seconds=0.0,
    )
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    cfg = load_lab_config()
    p20, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    profiles = (p50, p20)

    comparison_rows: list[dict[str, Any]] = []

    for win in BATCH13_WINDOWS:
        print(f"[Lote 25] Carregando cache {win.window_id}...", flush=True)
        assets_tf, macro_map, atr_tf, qvol_tf = _load_window_tf_data_safe(
            api, contracts, win.start_ms, win.end_ms
        )
        sig_cache: dict[tuple[str, Batch23Tf, SideMode], dict[str, list[EntrySignal]]] = {}
        for ch in BATCH25_CHAMPIONS:
            sk = (ch.strategy_id, ch.timeframe, ch.side_mode)
            if sk not in sig_cache:
                sig_map: dict[str, list[EntrySignal]] = {}
                for sym, (_, bars) in assets_tf[ch.timeframe].items():
                    raw_e, _ = generate_strategy_signals(
                        strategy_id=ch.strategy_id,
                        bars=bars,
                        side_mode=ch.side_mode,
                        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                        exit_config=ExitManagementConfig(
                            target_r_multiple=2.0, allow_signal_exit=False
                        ),
                    )
                    sig_map[sym] = apply_causal_filter(
                        raw_e, bars, macro_map[sym], "4H_EMA200_CAUSAL"
                    )
                sig_cache[sk] = sig_map

            for rule in BATCH25_RULES:
                for prof in profiles:
                    sim = simulate_batch25_portfolio(
                        assets_data=assets_tf[ch.timeframe],
                        signals_by_sym=sig_cache[sk],
                        atr_by_sym=atr_tf[ch.timeframe],
                        qvol_by_sym=qvol_tf[ch.timeframe],
                        exit_mode=ch.exit_mode,
                        timeframe=ch.timeframe,
                        profile=prof,
                        stop_override=ch.stop_override,
                        min_stop_pct=rule.min_stop_pct,
                        max_margin_fraction_of_cash=rule.max_margin_fraction_of_cash,
                        tie_breaker=rule.tie_breaker,
                    )
                    for srow in sim["rows"]:
                        comparison_rows.append(
                            {
                                "window_id": win.window_id,
                                "symbols_count": len(assets_tf[ch.timeframe]),
                                "champion_id": ch.champion_id,
                                "strategy_id": ch.strategy_id,
                                "timeframe": ch.timeframe,
                                "side_mode": ch.side_mode,
                                "stop_override": ch.stop_override,
                                "exit_mode": ch.exit_mode.mode_id,
                                "rule_id": rule.rule_id,
                                "rule_category": rule.category,
                                "tie_breaker": rule.tie_breaker,
                                "profile_id": prof.id,
                                **srow,
                            }
                        )
        print(f"[Lote 25] Janela {win.window_id} concluída.", flush=True)

    # Indexa linhas TOTAL para calcular deltas vs baseline NONE
    tot_idx: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for r in comparison_rows:
        if r["side_slice"] == "TOTAL":
            tot_idx[(r["champion_id"], r["rule_id"], r["profile_id"], r["window_id"])] = r

    delta_rows: list[dict[str, Any]] = []
    for ch in BATCH25_CHAMPIONS:
        for prof in profiles:
            b1 = tot_idx[(ch.champion_id, "NONE", prof.id, W1_ID)]
            b2 = tot_idx[(ch.champion_id, "NONE", prof.id, W2_ID)]
            b_min_ret = min(float(b1["net_return_pct"]), float(b2["net_return_pct"]))
            b_max_dd = max(float(b1["max_drawdown_pct"]), float(b2["max_drawdown_pct"]))
            b_liqs = int(b1["liquidations"]) + int(b2["liquidations"])
            for rule in BATCH25_RULES:
                if rule.rule_id == "NONE":
                    continue
                r1 = tot_idx[(ch.champion_id, rule.rule_id, prof.id, W1_ID)]
                r2 = tot_idx[(ch.champion_id, rule.rule_id, prof.id, W2_ID)]
                cur_min_ret = min(float(r1["net_return_pct"]), float(r2["net_return_pct"]))
                cur_max_dd = max(float(r1["max_drawdown_pct"]), float(r2["max_drawdown_pct"]))
                cur_liqs = int(r1["liquidations"]) + int(r2["liquidations"])
                delta_rows.append(
                    {
                        "champion_id": ch.champion_id,
                        "timeframe": ch.timeframe,
                        "stop_override": ch.stop_override,
                        "rule_id": rule.rule_id,
                        "rule_category": rule.category,
                        "profile_id": prof.id,
                        "insufficient_evidence": (
                            int(r1["trades_closed"]) < 30 or int(r2["trades_closed"]) < 30
                        ),
                        "base_min_ret_pct": round(b_min_ret, 2),
                        "min_ret_pct": round(cur_min_ret, 2),
                        "delta_min_ret_pct": round(cur_min_ret - b_min_ret, 2),
                        "base_max_dd_pct": round(b_max_dd, 2),
                        "max_dd_pct": round(cur_max_dd, 2),
                        "delta_max_dd_pct": round(cur_max_dd - b_max_dd, 2),
                        "base_total_liqs": b_liqs,
                        "total_liqs": cur_liqs,
                        "delta_total_liqs": cur_liqs - b_liqs,
                        "w1_trades": int(r1["trades_closed"]),
                        "w1_wr_pct": r1["win_rate_pct"],
                        "w1_net_return_pct": r1["net_return_pct"],
                        "w1_pf": r1["profit_factor"],
                        "w1_er": r1["expectancy_r"],
                        "w1_dd_pct": r1["max_drawdown_pct"],
                        "w1_st01_pct": r1["stress_001_net_pct"],
                        "w1_st03_pct": r1["stress_003_net_pct"],
                        "w1_liqs": int(r1["liquidations"]),
                        "w1_rej_minStop": int(r1["rej_minStop"]),
                        "w1_cap_margin_applied": int(r1["cap_margin_applied"]),
                        "w2_trades": int(r2["trades_closed"]),
                        "w2_wr_pct": r2["win_rate_pct"],
                        "w2_net_return_pct": r2["net_return_pct"],
                        "w2_pf": r2["profit_factor"],
                        "w2_er": r2["expectancy_r"],
                        "w2_dd_pct": r2["max_drawdown_pct"],
                        "w2_st01_pct": r2["stress_001_net_pct"],
                        "w2_st03_pct": r2["stress_003_net_pct"],
                        "w2_liqs": int(r2["liquidations"]),
                        "w2_rej_minStop": int(r2["rej_minStop"]),
                        "w2_cap_margin_applied": int(r2["cap_margin_applied"]),
                    }
                )

    write_csv(output_dir / "comparison_rules.csv", comparison_rows)
    write_csv(output_dir / "delta_vs_baseline.csv", delta_rows)
    (output_dir / "results.json").write_text(
        json.dumps(
            {
                "comparison_rules": comparison_rows,
                "delta_vs_baseline": delta_rows,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    manifest = {
        "batch": "lote_empirico_25_blindagem_liquidacao",
        "git_commit_sha": resolve_git_commit_sha(),
        "generated_at_utc": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "bitget_api_calls": 0,
        "cache_source": cache_source_label,
        "holdout_unlocked": False,
        "champions": [c.champion_id for c in BATCH25_CHAMPIONS],
        "rules": [r.rule_id for r in BATCH25_RULES],
        "windows": [w.window_id for w in BATCH13_WINDOWS],
        "profiles": [p.id for p in profiles],
        "caveats": list(BATCH25_CAVEATS),
        "counts": {
            "simulations": len(comparison_rows) // 3,
            "comparison_rows": len(comparison_rows),
            "delta_rows": len(delta_rows),
            "total_liquidations": sum(
                int(r["liquidations"]) for r in comparison_rows if r["side_slice"] == "TOTAL"
            ),
        },
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    _write_readme(output_dir, manifest, delta_rows)
    return manifest
