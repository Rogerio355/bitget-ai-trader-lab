"""Lote Empírico 31 — Comparativo PORT_ALL_4 vs PORT_ALL_6 e MAX_NOTIONAL_1_5X_EQUITY.

Estudo 100% offline (`_forbid_http`) sobre o cache local SHA-256 do Lote 13
(`W1_2025_2026_BEAR_MIX` e `W2_2024_BULL_MIX`, zero imputação).
Padrão: timestamp UTC real (`armed_close_ts`), `taker_taker`, `5x` isolado,
`2` slots globais, `CAP_MARGIN_50PCT`, máx. `1` posição por símbolo e
`tie_breaker="volume_24h"` nas bancas `reference_50_5x` e `reference_20_5x`.

Carteiras comparadas lado a lado:
- `PORT_ALL_4`: `C43_LS_2R` (2H) + `C05_LONG_HYBRID_SWING5` (4H) + `S32_LS_HYBRID` (6H)
  + `S14_LS_2R` (6H)
- `PORT_ALL_4_PLUS_C01`: `PORT_ALL_4` + `C01_LONG_8H`
- `PORT_ALL_4_PLUS_S54`: `PORT_ALL_4` + `S54_LONG_8H`
- `PORT_ALL_6`: `PORT_ALL_4` + `C01_LONG_8H` + `S54_LONG_8H`
- `PORT_ALL_6_NOTIONAL_1_5X`: `PORT_ALL_6` + `MAX_NOTIONAL_1_5X_EQUITY` por slot

Avaliações executadas para todas as 5 carteiras:
- `SLIP_1X`, `SLIP_2X` e `SLIP_3X` (slippage adverso apenas na saída não-liquidação).
- Estresse de funding `0,01%/8h` e `0,03%/8h`.
- Remoção dos top-3 melhores trades (outliers).
- Walk-forward em 3 sub-períodos cronológicos iguais (`P1`, `P2`, `P3`, sem look-ahead).
- Monte Carlo (`10.000` iterações, seed fixa `310001`, bootstrap dos pares
  `(r_multiple, realized_risk_fraction)`): Ret `p5`/`p50`/`p95`, Max DD `p50`/`p95`/`p99`,
  `P(DD>=30%)` e `P(DD>=50%)`.

Sinalização `insufficient_evidence` quando `< 30` trades fechados.
Trava rígida: `LIVE_TRADING_ENABLED = False`, zero API keys e zero alteração nos 17 scanners.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import AccountProfile, load_lab_config
from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.engine import EntrySignal
from bitget_lab.metrics import resolve_git_commit_sha
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch11_exits import (
    TAKER_FEE,
    TAKER_ONE_WAY_SLIP_RATE,
    _funding_events_count,
    _taker_cost_model,
    write_csv,
)
from bitget_lab.research.batch13_bidirectional import BATCH13_WINDOWS, apply_causal_filter
from bitget_lab.research.batch23_confluences_exits import (
    _calc_pf,
    _forbid_http,
    compute_swing5_structural_stop,
)
from bitget_lab.research.batch25_liquidation_shield import BATCH25_CHAMPIONS, Batch25ChampionSpec
from bitget_lab.research.batch27_walkforward_mc import (
    ClosedTrade27,
    _ms_to_iso_utc,
    analyze_top3_outliers,
    run_monte_carlo_r_bootstrap,
    split_window_subperiods,
)
from bitget_lab.research.batch29_new_templates import (
    _FIXED_2R_SPEC,
    BARS_PER_24H_29,
    BASELINE_MARGIN_FRACTION,
    PORT_ALL_4_MEMBER_IDS,
    TF_ORDER_29,
    Batch29Tf,
    PortfolioMember29,
    _load_window_tf_data_29,
    _PortArmedOrd29,
    _PortOpenPos29,
)
from bitget_lab.risk import (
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

DEFAULT_MC_ITERATIONS_31 = 10_000
DEFAULT_MC_SEED_31 = 310001
DEFAULT_SUBPERIODS_31 = 3
SLIP_SCENARIOS_31: tuple[tuple[str, float], ...] = (
    ("SLIP_1X", 1.0),
    ("SLIP_2X", 2.0),
    ("SLIP_3X", 3.0),
)

PORTFOLIO_ORDER_31: tuple[str, ...] = (
    "PORT_ALL_4",
    "PORT_ALL_4_PLUS_C01",
    "PORT_ALL_4_PLUS_S54",
    "PORT_ALL_6",
    "PORT_ALL_6_NOTIONAL_1_5X",
)

_CHAMPIONS_BY_ID: dict[str, Batch25ChampionSpec] = {c.champion_id: c for c in BATCH25_CHAMPIONS}

BATCH31_CAVEATS: tuple[str, ...] = (
    "offline_cache_only: zero chamadas HTTP (`_forbid_http`); cache SHA-256 do Lote 13 "
    "(batch13-shard-0..4, Run 52400568469).",
    "zero_imputation: INITUSDT, HOMEUSDT e SKYAIUSDT inexistem em W2_2024_BULL_MIX (17 moedas).",
    "utc_clock_ordering: todas as simulações usam timestamp UTC real (`armed_close_ts`), "
    "`taker_taker`, 5x isolado, 2 slots globais, máx. 1 posição/símbolo, `CAP_MARGIN_50PCT` "
    "e `tie_breaker=\"volume_24h\"`.",
    "notional_cap_1_5x_equity: `PORT_ALL_6_NOTIONAL_1_5X` limita `qty * entry_price <= 1.5 * "
    "equity` via teto equivalente de margem antes de `size_position`, sem alterar stop/liq.",
    "slippage_stress: `SLIP_2X` e `SLIP_3X` multiplicam `TAKER_ONE_WAY_SLIP_RATE` apenas na saída "
    "(não-liquidação), mantendo entradas e sizing idênticos ao baseline `SLIP_1X`.",
    "walk_forward_subperiods: 3 sub-períodos cronológicos iguais (`P1`, `P2`, `P3`) com equity "
    "reiniciado e corte estrito `ts_open >= sub_start_ms` e `ts_close <= sub_end_ms`.",
    "monte_carlo_bootstrap: 10.000 iterações com seed fixa `310001`, bootstrap com reposição "
    "dos pares `(r_multiple, realized_risk_fraction)` realizados (`eq *= max(0.0, 1.0 + r * f)`).",
)


def simulate_batch31_portfolio(
    *,
    members: Sequence[PortfolioMember29],
    profile: AccountProfile,
    max_margin_fraction_of_cash: float = BASELINE_MARGIN_FRACTION,
    max_notional_equity_mult: float | None = None,
    exit_slip_mult: float = 1.0,
    bar_start_ms: int | None = None,
    bar_end_ms_exclusive: int | None = None,
) -> dict[str, Any]:
    """Simulador multi-TF causal UTC com `MAX_NOTIONAL_1_5X_EQUITY`, sub-períodos e slippage."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    if not members:
        raise ValueError("members must not be empty.")

    costs = _taker_cost_model()
    entry_slip_rate = TAKER_ONE_WAY_SLIP_RATE
    exit_slip_rate = TAKER_ONE_WAY_SLIP_RATE * exit_slip_mult

    member_map: dict[str, PortfolioMember29] = {m.champion_id: m for m in members}
    bars_open_by_ts: dict[int, dict[tuple[str, str], tuple[int, Any]]] = {}
    bars_close_by_ts: dict[int, dict[tuple[str, str], tuple[int, Any]]] = {}
    arms_by_close_ts: dict[int, list[_PortArmedOrd29]] = {}
    open_mark_by_ts_sym: dict[int, dict[str, tuple[int, float]]] = {}
    close_mark_by_ts_sym: dict[int, dict[str, tuple[int, float]]] = {}
    event_ts_set: set[int] = set()

    for m in members:
        lookback = BARS_PER_24H_29[m.timeframe]
        tf_rank = TF_ORDER_29[m.timeframe]
        for sym in sorted(m.assets_data):
            _, bars = m.assets_data[sym]
            pq = m.qvol_by_sym[sym]
            atrs = m.atr_by_sym[sym]
            for bi, b in enumerate(bars):
                ots = b.timestamp_ms
                cts = b.close_timestamp_ms
                if bar_start_ms is not None and ots < bar_start_ms:
                    continue
                if bar_end_ms_exclusive is not None and cts > bar_end_ms_exclusive:
                    continue
                event_ts_set.add(ots)
                event_ts_set.add(cts)
                bars_open_by_ts.setdefault(ots, {})[(m.champion_id, sym)] = (bi, b)
                bars_close_by_ts.setdefault(cts, {})[(m.champion_id, sym)] = (bi, b)
                mo = b.mark_open if b.mark_open is not None else b.open
                mc = b.mark_close if b.mark_close is not None else b.close
                om = open_mark_by_ts_sym.setdefault(ots, {})
                if sym not in om or tf_rank < om[sym][0]:
                    om[sym] = (tf_rank, mo)
                cm = close_mark_by_ts_sym.setdefault(cts, {})
                if sym not in cm or tf_rank < cm[sym][0]:
                    cm[sym] = (tf_rank, mc)

            for sig in m.signals_by_sym.get(sym, ()):
                si = sig.signal_bar_index
                if not (0 <= si < len(bars) - 1):
                    continue
                sig_bar = bars[si]
                if bar_start_ms is not None and sig_bar.timestamp_ms < bar_start_ms:
                    continue
                if bar_end_ms_exclusive is not None and (
                    sig_bar.close_timestamp_ms >= bar_end_ms_exclusive
                ):
                    continue
                swing_lvl: float | None = None
                if m.stop_override == "swing5_cap_3atr":
                    lo_i = max(0, si - 4)
                    wslice = bars[lo_i : si + 1]
                    swing_lvl = (
                        min(x.low for x in wslice)
                        if sig.side == "LONG"
                        else max(x.high for x in wslice)
                    )
                score_v = pq[si + 1] - pq[max(0, si - lookback + 1)]
                eb = 1 if sig.order_type == "MARKET_NEXT_OPEN" else sig.expiry_bars
                arms_by_close_ts.setdefault(sig_bar.close_timestamp_ms, []).append(
                    _PortArmedOrd29(
                        champion_id=m.champion_id,
                        timeframe=m.timeframe,
                        symbol=sym,
                        sig=sig,
                        armed_close_ts=sig_bar.close_timestamp_ms,
                        expiry_idx=si + eb,
                        atr_val=atrs[si],
                        score_vol24h=score_v,
                        swing_level=swing_lvl,
                        exit_mode=m.exit_mode,
                        stop_override=m.stop_override,
                    )
                )

    cash = profile.capital_usdt
    peak_eq = cash
    max_dd_pct = 0.0
    open_positions: list[_PortOpenPos29] = []
    pos_entry_eq: dict[int, float] = {}
    armed_orders: list[_PortArmedOrd29] = []
    closed_trades: list[ClosedTrade27] = []
    trades_by_member: Counter[str] = Counter()
    rej: Counter[str] = Counter()
    liqs = 0
    liqs_by_side: Counter[str] = Counter()
    cap_scaled_count = 0
    latest_mark_close: dict[str, float] = {}

    def _close_leg(
        p: _PortOpenPos29, leg_qty: float, raw_px: float, exit_ts: int, *, is_liq: bool = False
    ) -> None:
        nonlocal cash, liqs
        if leg_qty <= 0.0:
            return
        exec_px = (
            raw_px
            if is_liq
            else (
                raw_px * (1.0 - exit_slip_rate)
                if p.side == "LONG"
                else raw_px * (1.0 + exit_slip_rate)
            )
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
            eq_entry = pos_entry_eq.pop(id(p), profile.capital_usdt)
            risk_frac = (
                min(1.0, p.initial_risk_usdt / eq_entry)
                if eq_entry > 0.0 and p.initial_risk_usdt > 0.0
                else 0.0
            )
            trades_by_member[p.champion_id] += 1
            closed_trades.append(
                ClosedTrade27(
                    symbol=p.symbol,
                    side=p.side,
                    entry_ts=p.entry_ts,
                    exit_ts=exit_ts,
                    net_pnl_usdt=total_net,
                    r_multiple=rm,
                    initial_risk_usdt=p.initial_risk_usdt,
                    equity_at_entry=eq_entry,
                    risk_fraction=risk_frac,
                    stress_001_net_usdt=st01,
                    stress_003_net_usdt=st03,
                    is_liquidation=is_liq,
                )
            )

    for ts in sorted(event_ts_set):
        close_map = bars_close_by_ts.get(ts, {})
        if close_map:
            for sym, (_, mc) in close_mark_by_ts_sym.get(ts, {}).items():
                latest_mark_close[sym] = mc
        new_arms = arms_by_close_ts.get(ts)
        if not open_positions and not armed_orders and not new_arms:
            continue

        if close_map and open_positions:
            still: list[_PortOpenPos29] = []
            for pos in open_positions:
                entry_pair = close_map.get((pos.champion_id, pos.symbol))
                if entry_pair is None or pos.entry_bar_open_ts >= ts:
                    still.append(pos)
                    continue
                cur_idx, bar = entry_pair
                m = member_map[pos.champion_id]
                ct = m.assets_data[pos.symbol][0]
                a_val = m.atr_by_sym[pos.symbol][cur_idx]
                intrabar = pos.intrabar_entry_ts == bar.timestamp_ms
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
                    pqty = floor_qty_to_lot(pos.open_qty * pos.partial_fraction, ct.lot_size)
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
                        if pos.move_be_on_partial:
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

                if pos.trailing_atr_mult is not None and pos.open_qty > 0.0:
                    upd = update_trailing_stop_price(
                        side=pos.side,
                        current_stop_price=pos.stop_price,
                        reference_close=bar.close,
                        atr_value=a_val,
                        trailing_atr_multiplier=pos.trailing_atr_mult,
                        tick_size=ct.tick_size,
                    )
                    if (pos.side == "LONG" and upd > pos.stop_price) or (
                        pos.side == "SHORT" and upd < pos.stop_price
                    ):
                        pos.stop_price = upd
                still.append(pos)
            open_positions = still

        if close_map and open_positions:
            mtm_eq = cash + sum(
                p.margin_usdt
                + (
                    (latest_mark_close[p.symbol] - p.entry_price)
                    if p.side == "LONG"
                    else (p.entry_price - latest_mark_close[p.symbol])
                )
                * p.open_qty
                if p.symbol in latest_mark_close
                else p.margin_usdt
                for p in open_positions
            )
            if mtm_eq > peak_eq:
                peak_eq = mtm_eq
            elif peak_eq > 0.0:
                max_dd_pct = max(max_dd_pct, 100.0 * (peak_eq - mtm_eq) / peak_eq)
        elif close_map:
            if cash > peak_eq:
                peak_eq = cash
            elif peak_eq > 0.0:
                max_dd_pct = max(max_dd_pct, 100.0 * (peak_eq - cash) / peak_eq)

        if new_arms:
            armed_orders.extend(new_arms)

        open_map = bars_open_by_ts.get(ts, {})
        if armed_orders and open_map:
            ordered = sorted(
                armed_orders,
                key=lambda o: (o.armed_close_ts, -o.score_vol24h, o.symbol, o.champion_id),
            )
            next_armed: list[_PortArmedOrd29] = []
            open_syms = {p.symbol for p in open_positions}
            om_ts = open_mark_by_ts_sym.get(ts, {})

            for ord_req in ordered:
                entry_pair = open_map.get((ord_req.champion_id, ord_req.symbol))
                if entry_pair is None:
                    next_armed.append(ord_req)
                    continue
                cur_idx, bar = entry_pair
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
                    if cur_idx < ord_req.expiry_idx:
                        next_armed.append(ord_req)
                    continue
                if len(open_positions) >= profile.max_simultaneous_positions:
                    rej["MAX_POSITIONS_REACHED"] += 1
                    continue
                if ord_req.symbol in open_syms:
                    rej["ALREADY_OPEN_SYMBOL"] += 1
                    continue

                m = member_map[ord_req.champion_id]
                ct = m.assets_data[ord_req.symbol][0]
                entry_px = (
                    raw_fill * (1.0 + entry_slip_rate)
                    if sig.side == "LONG"
                    else raw_fill * (1.0 - entry_slip_rate)
                )
                exit_cfg = ord_req.exit_mode.to_exit_config(ord_req.timeframe)
                try:
                    if ord_req.stop_override == "swing5_cap_3atr":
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

                cur_eq = cash
                for p in open_positions:
                    ref_m = (
                        om_ts[p.symbol][1]
                        if p.symbol in om_ts
                        else latest_mark_close.get(p.symbol)
                    )
                    if ref_m is None:
                        cur_eq += p.margin_usdt
                    else:
                        upnl = (
                            (ref_m - p.entry_price)
                            if p.side == "LONG"
                            else (p.entry_price - ref_m)
                        ) * p.open_qty
                        cur_eq += p.margin_usdt + upnl

                free_cash = max(0.0, cash)
                eff_eq = max(0.0, cur_eq)
                eff_avail_margin = free_cash * max_margin_fraction_of_cash

                if max_notional_equity_mult is not None and eff_eq > 0.0:
                    aligned_entry = round_price_to_tick(entry_px, ct.tick_size, mode="nearest")
                    if aligned_entry > 0.0:
                        eff_lev = min(profile.initial_leverage, ct.max_leverage)
                        friction = costs.one_way_friction_rate()
                        eff_entry_s = (
                            aligned_entry * (1.0 + friction)
                            if sig.side == "LONG"
                            else aligned_entry * max(1e-9, 1.0 - friction)
                        )
                        margin_per_unit = (eff_entry_s / eff_lev) + (
                            eff_entry_s * costs.effective_taker_fee(ct)
                        )
                        max_qty_notional = (eff_eq * max_notional_equity_mult) / aligned_entry
                        eff_avail_margin = min(
                            eff_avail_margin, max_qty_notional * margin_per_unit
                        )

                open_risk = sum(p.risk_usdt for p in open_positions)
                uncapped = size_position(
                    side=sig.side,
                    entry_price=entry_px,
                    stop_price=stop_px,
                    equity_usdt=eff_eq,
                    available_margin_usdt=free_cash,
                    open_positions_count=len(open_positions),
                    current_open_risk_usdt=open_risk,
                    profile=profile,
                    contract=ct,
                    cost_config=costs,
                    entry_is_maker=False,
                )
                sizing = size_position(
                    side=sig.side,
                    entry_price=entry_px,
                    stop_price=stop_px,
                    equity_usdt=eff_eq,
                    available_margin_usdt=eff_avail_margin,
                    open_positions_count=len(open_positions),
                    current_open_risk_usdt=open_risk,
                    profile=profile,
                    contract=ct,
                    cost_config=costs,
                    entry_is_maker=False,
                )
                if not sizing.approved:
                    rej[sizing.rejection_reason or "REJECTED"] += 1
                    continue
                if uncapped.approved and sizing.qty < uncapped.qty:
                    cap_scaled_count += 1

                efee = abs(entry_px * sizing.qty) * TAKER_FEE
                if cash < sizing.required_margin_usdt + efee:
                    rej["NO_AVAILABLE_MARGIN"] += 1
                    continue
                cash -= sizing.required_margin_usdt + efee
                pos = _PortOpenPos29(
                    champion_id=ord_req.champion_id,
                    timeframe=ord_req.timeframe,
                    symbol=ord_req.symbol,
                    side=sig.side,
                    entry_bar_open_ts=bar.timestamp_ms,
                    entry_ts=bar.timestamp_ms if vg else (bar.timestamp_ms + 1),
                    entry_price=entry_px,
                    initial_qty=sizing.qty,
                    open_qty=sizing.qty,
                    margin_usdt=sizing.required_margin_usdt,
                    stop_price=stop_px,
                    partial_px=part_px,
                    partial_fraction=exit_cfg.partial_exit_fraction,
                    move_be_on_partial=exit_cfg.move_stop_to_breakeven_on_partial,
                    target_px=tp_px,
                    trailing_atr_mult=exit_cfg.trailing_atr_multiplier,
                    liq_px=sizing.liquidation_price,
                    entry_fee=efee,
                    initial_risk_usdt=sizing.estimated_risk_usdt,
                    risk_usdt=sizing.estimated_risk_usdt,
                    intrabar_entry_ts=(
                        bar.timestamp_ms if (sig.order_type == "STOP_ENTRY" and not vg) else -1
                    ),
                )
                pos_entry_eq[id(pos)] = eff_eq
                open_positions.append(pos)
                open_syms.add(ord_req.symbol)
            armed_orders = next_armed

    cap = profile.capital_usdt
    out_top3 = analyze_top3_outliers(closed_trades, capital_usdt=cap, remove_k=3)
    members_str = ",".join(f"{mid}:{trades_by_member.get(mid, 0)}" for mid in member_map)

    def _side_stats(label: str, recs: list[ClosedTrade27]) -> dict[str, Any]:
        nt = len(recs)
        pnls = [t.net_pnl_usdt for t in recs]
        rs = [t.r_multiple for t in recs]
        st01 = sum(t.stress_001_net_usdt for t in recs)
        st03 = sum(t.stress_003_net_usdt for t in recs)
        wins = sum(1 for v in pnls if v > 0.0)
        net = sum(pnls)
        is_tot = label == "TOTAL"
        return {
            "side_slice": label,
            "trades_closed": nt,
            "insufficient_evidence": nt < 30,
            "win_rate_pct": round(100.0 * wins / nt, 2) if nt else 0.0,
            "net_return_usdt": round(net, 4),
            "net_return_pct": round(100.0 * net / cap, 2),
            "profit_factor": _calc_pf(pnls),
            "expectancy_r": round(sum(rs) / nt, 4) if nt else 0.0,
            "stress_001_net_pct": round(100.0 * st01 / cap, 2),
            "stress_003_net_pct": round(100.0 * st03 / cap, 2),
            "max_drawdown_pct": round(max_dd_pct, 2) if is_tot else None,
            "liquidations": liqs if is_tot else liqs_by_side.get(label, 0),
            "cap_scaled_count": cap_scaled_count if is_tot else None,
            "rej_maxP": rej.get("MAX_POSITIONS_REACHED", 0) if is_tot else None,
            "rej_symBusy": rej.get("ALREADY_OPEN_SYMBOL", 0) if is_tot else None,
            "rej_minQ": rej.get("BELOW_MIN_QTY", 0) if is_tot else None,
            "rej_minN": rej.get("BELOW_MIN_NOTIONAL", 0) if is_tot else None,
            "rej_liqS": rej.get("STOP_BEYOND_LIQUIDATION", 0) if is_tot else None,
            "rej_noM": rej.get("NO_AVAILABLE_MARGIN", 0) if is_tot else None,
            "top3_sum_usdt": out_top3["top3_sum_usdt"] if is_tot else None,
            "top3_share_of_net_pct": out_top3["top3_share_of_net_pct"] if is_tot else None,
            "no_top3_net_pct": out_top3["no_top3_net_pct"] if is_tot else None,
            "no_top3_profit_factor": out_top3["no_top3_profit_factor"] if is_tot else None,
            "delta_ret_top3_pct": out_top3["delta_ret_pct"] if is_tot else None,
            "delta_pf_top3": out_top3["delta_pf"] if is_tot else None,
            "trades_by_member": members_str if is_tot else None,
        }

    return {
        "rows": [
            _side_stats("TOTAL", closed_trades),
            _side_stats("LONG", [t for t in closed_trades if t.side == "LONG"]),
            _side_stats("SHORT", [t for t in closed_trades if t.side == "SHORT"]),
        ],
        "trades": closed_trades,
    }


def _fmt_pf(val: Any) -> str:
    return "n/a" if val is None else f"{float(val):.2f}"


def _fmt_pct_opt(val: Any) -> str:
    return "n/a" if val is None else f"{float(val):.1f}%"


def _write_readme(
    output_dir: Path,
    manifest: dict[str, Any],
    slip_rows: list[dict[str, Any]],
    wf_sub_rows: list[dict[str, Any]],
    wf_sum_rows: list[dict[str, Any]],
    mc_rows: list[dict[str, Any]],
) -> None:
    lines = [
        "# Lote Empírico 31 — Comparativo PORT_ALL_4 vs PORT_ALL_6 e MAX_NOTIONAL_1_5X_EQUITY",
        "",
        f"- **Gerado em (UTC):** `{manifest['generated_at_utc']}`",
        f"- **Commit SHA:** `{manifest['git_commit_sha']}`",
        f"- **Fonte de cache:** `{manifest['cache_source']}` (`_forbid_http`, 0 chamadas API)",
        "- **Configuração:** timestamp UTC real, `taker_taker`, `5x` isolado, `2` slots, "
        "`CAP_MARGIN_50PCT`, máx. `1` pos./símbolo, `tie_breaker=\"volume_24h\"`",
        f"- **Monte Carlo:** `{manifest['mc_iterations']}` iter., seed `{manifest['mc_seed']}`",
        "- **Trava:** `LIVE_TRADING_ENABLED = False`",
        "",
    ]

    mc_idx = {
        (r["portfolio_id"], r["slip_scenario"], r["window_id"], r["profile_id"]): r
        for r in mc_rows
    }

    for pid in ("reference_50_5x", "reference_20_5x"):
        lines.extend(
            [
                f"## Comparação de Carteiras (`SLIP_1X` / `SLIP_2X` / `SLIP_3X`, `{pid}`)",
                "",
                (
                    "| Carteira | Slip | Janela | Trades | WR% | Ret% | PF | E[R] | DD% | Liq | "
                    "St03% | Top-3 % | Sem T3 Ret% (PF) | scaled | L / S Ret% |"
                ),
                "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for r in slip_rows:
            if r["profile_id"] != pid or r["side_slice"] != "TOTAL":
                continue
            lrow = next(
                x
                for x in slip_rows
                if x["profile_id"] == pid
                and x["portfolio_id"] == r["portfolio_id"]
                and x["slip_scenario"] == r["slip_scenario"]
                and x["window_id"] == r["window_id"]
                and x["side_slice"] == "LONG"
            )
            srow = next(
                x
                for x in slip_rows
                if x["profile_id"] == pid
                and x["portfolio_id"] == r["portfolio_id"]
                and x["slip_scenario"] == r["slip_scenario"]
                and x["window_id"] == r["window_id"]
                and x["side_slice"] == "SHORT"
            )
            fl = "*" if r["insufficient_evidence"] else ""
            lines.append(
                f"| `{r['portfolio_id']}` | `{r['slip_scenario']}` | `{r['window_id']}` | "
                f"{r['trades_closed']}{fl} | {r['win_rate_pct']:.1f}% | "
                f"{r['net_return_pct']:+.2f}% | {_fmt_pf(r['profit_factor'])} | "
                f"{r['expectancy_r']:+.3f} | {r['max_drawdown_pct']:.2f}% | {r['liquidations']} | "
                f"{r['stress_003_net_pct']:+.2f}% | {_fmt_pct_opt(r['top3_share_of_net_pct'])} | "
                f"{r['no_top3_net_pct']:+.2f}% ({_fmt_pf(r['no_top3_profit_factor'])}) | "
                f"{r['cap_scaled_count']} | "
                f"{lrow['net_return_pct']:+.1f}%/{srow['net_return_pct']:+.1f}% |"
            )
        lines.append("")

        lines.extend(
            [
                f"## Walk-Forward em 3 Sub-janelas (`SLIP_1X`, `{pid}`)",
                "",
                (
                    "| Carteira | Janela | P1 Ret% (tr/WR/PF/E[R]/DD) | "
                    "P2 Ret% (tr/WR/PF/E[R]/DD) | P3 Ret% (tr/WR/PF/E[R]/DD) | +Sub (%) |"
                ),
                "|---|---|---:|---:|---:|---:|",
            ]
        )
        for s in wf_sum_rows:
            if s["profile_id"] != pid:
                continue
            subs = sorted(
                (
                    r
                    for r in wf_sub_rows
                    if r["profile_id"] == pid
                    and r["portfolio_id"] == s["portfolio_id"]
                    and r["window_id"] == s["window_id"]
                ),
                key=lambda r: int(r["sub_index"]),
            )
            cells = []
            for r in subs:
                fl = "*" if r["insufficient_evidence"] else ""
                cells.append(
                    f"{r['net_return_pct']:+.2f}% ({r['trades_closed']}{fl}/"
                    f"{r['win_rate_pct']:.1f}%/{_fmt_pf(r['profit_factor'])}/"
                    f"{r['expectancy_r']:+.2f}/{r['max_drawdown_pct']:.2f}%)"
                )
            lines.append(
                f"| `{s['portfolio_id']}` | `{s['window_id']}` | "
                f"{cells[0]} | {cells[1]} | {cells[2]} | "
                f"{s['positive_subperiods_count']}/3 ({s['positive_subperiods_pct']:.1f}%) |"
            )
        lines.append("")

        lines.extend(
            [
                f"## Monte Carlo (`{manifest['mc_iterations']}` iter., seed "
                f"`{manifest['mc_seed']}`, `{pid}`)",
                "",
                (
                    "| Carteira | Slip | Janela | Trades | Ret p5% | Ret p50% | Ret p95% | "
                    "DD p50% | DD p95% | DD p99% | P(DD>=30%) | P(DD>=50%) |"
                ),
                "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for r in slip_rows:
            if r["profile_id"] != pid or r["side_slice"] != "TOTAL":
                continue
            mc = mc_idx[(r["portfolio_id"], r["slip_scenario"], r["window_id"], pid)]
            fl = "*" if mc["insufficient_evidence"] else ""
            lines.append(
                f"| `{mc['portfolio_id']}` | `{mc['slip_scenario']}` | `{mc['window_id']}` | "
                f"{mc['trades_closed']}{fl} | {mc['ret_p5_pct']:+.2f}% | "
                f"{mc['ret_p50_pct']:+.2f}% | {mc['ret_p95_pct']:+.2f}% | "
                f"{mc['dd_p50_pct']:.2f}% | {mc['dd_p95_pct']:.2f}% | {mc['dd_p99_pct']:.2f}% | "
                f"{mc['prob_dd_ge_30_pct']:.2f}% | {mc['prob_dd_ge_50_pct']:.2f}% |"
            )
        lines.append("")

    lines.append("_`*` indica `insufficient_evidence` (`< 30` trades fechados)._")
    (output_dir / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_batch31_port_all_6_study(
    *,
    cache_dir: Path,
    output_dir: Path,
    cache_source_label: str = "batch13-shard-0..4 (Run 52400568469)",
    mc_iterations: int = DEFAULT_MC_ITERATIONS_31,
    mc_seed: int = DEFAULT_MC_SEED_31,
    n_subperiods: int = DEFAULT_SUBPERIODS_31,
) -> dict[str, Any]:
    """Executa o Lote Empírico 31 100% offline (`_forbid_http`)."""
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

    needed_tfs: tuple[Batch29Tf, ...] = ("2H", "4H", "6H", "8H")
    slip_rows: list[dict[str, Any]] = []
    wf_sub_rows: list[dict[str, Any]] = []
    wf_sum_rows: list[dict[str, Any]] = []
    mc_rows: list[dict[str, Any]] = []

    for win in BATCH13_WINDOWS:
        print(f"[Lote 31] Carregando cache {win.window_id}...", flush=True)
        assets_tf, macro_map, atr_tf, qvol_tf = _load_window_tf_data_29(
            api, contracts, win.start_ms, win.end_ms, needed_tfs
        )
        sub_bounds = split_window_subperiods(win.start_ms, win.end_ms, n_subperiods=n_subperiods)
        sig_cache: dict[tuple[str, Batch29Tf, SideMode], dict[str, list[EntrySignal]]] = {}

        def _get_sigs(
            tid: str,
            tf: Batch29Tf,
            sm: SideMode,
            _cache: dict[tuple[str, Batch29Tf, SideMode], dict[str, list[EntrySignal]]] = sig_cache,
            _assets: dict[Batch29Tf, dict[str, tuple[Any, Any]]] = assets_tf,
            _macro: dict[str, Any] = macro_map,
        ) -> dict[str, list[EntrySignal]]:
            key = (tid, tf, sm)
            if key not in _cache:
                smap: dict[str, list[EntrySignal]] = {}
                for sym, (_, bars) in _assets[tf].items():
                    raw_e, _ = generate_strategy_signals(
                        strategy_id=tid,
                        bars=bars,
                        side_mode=sm,
                        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                        exit_config=ExitManagementConfig(
                            target_r_multiple=2.0, allow_signal_exit=False
                        ),
                    )
                    smap[sym] = apply_causal_filter(
                        raw_e, bars, _macro[sym], "4H_EMA200_CAUSAL"
                    )
                _cache[key] = smap
            return _cache[key]

        base_members: list[PortfolioMember29] = []
        for cid in PORT_ALL_4_MEMBER_IDS:
            ch = _CHAMPIONS_BY_ID[cid]
            base_members.append(
                PortfolioMember29(
                    champion_id=ch.champion_id,
                    timeframe=ch.timeframe,
                    exit_mode=ch.exit_mode,
                    stop_override=ch.stop_override,
                    assets_data=assets_tf[ch.timeframe],
                    signals_by_sym=_get_sigs(ch.strategy_id, ch.timeframe, ch.side_mode),
                    atr_by_sym=atr_tf[ch.timeframe],
                    qvol_by_sym=qvol_tf[ch.timeframe],
                )
            )
        m_c01 = PortfolioMember29(
            champion_id="C01_LONG_8H",
            timeframe="8H",
            exit_mode=_FIXED_2R_SPEC,
            stop_override="native",
            assets_data=assets_tf["8H"],
            signals_by_sym=_get_sigs("C01", "8H", "LONG"),
            atr_by_sym=atr_tf["8H"],
            qvol_by_sym=qvol_tf["8H"],
        )
        m_s54 = PortfolioMember29(
            champion_id="S54_LONG_8H",
            timeframe="8H",
            exit_mode=_FIXED_2R_SPEC,
            stop_override="native",
            assets_data=assets_tf["8H"],
            signals_by_sym=_get_sigs("S54", "8H", "LONG"),
            atr_by_sym=atr_tf["8H"],
            qvol_by_sym=qvol_tf["8H"],
        )

        port_specs: tuple[tuple[str, list[PortfolioMember29], float | None], ...] = (
            ("PORT_ALL_4", base_members, None),
            ("PORT_ALL_4_PLUS_C01", [*base_members, m_c01], None),
            ("PORT_ALL_4_PLUS_S54", [*base_members, m_s54], None),
            ("PORT_ALL_6", [*base_members, m_c01, m_s54], None),
            ("PORT_ALL_6_NOTIONAL_1_5X", [*base_members, m_c01, m_s54], 1.5),
        )

        for port_id, members, not_cap in port_specs:
            for prof in profiles:
                # 1) Walk-forward em 3 sub-períodos (SLIP_1X)
                pos_cnt = 0
                sub_rets: list[float] = []
                sub_dds: list[float] = []
                sub_trades = 0
                any_insuff = False
                for idx_s, (s_ms, e_ms, sub_label) in enumerate(sub_bounds, start=1):
                    sub_sim = simulate_batch31_portfolio(
                        members=members,
                        profile=prof,
                        max_margin_fraction_of_cash=BASELINE_MARGIN_FRACTION,
                        max_notional_equity_mult=not_cap,
                        exit_slip_mult=1.0,
                        bar_start_ms=s_ms,
                        bar_end_ms_exclusive=e_ms,
                    )
                    st = sub_sim["rows"][0]
                    is_pos = float(st["net_return_pct"]) > 0.0
                    if is_pos:
                        pos_cnt += 1
                    if st["insufficient_evidence"]:
                        any_insuff = True
                    sub_rets.append(float(st["net_return_pct"]))
                    sub_dds.append(float(st["max_drawdown_pct"]))
                    sub_trades += int(st["trades_closed"])
                    wf_sub_rows.append(
                        {
                            "window_id": win.window_id,
                            "portfolio_id": port_id,
                            "profile_id": prof.id,
                            "sub_index": idx_s,
                            "sub_label": sub_label,
                            "sub_start_utc": _ms_to_iso_utc(s_ms),
                            "sub_end_utc": _ms_to_iso_utc(e_ms),
                            **st,
                            "is_positive": is_pos,
                        }
                    )
                wf_sum_rows.append(
                    {
                        "window_id": win.window_id,
                        "portfolio_id": port_id,
                        "profile_id": prof.id,
                        "positive_subperiods_count": pos_cnt,
                        "total_subperiods": n_subperiods,
                        "positive_subperiods_pct": round(100.0 * pos_cnt / n_subperiods, 2),
                        "min_sub_ret_pct": round(min(sub_rets), 2) if sub_rets else 0.0,
                        "max_sub_ret_pct": round(max(sub_rets), 2) if sub_rets else 0.0,
                        "max_sub_dd_pct": round(max(sub_dds), 2) if sub_dds else 0.0,
                        "total_sub_trades": sub_trades,
                        "any_sub_insufficient_evidence": any_insuff,
                    }
                )

                # 2) Slippage SLIP_1X/2X/3X + Funding 0.01%/0.03% + Outliers + MC (10.000 iter.)
                for slip_label, slip_mult in SLIP_SCENARIOS_31:
                    sim = simulate_batch31_portfolio(
                        members=members,
                        profile=prof,
                        max_margin_fraction_of_cash=BASELINE_MARGIN_FRACTION,
                        max_notional_equity_mult=not_cap,
                        exit_slip_mult=slip_mult,
                    )
                    for srow in sim["rows"]:
                        slip_rows.append(
                            {
                                "window_id": win.window_id,
                                "portfolio_id": port_id,
                                "slip_scenario": slip_label,
                                "exit_slip_mult": slip_mult,
                                "max_notional_equity_mult": not_cap,
                                "profile_id": prof.id,
                                **srow,
                            }
                        )
                    tot = sim["rows"][0]
                    mc = run_monte_carlo_r_bootstrap(
                        sim["trades"],
                        nominal_risk_pct=prof.max_risk_per_trade_pct,
                        iterations=mc_iterations,
                        seed=mc_seed,
                    )
                    mc_rows.append(
                        {
                            "window_id": win.window_id,
                            "portfolio_id": port_id,
                            "slip_scenario": slip_label,
                            "profile_id": prof.id,
                            "base_net_return_pct": tot["net_return_pct"],
                            "base_max_dd_pct": tot["max_drawdown_pct"],
                            **mc,
                        }
                    )
            print(f"[Lote 31] {win.window_id} | {port_id} concluído.", flush=True)

    write_csv(output_dir / "portfolio_slippage_comparison.csv", slip_rows)
    write_csv(output_dir / "portfolio_wf_subperiods.csv", wf_sub_rows)
    write_csv(output_dir / "portfolio_wf_summary.csv", wf_sum_rows)
    write_csv(output_dir / "portfolio_monte_carlo.csv", mc_rows)
    (output_dir / "results.json").write_text(
        json.dumps(
            {
                "portfolio_slippage_comparison": slip_rows,
                "portfolio_wf_subperiods": wf_sub_rows,
                "portfolio_wf_summary": wf_sum_rows,
                "portfolio_monte_carlo": mc_rows,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    manifest = {
        "batch": "lote_empirico_31_port_all_6",
        "git_commit_sha": resolve_git_commit_sha(),
        "generated_at_utc": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "bitget_api_calls": 0,
        "cache_source": cache_source_label,
        "holdout_unlocked": False,
        "baseline_rule": "CAP_MARGIN_50PCT",
        "mc_iterations": mc_iterations,
        "mc_seed": mc_seed,
        "n_subperiods": n_subperiods,
        "portfolios": list(PORTFOLIO_ORDER_31),
        "slip_scenarios": [s[0] for s in SLIP_SCENARIOS_31],
        "windows": [w.window_id for w in BATCH13_WINDOWS],
        "profiles": [p.id for p in profiles],
        "caveats": list(BATCH31_CAVEATS),
        "counts": {
            "portfolio_simulations": len(slip_rows) // 3,
            "slip_rows": len(slip_rows),
            "wf_subperiod_runs": len(wf_sub_rows),
            "wf_summary_rows": len(wf_sum_rows),
            "mc_rows": len(mc_rows),
            "total_liquidations": sum(
                int(r["liquidations"]) for r in slip_rows if r["side_slice"] == "TOTAL"
            ),
        },
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    _write_readme(output_dir, manifest, slip_rows, wf_sub_rows, wf_sum_rows, mc_rows)
    return manifest
