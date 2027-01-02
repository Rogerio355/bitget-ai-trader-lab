"""Lote Empírico 29 — Varredura de Novos Templates (1H, 8H, 12H, 1D) e Impacto no PORT_ALL_4.

Estudo 100% offline (`_forbid_http`) sobre o cache local SHA-256 do Lote 13
(`W1_2025_2026_BEAR_MIX` e `W2_2024_BULL_MIX`, zero imputação).
Configuração padrão: timestamp UTC real (`armed_close_ts`), `taker_taker`, `5x` isolado,
`2` slots globais, `CAP_MARGIN_50PCT`, máx. `1` posição por símbolo e
`tie_breaker="volume_24h"` nas bancas `reference_50_5x` e `reference_20_5x`.

Universo de templates:
- Catálogo completo de 122 templates.
- Excluídos (10 templates já promovidos a scanner):
  `C43`, `C05`, `C09`, `C34`, `C35`, `C51`, `S14`, `S32`, `S43`, `S60`.
- Pulados explicitamente (5 templates MTF sem série HTF acima de 4H no cache):
  `S67`, `S68`, `S69`, `S70`, `S71`.
- Avaliados: `107` templates não-MTF × `4` timeframes (`1H`, `8H`, `12H`, `1D`,
  agregados estritamente de barras 1H fechadas em UTC) × `3` modos (`LONG_AND_SHORT`,
  `LONG`, `SHORT`) = `1.284` combinações por janela/banca (`fixed_2_0r`, stop ATR 2.0x,
  filtro causal `4H_EMA200_CAUSAL`).

Gate de sobreviventes (em `reference_50_5x`):
- `trades >= 30` em `W1` e `W2`
- `Ret% > 0` sob estresse de funding `0,03%/8h` em `W1` e `W2`
- `PF >= 1.25` em `W1` e `W2`
- `Max DD <= 30%` em `W1` e `W2`

Impacto no portfólio:
- Top-5 sobreviventes distintos por `template_id` (em `reference_50_5x`) adicionados
  individualmente ao `PORT_ALL_4` do Lote 28 (`C43_LS_2R` 2H + `C05_LONG_HYBRID_SWING5` 4H
  + `S32_LS_HYBRID` 6H + `S14_LS_2R` 6H).

Trava rígida: `LIVE_TRADING_ENABLED = False`, zero API keys e zero alteração nos 17 scanners.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor, as_completed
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
from bitget_lab.research.batch4_market_wide import _MTF_STRATEGY_IDS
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
from bitget_lab.research.batch16_long_ltf import _load_long_strategy_ids
from bitget_lab.research.batch23_confluences_exits import (
    StopOverride,
    _calc_pf,
    _forbid_http,
    compute_swing5_structural_stop,
)
from bitget_lab.research.batch25_liquidation_shield import BATCH25_CHAMPIONS, Batch25ChampionSpec
from bitget_lab.research.batch27_walkforward_mc import ClosedTrade27, analyze_top3_outliers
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

Batch29Tf = Literal["1H", "2H", "4H", "6H", "8H", "12H", "1D"]
ScanTf29 = Literal["1H", "8H", "12H", "1D"]

SCAN_TIMEFRAMES_29: tuple[ScanTf29, ...] = ("1H", "8H", "12H", "1D")
SCAN_SIDE_MODES_29: tuple[SideMode, ...] = ("LONG_AND_SHORT", "LONG", "SHORT")

EXCLUDED_PROMOTED_TEMPLATES: frozenset[str] = frozenset(
    {"C43", "C05", "C09", "C34", "C35", "C51", "S14", "S32", "S43", "S60"}
)

HOURS_BY_TF_29: dict[Batch29Tf, int] = {
    "1H": 1,
    "2H": 2,
    "4H": 4,
    "6H": 6,
    "8H": 8,
    "12H": 12,
    "1D": 24,
}
BARS_PER_24H_29: dict[Batch29Tf, int] = {tf: 24 // hrs for tf, hrs in HOURS_BY_TF_29.items()}
TF_ORDER_29: dict[Batch29Tf, int] = {
    "1H": 0,
    "2H": 1,
    "4H": 2,
    "6H": 3,
    "8H": 4,
    "12H": 5,
    "1D": 6,
}
MIN_BARS_BY_TF_29: dict[Batch29Tf, int] = {
    "1H": 100,
    "2H": 50,
    "4H": 50,
    "6H": 50,
    "8H": 50,
    "12H": 50,
    "1D": 30,
}

BASELINE_MARGIN_FRACTION = 0.50
_FIXED_2R_SPEC = ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0)

_CHAMPIONS_BY_ID: dict[str, Batch25ChampionSpec] = {c.champion_id: c for c in BATCH25_CHAMPIONS}
PORT_ALL_4_MEMBER_IDS: tuple[str, ...] = (
    "C43_LS_2R",
    "C05_LONG_HYBRID_SWING5",
    "S32_LS_HYBRID",
    "S14_LS_2R",
)

BATCH29_CAVEATS: tuple[str, ...] = (
    "offline_cache_only: zero chamadas HTTP (`_forbid_http`); cache SHA-256 do Lote 13 "
    "(batch13-shard-0..4, Run 52400568469).",
    "zero_imputation: INITUSDT, HOMEUSDT e SKYAIUSDT inexistem em W2_2024_BULL_MIX (17 moedas).",
    "excluded_promoted_templates: C43, C05, C09, C34, C35, C51, S14, S32, S43 e S60 excluídos "
    "por já estarem promovidos a scanners ativos.",
    "mtf_skipped: S67, S68, S69, S70 e S71 pulados por ausência de série HTF acima de 4H no cache.",
    "utc_clock_ordering: todas as simulações usam timestamp UTC real (`armed_close_ts`), "
    "`taker_taker`, 5x isolado, 2 slots globais, máx. 1 posição/símbolo, `CAP_MARGIN_50PCT` "
    "e `tie_breaker=\"volume_24h\"`.",
    "gate_survivors: avaliado em `reference_50_5x` (`trades>=30`, `St03>0`, `PF>=1.25`, `DD<=30%` "
    "em W1 e W2); Top-5 seleciona templates distintos priorizando maior `min(W1, W2)` sob St03.",
    "standardized_baseline_exit: varredura individual usa `fixed_2_0r`, stop ATR 2.0x e filtro "
    "causal `4H_EMA200_CAUSAL` (sem recalibração por moeda).",
)


def get_batch29_templates() -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """Retorna `(avaliáveis, excluídos_promovidos, pulados_mtf)` do catálogo de 122 templates."""
    all_ids = _load_long_strategy_ids()
    promoted = tuple(s for s in all_ids if s in EXCLUDED_PROMOTED_TEMPLATES)
    skipped_mtf = tuple(
        s for s in all_ids if s in _MTF_STRATEGY_IDS and s not in EXCLUDED_PROMOTED_TEMPLATES
    )
    kept = tuple(
        s
        for s in all_ids
        if s not in EXCLUDED_PROMOTED_TEMPLATES and s not in _MTF_STRATEGY_IDS
    )
    return kept, promoted, skipped_mtf


@dataclass(frozen=True)
class PortfolioMember29:
    champion_id: str
    timeframe: Batch29Tf
    exit_mode: ExitModeSpec
    stop_override: StopOverride
    assets_data: dict[str, tuple[ContractSpec, Sequence[OHLCVBar]]]
    signals_by_sym: dict[str, Sequence[EntrySignal]]
    atr_by_sym: dict[str, list[float]]
    qvol_by_sym: dict[str, list[float]]


@dataclass(frozen=True)
class _PortArmedOrd29:
    champion_id: str
    timeframe: Batch29Tf
    symbol: str
    sig: EntrySignal
    armed_close_ts: int
    expiry_idx: int
    atr_val: float
    score_vol24h: float
    swing_level: float | None
    exit_mode: ExitModeSpec
    stop_override: StopOverride


@dataclass
class _PortOpenPos29:
    champion_id: str
    timeframe: Batch29Tf
    symbol: str
    side: TradeSide
    entry_bar_open_ts: int
    entry_ts: int
    entry_price: float
    initial_qty: float
    open_qty: float
    margin_usdt: float
    stop_price: float
    partial_px: float | None
    partial_fraction: float
    move_be_on_partial: bool
    target_px: float | None
    trailing_atr_mult: float | None
    liq_px: float
    entry_fee: float
    initial_risk_usdt: float
    risk_usdt: float
    intrabar_entry_ts: int
    partial_done: bool = False
    realized_leg_net: float = 0.0
    exit_fees: float = 0.0
    legs_info: list[tuple[int, float, float]] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.legs_info is None:
            self.legs_info = []


def simulate_batch29_portfolio(
    *,
    members: Sequence[PortfolioMember29],
    profile: AccountProfile,
    max_margin_fraction_of_cash: float = BASELINE_MARGIN_FRACTION,
) -> dict[str, Any]:
    """Simulador multi-TF causal em relógio UTC unificado (`1H`..`1D`)."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    if not members:
        raise ValueError("members must not be empty.")

    costs = _taker_cost_model()
    slip_rate = TAKER_ONE_WAY_SLIP_RATE

    member_map: dict[str, PortfolioMember29] = {m.champion_id: m for m in members}
    bars_open_by_ts: dict[int, dict[tuple[str, str], tuple[int, OHLCVBar]]] = {}
    bars_close_by_ts: dict[int, dict[tuple[str, str], tuple[int, OHLCVBar]]] = {}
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
        if is_liq:
            exec_px = raw_px
        else:
            exec_px = (
                raw_px * (1.0 - slip_rate) if p.side == "LONG" else raw_px * (1.0 + slip_rate)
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
            for sym, (_, mc) in close_mark_by_ts_sym.get(ts, {}).items():
                latest_mark_close[sym] = mc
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
                    raw_fill * (1.0 + slip_rate)
                    if sig.side == "LONG"
                    else raw_fill * (1.0 - slip_rate)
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
    tot_abs_pnl = sum(abs(t.net_pnl_usdt) for t in closed_trades)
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
        abs_share = (100.0 * sum(abs(v) for v in pnls) / tot_abs_pnl) if tot_abs_pnl > 0 else 0.0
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
            "abs_pnl_share_pct": round(abs_share, 2),
            "stress_001_net_usdt": round(st01, 4),
            "stress_001_net_pct": round(100.0 * st01 / cap, 2),
            "stress_003_net_usdt": round(st03, 4),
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


def _load_window_tf_data_29(
    api: BitgetPublicClient,
    contracts: dict[str, ContractSpec],
    start_ms: int,
    end_ms: int,
    timeframes: Sequence[Batch29Tf],
    macro_warmup_days: int = 45,
) -> tuple[
    dict[Batch29Tf, dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]]],
    dict[str, tuple[OHLCVBar, ...]],
    dict[Batch29Tf, dict[str, list[float]]],
    dict[Batch29Tf, dict[str, list[float]]],
]:
    assets_tf: dict[Batch29Tf, dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]]] = {
        tf: {} for tf in timeframes
    }
    macro_map: dict[str, tuple[OHLCVBar, ...]] = {}
    atr_tf: dict[Batch29Tf, dict[str, list[float]]] = {tf: {} for tf in timeframes}
    qvol_tf: dict[Batch29Tf, dict[str, list[float]]] = {tf: {} for tf in timeframes}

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
        for tf in timeframes:
            bars, _ = aggregate_1h_to_htf(merged_1h, hours=HOURS_BY_TF_29[tf])
            if len(bars) < MIN_BARS_BY_TF_29[tf]:
                continue
            assets_tf[tf][sym] = (ct, bars)
            atr_tf[tf][sym] = _compute_atr_filled(bars, ct.tick_size, 14)
            pq = [0.0] * (len(bars) + 1)
            for bi, b in enumerate(bars):
                pq[bi + 1] = pq[bi] + max(0.0, b.volume * b.close)
            qvol_tf[tf][sym] = pq
    return assets_tf, macro_map, atr_tf, qvol_tf


def passes_survivor_gate(w1: dict[str, Any], w2: dict[str, Any]) -> bool:
    """Critério objetivo do Lote 29: `tr>=30`, `St03>0`, `PF>=1.25`, `DD<=30%` em W1 e W2."""
    for r in (w1, w2):
        if int(r["trades_closed"]) < 30:
            return False
        if float(r["stress_003_net_pct"]) <= 0.0:
            return False
        pf = r["profit_factor"]
        if pf is None or float(pf) < 1.25:
            return False
        if float(r["max_drawdown_pct"]) > 30.0:
            return False
    return True


@dataclass(frozen=True)
class _SingleTfIndex:
    timeframe: ScanTf29
    contracts: dict[str, ContractSpec]
    bars_by_sym: dict[str, Sequence[OHLCVBar]]
    atr_by_sym: dict[str, list[float]]
    qvol_by_sym: dict[str, list[float]]
    bars_open_by_ts: dict[int, dict[str, tuple[int, OHLCVBar]]]
    bars_close_by_ts: dict[int, dict[str, tuple[int, OHLCVBar]]]
    open_mark_by_ts: dict[int, dict[str, float]]
    close_mark_by_ts: dict[int, dict[str, float]]
    sorted_open_ts: tuple[int, ...]


def build_single_tf_index(
    *,
    timeframe: ScanTf29,
    assets_data: dict[str, tuple[ContractSpec, Sequence[OHLCVBar]]],
    atr_by_sym: dict[str, list[float]],
    qvol_by_sym: dict[str, list[float]],
) -> _SingleTfIndex:
    """Pré-indexa um único timeframe uma única vez por `(window_id, tf)`."""
    contracts: dict[str, ContractSpec] = {}
    bars_by_sym: dict[str, Sequence[OHLCVBar]] = {}
    bars_open_by_ts: dict[int, dict[str, tuple[int, OHLCVBar]]] = {}
    bars_close_by_ts: dict[int, dict[str, tuple[int, OHLCVBar]]] = {}
    open_mark_by_ts: dict[int, dict[str, float]] = {}
    close_mark_by_ts: dict[int, dict[str, float]] = {}
    open_ts_set: set[int] = set()

    for sym in sorted(assets_data):
        ct, bars = assets_data[sym]
        contracts[sym] = ct
        bars_by_sym[sym] = bars
        for bi, b in enumerate(bars):
            ots = b.timestamp_ms
            cts = b.close_timestamp_ms
            open_ts_set.add(ots)
            bars_open_by_ts.setdefault(ots, {})[sym] = (bi, b)
            bars_close_by_ts.setdefault(cts, {})[sym] = (bi, b)
            open_mark_by_ts.setdefault(ots, {})[sym] = (
                b.mark_open if b.mark_open is not None else b.open
            )
            close_mark_by_ts.setdefault(cts, {})[sym] = (
                b.mark_close if b.mark_close is not None else b.close
            )

    return _SingleTfIndex(
        timeframe=timeframe,
        contracts=contracts,
        bars_by_sym=bars_by_sym,
        atr_by_sym=atr_by_sym,
        qvol_by_sym=qvol_by_sym,
        bars_open_by_ts=bars_open_by_ts,
        bars_close_by_ts=bars_close_by_ts,
        open_mark_by_ts=open_mark_by_ts,
        close_mark_by_ts=close_mark_by_ts,
        sorted_open_ts=tuple(sorted(open_ts_set)),
    )


def simulate_batch29_single_tf_indexed(
    *,
    index: _SingleTfIndex,
    signals_by_sym: dict[str, Sequence[EntrySignal]],
    profile: AccountProfile,
    max_margin_fraction_of_cash: float = BASELINE_MARGIN_FRACTION,
) -> dict[str, Any]:
    """Versão pré-indexada e causal de `simulate_batch29_portfolio` para varredura single-TF."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")

    costs = _taker_cost_model()
    slip_rate = TAKER_ONE_WAY_SLIP_RATE
    tf = index.timeframe
    lookback = BARS_PER_24H_29[tf]
    exit_cfg = _FIXED_2R_SPEC.to_exit_config(tf)

    arms_by_open_ts: dict[int, list[_PortArmedOrd29]] = {}
    for sym, sigs in signals_by_sym.items():
        bars = index.bars_by_sym.get(sym)
        if not bars:
            continue
        pq = index.qvol_by_sym[sym]
        atrs = index.atr_by_sym[sym]
        n_bars = len(bars)
        for sig in sigs:
            si = sig.signal_bar_index
            if not (0 <= si < n_bars - 1):
                continue
            sig_bar = bars[si]
            score_v = pq[si + 1] - pq[max(0, si - lookback + 1)]
            eb = 1 if sig.order_type == "MARKET_NEXT_OPEN" else sig.expiry_bars
            arms_by_open_ts.setdefault(sig_bar.close_timestamp_ms, []).append(
                _PortArmedOrd29(
                    champion_id=sig.strategy_id,
                    timeframe=tf,
                    symbol=sym,
                    sig=sig,
                    armed_close_ts=sig_bar.close_timestamp_ms,
                    expiry_idx=si + eb,
                    atr_val=atrs[si],
                    score_vol24h=score_v,
                    swing_level=None,
                    exit_mode=_FIXED_2R_SPEC,
                    stop_override="native",
                )
            )

    cash = profile.capital_usdt
    peak_eq = cash
    max_dd_pct = 0.0
    open_positions: list[_PortOpenPos29] = []
    pos_entry_eq: dict[int, float] = {}
    armed_orders: list[_PortArmedOrd29] = []
    closed_trades: list[ClosedTrade27] = []
    rej: Counter[str] = Counter()
    liqs = 0
    liqs_by_side: Counter[str] = Counter()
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
            else (raw_px * (1.0 - slip_rate) if p.side == "LONG" else raw_px * (1.0 + slip_rate))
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

    bars_open = index.bars_open_by_ts
    bars_close = index.bars_close_by_ts
    open_marks = index.open_mark_by_ts
    close_marks = index.close_mark_by_ts
    contracts = index.contracts
    max_pos = profile.max_simultaneous_positions

    for ts in index.sorted_open_ts:
        new_arms = arms_by_open_ts.get(ts)
        if not open_positions and not armed_orders and not new_arms:
            continue

        # 1) Exits das barras que fecharam em `ts`
        if open_positions:
            close_map = bars_close.get(ts)
            if close_map:
                still: list[_PortOpenPos29] = []
                cm_ts = close_marks.get(ts)
                for pos in open_positions:
                    ep = close_map.get(pos.symbol)
                    if ep is None or pos.entry_bar_open_ts >= ts:
                        still.append(pos)
                        continue
                    _, bar = ep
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
                    else:
                        liq_hit = m_high >= pos.liq_px and (
                            (not intrabar and m_open >= pos.liq_px)
                            or pos.stop_price >= pos.liq_px
                            or bar.high < pos.stop_price
                        )
                        stop_hit = bar.high >= pos.stop_price
                        tp_hit = pos.target_px is not None and bar.low <= pos.target_px

                    if liq_hit:
                        _close_leg(
                            pos, pos.open_qty, pos.liq_px, bar.close_timestamp_ms, is_liq=True
                        )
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
                    if tp_hit and pos.target_px is not None:
                        if pos.side == "LONG":
                            vg = (not intrabar) and (bar.open > pos.target_px)
                            rpx = max(bar.open, pos.target_px) if vg else pos.target_px
                        else:
                            vg = (not intrabar) and (bar.open < pos.target_px)
                            rpx = min(bar.open, pos.target_px) if vg else pos.target_px
                        _close_leg(pos, pos.open_qty, rpx, bar.close_timestamp_ms)
                        continue
                    if cm_ts is not None and pos.symbol in cm_ts:
                        latest_mark_close[pos.symbol] = cm_ts[pos.symbol]
                    still.append(pos)
                open_positions = still

                if open_positions:
                    mtm_eq = cash + sum(
                        p.margin_usdt
                        + (
                            (latest_mark_close[p.symbol] - p.entry_price)
                            if p.side == "LONG"
                            else (p.entry_price - latest_mark_close[p.symbol])
                        )
                        * p.open_qty
                        for p in open_positions
                    )
                    if mtm_eq > peak_eq:
                        peak_eq = mtm_eq
                    elif peak_eq > 0.0:
                        max_dd_pct = max(max_dd_pct, 100.0 * (peak_eq - mtm_eq) / peak_eq)
                elif cash > peak_eq:
                    peak_eq = cash
                elif peak_eq > 0.0:
                    max_dd_pct = max(max_dd_pct, 100.0 * (peak_eq - cash) / peak_eq)

        if new_arms:
            armed_orders.extend(new_arms)

        # 2) Entradas na abertura de `ts`
        if armed_orders:
            open_map = bars_open.get(ts)
            if open_map:
                ordered = sorted(
                    armed_orders,
                    key=lambda o: (o.armed_close_ts, -o.score_vol24h, o.symbol, o.champion_id),
                )
                next_armed: list[_PortArmedOrd29] = []
                open_syms = {p.symbol for p in open_positions}
                om_ts = open_marks.get(ts)
                for ord_req in ordered:
                    ep = open_map.get(ord_req.symbol)
                    if ep is None:
                        next_armed.append(ord_req)
                        continue
                    cur_idx, bar = ep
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
                    if len(open_positions) >= max_pos:
                        rej["MAX_POSITIONS_REACHED"] += 1
                        continue
                    if ord_req.symbol in open_syms:
                        rej["ALREADY_OPEN_SYMBOL"] += 1
                        continue

                    ct = contracts[ord_req.symbol]
                    entry_px = (
                        raw_fill * (1.0 + slip_rate)
                        if sig.side == "LONG"
                        else raw_fill * (1.0 - slip_rate)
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
                    except ValueError:
                        rej["INVALID_STOP_LEVEL"] += 1
                        continue

                    cur_eq = cash
                    for p in open_positions:
                        ref_m = (
                            om_ts[p.symbol]
                            if (om_ts is not None and p.symbol in om_ts)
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
                    sizing = size_position(
                        side=sig.side,
                        entry_price=entry_px,
                        stop_price=stop_px,
                        equity_usdt=eff_eq,
                        available_margin_usdt=free_cash * max_margin_fraction_of_cash,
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
                    efee = abs(entry_px * sizing.qty) * TAKER_FEE
                    if cash < sizing.required_margin_usdt + efee:
                        rej["NO_AVAILABLE_MARGIN"] += 1
                        continue
                    cash -= sizing.required_margin_usdt + efee
                    pos = _PortOpenPos29(
                        champion_id=ord_req.champion_id,
                        timeframe=tf,
                        symbol=ord_req.symbol,
                        side=sig.side,
                        entry_bar_open_ts=bar.timestamp_ms,
                        entry_ts=bar.timestamp_ms if vg else (bar.timestamp_ms + 1),
                        entry_price=entry_px,
                        initial_qty=sizing.qty,
                        open_qty=sizing.qty,
                        margin_usdt=sizing.required_margin_usdt,
                        stop_price=stop_px,
                        partial_px=None,
                        partial_fraction=0.5,
                        move_be_on_partial=False,
                        target_px=tp_px,
                        trailing_atr_mult=None,
                        liq_px=sizing.liquidation_price,
                        entry_fee=efee,
                        initial_risk_usdt=sizing.estimated_risk_usdt,
                        risk_usdt=sizing.estimated_risk_usdt,
                        intrabar_entry_ts=(
                            bar.timestamp_ms if (sig.order_type == "STOP_ENTRY" and not vg) else -1
                        ),
                    )
                    pos_entry_eq[id(pos)] = eff_eq
                    latest_mark_close[ord_req.symbol] = (
                        bar.mark_open if bar.mark_open is not None else bar.open
                    )
                    open_positions.append(pos)
                    open_syms.add(ord_req.symbol)
                armed_orders = next_armed

    cap = profile.capital_usdt
    out_top3 = analyze_top3_outliers(closed_trades, capital_usdt=cap, remove_k=3)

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
            "top3_share_of_net_pct": out_top3["top3_share_of_net_pct"] if is_tot else None,
            "no_top3_net_pct": out_top3["no_top3_net_pct"] if is_tot else None,
        }

    return {
        "rows": [
            _side_stats("TOTAL", closed_trades),
            _side_stats("LONG", [t for t in closed_trades if t.side == "LONG"]),
            _side_stats("SHORT", [t for t in closed_trades if t.side == "SHORT"]),
        ],
        "trades": closed_trades,
    }


def _build_single_tf_worker(
    args: tuple[str, str, ScanTf29, tuple[str, ...]],
) -> tuple[str, ScanTf29, list[dict[str, Any]]]:
    """Worker paralelo: varre 107 templates × 3 side modes em `(window_id, timeframe)`."""
    cache_dir_str, window_id, tf, templates = args
    win = next(w for w in BATCH13_WINDOWS if w.window_id == window_id)
    api = BitgetPublicClient(
        cache=MarketDataCache(Path(cache_dir_str)),
        http_get=_forbid_http,
        request_interval_seconds=0.0,
    )
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    cfg = load_lab_config()
    p20, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    profiles = (p50, p20)

    assets_tf, macro_map, atr_tf, qvol_tf = _load_window_tf_data_29(
        api, contracts, win.start_ms, win.end_ms, (tf,)
    )
    tf_assets = assets_tf[tf]
    tf_index = build_single_tf_index(
        timeframe=tf,
        assets_data=tf_assets,
        atr_by_sym=atr_tf[tf],
        qvol_by_sym=qvol_tf[tf],
    )

    rows: list[dict[str, Any]] = []
    for t_idx, tid in enumerate(templates, start=1):
        sigs_ls: dict[str, list[EntrySignal]] = {}
        sigs_l: dict[str, list[EntrySignal]] = {}
        sigs_s: dict[str, list[EntrySignal]] = {}
        for sym, (_, bars) in tf_assets.items():
            raw_e, _ = generate_strategy_signals(
                strategy_id=tid,
                bars=bars,
                side_mode="LONG_AND_SHORT",
                stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                exit_config=ExitManagementConfig(target_r_multiple=2.0, allow_signal_exit=False),
            )
            filt = apply_causal_filter(raw_e, bars, macro_map[sym], "4H_EMA200_CAUSAL")
            if filt:
                sigs_ls[sym] = filt
                sl = [s for s in filt if s.side == "LONG"]
                ss = [s for s in filt if s.side == "SHORT"]
                if sl:
                    sigs_l[sym] = sl
                if ss:
                    sigs_s[sym] = ss

        for side_mode, sig_map in (
            ("LONG_AND_SHORT", sigs_ls),
            ("LONG", sigs_l),
            ("SHORT", sigs_s),
        ):
            for prof in profiles:
                if not sig_map:
                    rows.append(
                        {
                            "window_id": window_id,
                            "template_id": tid,
                            "timeframe": tf,
                            "side_mode": side_mode,
                            "profile_id": prof.id,
                            "symbols_count": len(tf_assets),
                            "trades_closed": 0,
                            "insufficient_evidence": True,
                            "win_rate_pct": 0.0,
                            "net_return_usdt": 0.0,
                            "net_return_pct": 0.0,
                            "profit_factor": None,
                            "expectancy_r": 0.0,
                            "stress_001_net_pct": 0.0,
                            "stress_003_net_pct": 0.0,
                            "max_drawdown_pct": 0.0,
                            "liquidations": 0,
                            "top3_share_of_net_pct": None,
                            "no_top3_net_pct": 0.0,
                            "long_trades": 0,
                            "long_ret_pct": 0.0,
                            "short_trades": 0,
                            "short_ret_pct": 0.0,
                        }
                    )
                    continue
                sim = simulate_batch29_single_tf_indexed(
                    index=tf_index,
                    signals_by_sym=sig_map,
                    profile=prof,
                    max_margin_fraction_of_cash=BASELINE_MARGIN_FRACTION,
                )
                tot, lrow, srow = sim["rows"]
                rows.append(
                    {
                        "window_id": window_id,
                        "template_id": tid,
                        "timeframe": tf,
                        "side_mode": side_mode,
                        "profile_id": prof.id,
                        "symbols_count": len(tf_assets),
                        "trades_closed": tot["trades_closed"],
                        "insufficient_evidence": tot["insufficient_evidence"],
                        "win_rate_pct": tot["win_rate_pct"],
                        "net_return_usdt": tot["net_return_usdt"],
                        "net_return_pct": tot["net_return_pct"],
                        "profit_factor": tot["profit_factor"],
                        "expectancy_r": tot["expectancy_r"],
                        "stress_001_net_pct": tot["stress_001_net_pct"],
                        "stress_003_net_pct": tot["stress_003_net_pct"],
                        "max_drawdown_pct": tot["max_drawdown_pct"],
                        "liquidations": tot["liquidations"],
                        "top3_share_of_net_pct": tot["top3_share_of_net_pct"],
                        "no_top3_net_pct": tot["no_top3_net_pct"],
                        "long_trades": lrow["trades_closed"],
                        "long_ret_pct": lrow["net_return_pct"],
                        "short_trades": srow["trades_closed"],
                        "short_ret_pct": srow["net_return_pct"],
                    }
                )
        if t_idx % 25 == 0 or t_idx == len(templates):
            print(
                f"[Lote 29] {window_id} | {tf}: {t_idx}/{len(templates)} templates",
                flush=True,
            )
    return window_id, tf, rows


def _fmt_pf(val: Any) -> str:
    return "n/a" if val is None else f"{float(val):.2f}"


def _fmt_pct_opt(val: Any) -> str:
    return "n/a" if val is None else f"{float(val):.1f}%"


def _write_readme(
    output_dir: Path,
    manifest: dict[str, Any],
    top10_rows: list[dict[str, Any]],
    port_rows: list[dict[str, Any]],
    port_deltas: list[dict[str, Any]],
) -> None:
    lines = [
        "# Lote Empírico 29 — Varredura de Novos Templates (1H, 8H, 12H, 1D) e PORT_ALL_4",
        "",
        f"- **Gerado em (UTC):** `{manifest['generated_at_utc']}`",
        f"- **Commit SHA:** `{manifest['git_commit_sha']}`",
        f"- **Fonte de cache:** `{manifest['cache_source']}` (`_forbid_http`, 0 chamadas API)",
        f"- **Templates avaliados:** `{manifest['counts']['templates_evaluated']}` "
        f"(excluídos promovidos: `{manifest['counts']['templates_excluded_promoted']}`; "
        f"MTF pulados: `{manifest['counts']['templates_skipped_mtf']}`)",
        f"- **Combinações testadas:** `{manifest['counts']['combinations_per_profile']}` por banca "
        f"(`{manifest['counts']['templates_evaluated']}` × `4` TFs × `3` modos); "
        f"`{manifest['counts']['scan_simulations']}` simulações totais",
        f"- **Sobreviventes (`reference_50_5x`):** `{manifest['counts']['survivors_ref50']}` "
        f"(em `reference_20_5x`: `{manifest['counts']['survivors_ref20']}`)",
        "- **Trava:** `LIVE_TRADING_ENABLED = False`",
        "",
        "## Top-10 Candidatos Individuais (`reference_50_5x`)",
        "",
        (
            "| Rank | Template | TF | Modo | Gate | W1 Ret% (tr/WR/PF/E[R]/DD/St03/T3%) | "
            "W2 Ret% (tr/WR/PF/E[R]/DD/St03/T3%) | W1 L/S Ret% | W2 L/S Ret% | Liq | Gate ref20 |"
        ),
        "|---:|---|---|---|---|---:|---:|---:|---:|---:|---|",
    ]
    for i, r in enumerate(top10_rows, start=1):
        lines.append(
            f"| {i} | `{r['template_id']}` | `{r['timeframe']}` | `{r['side_mode']}` | "
            f"{'PASS' if r['passes_gate_ref50'] else 'FAIL'} | "
            f"{r['w1_ret_pct']:+.2f}% ({r['w1_trades']}/{r['w1_wr_pct']:.1f}%/"
            f"{_fmt_pf(r['w1_pf'])}/{r['w1_er']:+.3f}/{r['w1_dd_pct']:.2f}%/"
            f"{r['w1_st03_pct']:+.2f}%/{_fmt_pct_opt(r['w1_top3_pct'])}) | "
            f"{r['w2_ret_pct']:+.2f}% ({r['w2_trades']}/{r['w2_wr_pct']:.1f}%/"
            f"{_fmt_pf(r['w2_pf'])}/{r['w2_er']:+.3f}/{r['w2_dd_pct']:.2f}%/"
            f"{r['w2_st03_pct']:+.2f}%/{_fmt_pct_opt(r['w2_top3_pct'])}) | "
            f"{r['w1_long_ret_pct']:+.1f}%/{r['w1_short_ret_pct']:+.1f}% | "
            f"{r['w2_long_ret_pct']:+.1f}%/{r['w2_short_ret_pct']:+.1f}% | "
            f"{r['total_liqs']} | {'PASS' if r['passes_gate_ref20'] else 'FAIL'} |"
        )
    lines.append("")

    for pid in ("reference_50_5x", "reference_20_5x"):
        lines.extend(
            [
                f"## Impacto do Top-5 no `PORT_ALL_4` (`{pid}`)",
                "",
                (
                    "| Carteira | Adição | W1 Ret% (tr/PF/DD/St03/Liq) | "
                    "W2 Ret% (tr/PF/DD/St03/Liq) | ΔMinRet | ΔMaxDD | ΔLiqs |"
                ),
                "|---|---|---:|---:|---:|---:|---:|",
            ]
        )
        base_r = [
            x
            for x in port_rows
            if x["profile_id"] == pid
            and x["portfolio_id"] == "PORT_ALL_4"
            and x["side_slice"] == "TOTAL"
        ]
        bw1 = next(x for x in base_r if x["window_id"] == "W1_2025_2026_BEAR_MIX")
        bw2 = next(x for x in base_r if x["window_id"] == "W2_2024_BULL_MIX")
        lines.append(
            "| `PORT_ALL_4` | `BASELINE` | "
            f"{bw1['net_return_pct']:+.2f}% ({bw1['trades_closed']}/"
            f"{_fmt_pf(bw1['profit_factor'])}/"
            f"{bw1['max_drawdown_pct']:.2f}%/{bw1['stress_003_net_pct']:+.2f}%/"
            f"{bw1['liquidations']}) | "
            f"{bw2['net_return_pct']:+.2f}% ({bw2['trades_closed']}/"
            f"{_fmt_pf(bw2['profit_factor'])}/"
            f"{bw2['max_drawdown_pct']:.2f}%/{bw2['stress_003_net_pct']:+.2f}%/"
            f"{bw2['liquidations']}) | +0.00% | +0.00% | +0 |"
        )
        for d in port_deltas:
            if d["profile_id"] != pid:
                continue
            lines.append(
                f"| `{d['portfolio_id']}` | `{d['added_member']}` | "
                f"{d['w1_ret_pct']:+.2f}% ({d['w1_trades']}/{_fmt_pf(d['w1_pf'])}/"
                f"{d['w1_dd_pct']:.2f}%/{d['w1_st03_pct']:+.2f}%/{d['w1_liqs']}) | "
                f"{d['w2_ret_pct']:+.2f}% ({d['w2_trades']}/{_fmt_pf(d['w2_pf'])}/"
                f"{d['w2_dd_pct']:.2f}%/{d['w2_st03_pct']:+.2f}%/{d['w2_liqs']}) | "
                f"{d['delta_min_ret_pct']:+.2f}% | {d['delta_max_dd_pct']:+.2f}% | "
                f"{d['delta_total_liqs']:+d} |"
            )
        lines.append("")

    (output_dir / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_batch29_new_templates_study(
    *,
    cache_dir: Path,
    output_dir: Path,
    cache_source_label: str = "batch13-shard-0..4 (Run 52400568469)",
    max_workers: int | None = None,
) -> dict[str, Any]:
    """Executa o Lote Empírico 29 100% offline (`_forbid_http`)."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    if not cache_dir.exists():
        raise FileNotFoundError(f"Cache directory not found: {cache_dir}")

    output_dir.mkdir(parents=True, exist_ok=True)
    kept_templates, excluded_promoted, skipped_mtf = get_batch29_templates()
    workers = max_workers or max(1, min(4, os.cpu_count() or 1))
    print(
        f"[Lote 29] Templates: {len(kept_templates)} avaliáveis | "
        f"{len(excluded_promoted)} promovidos excluídos | "
        f"{len(skipped_mtf)} MTF pulados | workers={workers}",
        flush=True,
    )

    tasks = [
        (str(cache_dir), win.window_id, tf, kept_templates)
        for win in BATCH13_WINDOWS
        for tf in SCAN_TIMEFRAMES_29
    ]
    scan_rows: list[dict[str, Any]] = []
    if workers == 1:
        for t in tasks:
            wid, tf, rows = _build_single_tf_worker(t)
            scan_rows.extend(rows)
            print(f"[Lote 29] Scan {wid} | {tf} concluído ({len(rows)} linhas).", flush=True)
    else:
        with ProcessPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(_build_single_tf_worker, t) for t in tasks]
            for fut in as_completed(futs):
                wid, tf, rows = fut.result()
                scan_rows.extend(rows)
                print(f"[Lote 29] Scan {wid} | {tf} concluído ({len(rows)} linhas).", flush=True)

    # Consolida W1 + W2 em ref_50 e ref_20
    idx: dict[tuple[str, str, str, str, str], dict[str, Any]] = {
        (r["template_id"], r["timeframe"], r["side_mode"], r["profile_id"], r["window_id"]): r
        for r in scan_rows
    }
    w1_id, w2_id = BATCH13_WINDOWS[0].window_id, BATCH13_WINDOWS[1].window_id
    paired_rows: list[dict[str, Any]] = []
    for tid in kept_templates:
        for tf in SCAN_TIMEFRAMES_29:
            for sm in SCAN_SIDE_MODES_29:
                r50_1 = idx[(tid, tf, sm, "reference_50_5x", w1_id)]
                r50_2 = idx[(tid, tf, sm, "reference_50_5x", w2_id)]
                r20_1 = idx[(tid, tf, sm, "reference_20_5x", w1_id)]
                r20_2 = idx[(tid, tf, sm, "reference_20_5x", w2_id)]
                g50 = passes_survivor_gate(r50_1, r50_2)
                g20 = passes_survivor_gate(r20_1, r20_2)
                min_st03 = min(
                    float(r50_1["stress_003_net_pct"]), float(r50_2["stress_003_net_pct"])
                )
                min_pf = min(
                    float(r50_1["profit_factor"] or 0.0), float(r50_2["profit_factor"] or 0.0)
                )
                max_dd = max(float(r50_1["max_drawdown_pct"]), float(r50_2["max_drawdown_pct"]))
                paired_rows.append(
                    {
                        "template_id": tid,
                        "timeframe": tf,
                        "side_mode": sm,
                        "passes_gate_ref50": g50,
                        "passes_gate_ref20": g20,
                        "min_st03_ref50_pct": round(min_st03, 2),
                        "min_pf_ref50": round(min_pf, 4),
                        "max_dd_ref50_pct": round(max_dd, 2),
                        "total_liqs": int(r50_1["liquidations"]) + int(r50_2["liquidations"]),
                        "w1_trades": r50_1["trades_closed"],
                        "w1_wr_pct": r50_1["win_rate_pct"],
                        "w1_ret_pct": r50_1["net_return_pct"],
                        "w1_pf": r50_1["profit_factor"],
                        "w1_er": r50_1["expectancy_r"],
                        "w1_dd_pct": r50_1["max_drawdown_pct"],
                        "w1_st01_pct": r50_1["stress_001_net_pct"],
                        "w1_st03_pct": r50_1["stress_003_net_pct"],
                        "w1_top3_pct": r50_1["top3_share_of_net_pct"],
                        "w1_no_top3_ret_pct": r50_1["no_top3_net_pct"],
                        "w1_long_ret_pct": r50_1["long_ret_pct"],
                        "w1_short_ret_pct": r50_1["short_ret_pct"],
                        "w2_trades": r50_2["trades_closed"],
                        "w2_wr_pct": r50_2["win_rate_pct"],
                        "w2_ret_pct": r50_2["net_return_pct"],
                        "w2_pf": r50_2["profit_factor"],
                        "w2_er": r50_2["expectancy_r"],
                        "w2_dd_pct": r50_2["max_drawdown_pct"],
                        "w2_st01_pct": r50_2["stress_001_net_pct"],
                        "w2_st03_pct": r50_2["stress_003_net_pct"],
                        "w2_top3_pct": r50_2["top3_share_of_net_pct"],
                        "w2_no_top3_ret_pct": r50_2["no_top3_net_pct"],
                        "w2_long_ret_pct": r50_2["long_ret_pct"],
                        "w2_short_ret_pct": r50_2["short_ret_pct"],
                        "ref20_w1_ret_pct": r20_1["net_return_pct"],
                        "ref20_w1_trades": r20_1["trades_closed"],
                        "ref20_w1_pf": r20_1["profit_factor"],
                        "ref20_w1_dd_pct": r20_1["max_drawdown_pct"],
                        "ref20_w2_ret_pct": r20_2["net_return_pct"],
                        "ref20_w2_trades": r20_2["trades_closed"],
                        "ref20_w2_pf": r20_2["profit_factor"],
                        "ref20_w2_dd_pct": r20_2["max_drawdown_pct"],
                    }
                )

    paired_rows.sort(
        key=lambda r: (
            not r["passes_gate_ref50"],
            -r["min_st03_ref50_pct"],
            -r["min_pf_ref50"],
            r["max_dd_ref50_pct"],
            r["template_id"],
            r["timeframe"],
            r["side_mode"],
        )
    )
    survivors = [r for r in paired_rows if r["passes_gate_ref50"]]
    top10_rows = paired_rows[:10]

    # Top-5 sobreviventes distintos por template_id para testar adição ao PORT_ALL_4
    top5_candidates: list[dict[str, Any]] = []
    seen_tids: set[str] = set()
    for r in survivors:
        if r["template_id"] not in seen_tids:
            top5_candidates.append(r)
            seen_tids.add(r["template_id"])
        if len(top5_candidates) >= 5:
            break
    if len(top5_candidates) < 5:
        seen_keys = {(r["template_id"], r["timeframe"], r["side_mode"]) for r in top5_candidates}
        for r in survivors:
            key = (r["template_id"], r["timeframe"], r["side_mode"])
            if key not in seen_keys:
                top5_candidates.append(r)
                seen_keys.add(key)
            if len(top5_candidates) >= 5:
                break

    # Teste de impacto no PORT_ALL_4 (relógio UTC unificado)
    api = BitgetPublicClient(
        cache=MarketDataCache(cache_dir),
        http_get=_forbid_http,
        request_interval_seconds=0.0,
    )
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    cfg = load_lab_config()
    p20, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    profiles = (p50, p20)

    needed_tfs = tuple(
        dict.fromkeys(["2H", "4H", "6H", *(c["timeframe"] for c in top5_candidates)])
    )
    port_rows: list[dict[str, Any]] = []

    for win in BATCH13_WINDOWS:
        assets_tf, macro_map, atr_tf, qvol_tf = _load_window_tf_data_29(
            api, contracts, win.start_ms, win.end_ms, needed_tfs
        )
        base_members: list[PortfolioMember29] = []
        sig_cache: dict[tuple[str, Batch29Tf, SideMode], dict[str, list[EntrySignal]]] = {}
        for cid in PORT_ALL_4_MEMBER_IDS:
            ch = _CHAMPIONS_BY_ID[cid]
            sk = (ch.strategy_id, ch.timeframe, ch.side_mode)
            if sk not in sig_cache:
                sm_map: dict[str, list[EntrySignal]] = {}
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
                    sm_map[sym] = apply_causal_filter(
                        raw_e, bars, macro_map[sym], "4H_EMA200_CAUSAL"
                    )
                sig_cache[sk] = sm_map
            base_members.append(
                PortfolioMember29(
                    champion_id=ch.champion_id,
                    timeframe=ch.timeframe,
                    exit_mode=ch.exit_mode,
                    stop_override=ch.stop_override,
                    assets_data=assets_tf[ch.timeframe],
                    signals_by_sym=sig_cache[sk],
                    atr_by_sym=atr_tf[ch.timeframe],
                    qvol_by_sym=qvol_tf[ch.timeframe],
                )
            )

        port_specs: list[tuple[str, str, list[PortfolioMember29]]] = [
            ("PORT_ALL_4", "BASELINE", base_members)
        ]
        for idx_c, cand in enumerate(top5_candidates, start=1):
            tid = cand["template_id"]
            ctf: Batch29Tf = cand["timeframe"]
            csm: SideMode = cand["side_mode"]
            label = f"{tid}_{csm}_{ctf}"
            sk = (tid, ctf, csm)
            if sk not in sig_cache:
                sm_map = {}
                for sym, (_, bars) in assets_tf[ctf].items():
                    raw_e, _ = generate_strategy_signals(
                        strategy_id=tid,
                        bars=bars,
                        side_mode=csm,
                        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                        exit_config=ExitManagementConfig(
                            target_r_multiple=2.0, allow_signal_exit=False
                        ),
                    )
                    sm_map[sym] = apply_causal_filter(
                        raw_e, bars, macro_map[sym], "4H_EMA200_CAUSAL"
                    )
                sig_cache[sk] = sm_map
            extra = PortfolioMember29(
                champion_id=label,
                timeframe=ctf,
                exit_mode=_FIXED_2R_SPEC,
                stop_override="native",
                assets_data=assets_tf[ctf],
                signals_by_sym=sig_cache[sk],
                atr_by_sym=atr_tf[ctf],
                qvol_by_sym=qvol_tf[ctf],
            )
            port_specs.append((f"PORT_ALL_4_PLUS_{idx_c}_{tid}", label, [*base_members, extra]))

        for pid_port, added_label, members in port_specs:
            for prof in profiles:
                sim = simulate_batch29_portfolio(
                    members=members,
                    profile=prof,
                    max_margin_fraction_of_cash=BASELINE_MARGIN_FRACTION,
                )
                for srow in sim["rows"]:
                    port_rows.append(
                        {
                            "window_id": win.window_id,
                            "portfolio_id": pid_port,
                            "added_member": added_label,
                            "profile_id": prof.id,
                            **srow,
                        }
                    )
        print(f"[Lote 29] PORT_ALL_4 + Top-{len(top5_candidates)} | {win.window_id} concluído.",
              flush=True)

    p_idx: dict[tuple[str, str, str], dict[str, Any]] = {
        (r["portfolio_id"], r["profile_id"], r["window_id"]): r
        for r in port_rows
        if r["side_slice"] == "TOTAL"
    }
    port_deltas: list[dict[str, Any]] = []
    for idx_c, cand in enumerate(top5_candidates, start=1):
        tid = cand["template_id"]
        added_label = f"{tid}_{cand['side_mode']}_{cand['timeframe']}"
        pid_port = f"PORT_ALL_4_PLUS_{idx_c}_{tid}"
        for prof in profiles:
            b1 = p_idx[("PORT_ALL_4", prof.id, w1_id)]
            b2 = p_idx[("PORT_ALL_4", prof.id, w2_id)]
            r1 = p_idx[(pid_port, prof.id, w1_id)]
            r2 = p_idx[(pid_port, prof.id, w2_id)]
            b_min = min(float(b1["net_return_pct"]), float(b2["net_return_pct"]))
            c_min = min(float(r1["net_return_pct"]), float(r2["net_return_pct"]))
            b_dd = max(float(b1["max_drawdown_pct"]), float(b2["max_drawdown_pct"]))
            c_dd = max(float(r1["max_drawdown_pct"]), float(r2["max_drawdown_pct"]))
            b_liq = int(b1["liquidations"]) + int(b2["liquidations"])
            c_liq = int(r1["liquidations"]) + int(r2["liquidations"])
            port_deltas.append(
                {
                    "portfolio_id": pid_port,
                    "added_member": added_label,
                    "profile_id": prof.id,
                    "delta_min_ret_pct": round(c_min - b_min, 2),
                    "delta_max_dd_pct": round(c_dd - b_dd, 2),
                    "delta_total_liqs": c_liq - b_liq,
                    "w1_trades": r1["trades_closed"],
                    "w1_ret_pct": r1["net_return_pct"],
                    "w1_pf": r1["profit_factor"],
                    "w1_dd_pct": r1["max_drawdown_pct"],
                    "w1_st03_pct": r1["stress_003_net_pct"],
                    "w1_liqs": r1["liquidations"],
                    "w2_trades": r2["trades_closed"],
                    "w2_ret_pct": r2["net_return_pct"],
                    "w2_pf": r2["profit_factor"],
                    "w2_dd_pct": r2["max_drawdown_pct"],
                    "w2_st03_pct": r2["stress_003_net_pct"],
                    "w2_liqs": r2["liquidations"],
                    "trades_by_member_w1": r1["trades_by_member"],
                    "trades_by_member_w2": r2["trades_by_member"],
                }
            )

    write_csv(output_dir / "scan_paired_summary.csv", paired_rows)
    write_csv(output_dir / "survivors.csv", survivors)
    write_csv(output_dir / "top10_candidates.csv", top10_rows)
    write_csv(output_dir / "port_all_4_impact.csv", port_rows)
    write_csv(output_dir / "port_all_4_deltas.csv", port_deltas)
    write_csv(
        output_dir / "skipped_mtf.csv",
        [{"template_id": s, "reason": "MTF_REQUIRES_HTF_ABOVE_4H"} for s in skipped_mtf],
    )
    (output_dir / "results.json").write_text(
        json.dumps(
            {
                "top10_candidates": top10_rows,
                "survivors": survivors,
                "top5_selected_for_portfolio": top5_candidates,
                "port_all_4_deltas": port_deltas,
                "port_all_4_rows": port_rows,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    manifest = {
        "batch": "lote_empirico_29_varredura_novos_templates",
        "git_commit_sha": resolve_git_commit_sha(),
        "generated_at_utc": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "bitget_api_calls": 0,
        "cache_source": cache_source_label,
        "holdout_unlocked": False,
        "baseline_rule": "CAP_MARGIN_50PCT",
        "timeframes": list(SCAN_TIMEFRAMES_29),
        "side_modes": list(SCAN_SIDE_MODES_29),
        "excluded_promoted": list(excluded_promoted),
        "skipped_mtf": list(skipped_mtf),
        "windows": [w.window_id for w in BATCH13_WINDOWS],
        "profiles": [p.id for p in profiles],
        "top5_added_to_port_all_4": [
            f"{c['template_id']}_{c['side_mode']}_{c['timeframe']}" for c in top5_candidates
        ],
        "caveats": list(BATCH29_CAVEATS),
        "counts": {
            "templates_evaluated": len(kept_templates),
            "templates_excluded_promoted": len(excluded_promoted),
            "templates_skipped_mtf": len(skipped_mtf),
            "combinations_per_profile": len(paired_rows),
            "scan_simulations": len(scan_rows),
            "survivors_ref50": len(survivors),
            "survivors_ref20": sum(1 for r in paired_rows if r["passes_gate_ref20"]),
            "top5_portfolio_tested": len(top5_candidates),
            "port_simulations": len(port_rows) // 3,
            "total_liquidations_port": sum(
                int(r["liquidations"]) for r in port_rows if r["side_slice"] == "TOTAL"
            ),
        },
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    _write_readme(output_dir, manifest, top10_rows, port_rows, port_deltas)
    return manifest
