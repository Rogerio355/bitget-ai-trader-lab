"""Lote Empírico 13 — Validação Bi-Direcional Multi-Regime (LONG_AND_SHORT).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; zero API keys; isolamento absoluto do bitget-ai-trader.
- Sem alterações nos 6 workflows de paper trading, painel unificado ou branches paper-state/*.
- Duas janelas opostas:
  * W1_2025_2026_BEAR_MIX: 2025-07-01..2026-12-25 UTC (vendedora / mista)
  * W2_2024_BULL_MIX: 2024-01-01..2025-01-01 UTC (altista / mista; dados reais sem imputação)
- Universo: 20 moedas líquidas do Lote 12 (`BATCH12_SYMBOLS`).
- Estratégias em `LONG_AND_SHORT` (reportando LONG, SHORT e TOTAL separados):
  * 2H (taker_taker): C09 (hybrid + 2.0R), S60 (hybrid + 2.0R), S32 (2.0R + 4.0R),
    C43 (2.0R), S43 (2.0R).
  * 30m (taker_taker + maker_taker realista, stop/trailing/BE sempre taker):
    C34 (3.5R), C51 (3.5R), C35 (hybrid), S20 (hybrid).
- 3 filtros causais lado a lado:
  (a) 4H_EMA200_CAUSAL
  (b) LOCAL_EMA100_CAUSAL (EMA 100 fechada no próprio TF)
  (c) NO_MACRO_FILTER
- Carteira multi-ativo: reference_50_5x e reference_20_5x, 5x, máx. 2 slots globais,
  tie_breaker="volume_24h".
- Ressalva explícita: maker_taker em OHLCV não simula fila de livro, parciais nem non-fill.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import AccountProfile, load_lab_config
from bitget_lab.data import BitgetPublicClient, MarketDataCache, aggregate_1h_to_2h
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.indicators import ema
from bitget_lab.metrics import resolve_git_commit_sha
from bitget_lab.research.batch2_multiregime import apply_macro_regime_filter
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch5_maker_taker import _merge_mark_bars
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
from bitget_lab.research.batch12_ltf_scan import BATCH12_SYMBOLS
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

FilterMode = Literal["4H_EMA200_CAUSAL", "LOCAL_EMA100_CAUSAL", "NO_MACRO_FILTER"]
FILTER_MODES: tuple[FilterMode, ...] = (
    "4H_EMA200_CAUSAL",
    "LOCAL_EMA100_CAUSAL",
    "NO_MACRO_FILTER",
)
_BARS_PER_24H: dict[str, int] = {"30m": 48, "1H": 24, "2H": 12, "4H": 6}

_FIXED_2R = ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0)
_FIXED_3_5R = ExitModeSpec("fixed_3_5r", "2_extended_r", "Fixo 3.5R", target_r_multiple=3.5)
_FIXED_4R = ExitModeSpec("fixed_4_0r", "2_extended_r", "Fixo 4.0R", target_r_multiple=4.0)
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

BATCH13_CAVEATS: tuple[str, ...] = (
    "maker_taker_ohlcv: simulação em barras OHLCV não modela posição na fila do livro, "
    "execução parcial nem não-preenchimento (non-fill) de ordens limite maker.",
    "availability_2024: moedas listadas após 2024-01-01 participam apenas a partir de seus "
    "candles reais disponíveis (zero imputação); moedas inexistentes em 2024 são excluídas "
    "exclusivamente da janela W2_2024 e documentadas em availability_2024.csv.",
)


@dataclass(frozen=True)
class WindowSpec:
    window_id: str
    label: str
    start_str: str
    end_str: str

    @property
    def start_ms(self) -> int:
        dt = datetime.strptime(self.start_str, "%Y-%m-%d").replace(tzinfo=UTC)
        return int(dt.timestamp() * 1000)

    @property
    def end_ms(self) -> int:
        dt = datetime.strptime(self.end_str, "%Y-%m-%d").replace(tzinfo=UTC)
        return int(dt.timestamp() * 1000)


BATCH13_WINDOWS: tuple[WindowSpec, ...] = (
    WindowSpec("W1_2025_2026_BEAR_MIX", "2025-2026 Vendedora/Mista", "2025-07-01", "2026-12-25"),
    WindowSpec("W2_2024_BULL_MIX", "2024 Altista/Mista", "2024-01-01", "2025-01-01"),
)


@dataclass(frozen=True)
class Batch13ArmSpec:
    arm_id: str
    strategy_id: str
    timeframe: Literal["2H", "30m"]
    exit_mode: ExitModeSpec
    exec_modes: tuple[ExecMode, ...]


BATCH13_ARMS: tuple[Batch13ArmSpec, ...] = (
    # 2H (taker_taker)
    Batch13ArmSpec("C09_LS|2H|hybrid_p50_2_0r", "C09", "2H", _HYB_2R, ("taker_taker",)),
    Batch13ArmSpec("C09_LS|2H|fixed_2_0r", "C09", "2H", _FIXED_2R, ("taker_taker",)),
    Batch13ArmSpec("S60_LS|2H|hybrid_p50_2_0r", "S60", "2H", _HYB_2R, ("taker_taker",)),
    Batch13ArmSpec("S60_LS|2H|fixed_2_0r", "S60", "2H", _FIXED_2R, ("taker_taker",)),
    Batch13ArmSpec("S32_LS|2H|fixed_2_0r", "S32", "2H", _FIXED_2R, ("taker_taker",)),
    Batch13ArmSpec("S32_LS|2H|fixed_4_0r", "S32", "2H", _FIXED_4R, ("taker_taker",)),
    Batch13ArmSpec("C43_LS|2H|fixed_2_0r", "C43", "2H", _FIXED_2R, ("taker_taker",)),
    Batch13ArmSpec("S43_LS|2H|fixed_2_0r", "S43", "2H", _FIXED_2R, ("taker_taker",)),
    # 30m (taker_taker + maker_taker realista)
    Batch13ArmSpec(
        "C34_LS|30m|fixed_3_5r", "C34", "30m", _FIXED_3_5R, ("taker_taker", "maker_taker")
    ),
    Batch13ArmSpec(
        "C51_LS|30m|fixed_3_5r", "C51", "30m", _FIXED_3_5R, ("taker_taker", "maker_taker")
    ),
    Batch13ArmSpec(
        "C35_LS|30m|hybrid_p50_2_0r", "C35", "30m", _HYB_2R, ("taker_taker", "maker_taker")
    ),
    Batch13ArmSpec(
        "S20_LS|30m|hybrid_p50_2_0r", "S20", "30m", _HYB_2R, ("taker_taker", "maker_taker")
    ),
)


def apply_local_ema_filter(
    entries: Sequence[EntrySignal],
    bars: Sequence[OHLCVBar],
    ema_period: int = 100,
) -> list[EntrySignal]:
    """Filtro causal local: LONG exige close > EMA(period); SHORT exige close < EMA(period)."""
    closes = [b.close for b in bars]
    ema_vals = ema(closes, ema_period)
    out: list[EntrySignal] = []
    for sig in entries:
        idx = sig.signal_bar_index
        if idx < 0 or idx >= len(bars):
            continue
        ev = ema_vals[idx]
        if not math.isfinite(ev):
            continue
        if sig.side == "LONG" and closes[idx] > ev:
            out.append(sig)
        elif sig.side == "SHORT" and closes[idx] < ev:
            out.append(sig)
    return out


def apply_causal_filter(
    entries: Sequence[EntrySignal],
    bars: Sequence[OHLCVBar],
    macro_4h: Sequence[OHLCVBar],
    filter_mode: FilterMode,
) -> list[EntrySignal]:
    if filter_mode == "4H_EMA200_CAUSAL":
        return apply_macro_regime_filter(entries, bars, macro_4h, ema_period=200)
    if filter_mode == "LOCAL_EMA100_CAUSAL":
        return apply_local_ema_filter(entries, bars, ema_period=100)
    return list(entries)


def _calc_pf(vals: Sequence[float]) -> float | None:
    w = sum(v for v in vals if v > 0.0)
    lo = abs(sum(v for v in vals if v < 0.0))
    return round(w / lo, 4) if lo > 0.0 else None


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
    partial_done: bool = False
    trailing_on: bool = False
    intrabar_entry_bar: int = -1
    legs_info: list[tuple[int, float, float]] = field(default_factory=list)


def simulate_bidirectional_portfolio(
    *,
    assets_data: dict[str, tuple[ContractSpec, Sequence[OHLCVBar]]],
    signals_by_sym: dict[str, Sequence[EntrySignal]],
    atr_by_sym: dict[str, list[float]],
    qvol_by_sym: dict[str, list[float]],
    exit_mode: ExitModeSpec,
    timeframe: str,
    profile: AccountProfile,
    exec_mode: ExecMode,
    tie_breaker: Literal["volume_24h", "alphabetical"] = "volume_24h",
) -> dict[str, Any]:
    """Simulador causal multi-ativo LONG_AND_SHORT (2 slots globais) separando LONG/SHORT/TOTAL."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")

    exit_cfg = exit_mode.to_exit_config(timeframe)
    costs = _taker_cost_model()
    lookback = _BARS_PER_24H.get(timeframe, 12)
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
    closed_records: list[tuple[Literal["LONG", "SHORT"], float, float, float, float]] = []
    # (side, net_pnl, r_mult, st01, st03)
    rej: Counter[str] = Counter()
    liqs = 0
    liqs_by_side: Counter[str] = Counter()
    bar_counter = 0

    def _close_leg(
        p: _OpenPos, leg_qty: float, raw_px: float, exit_ts: int, is_liq: bool = False
    ) -> None:
        nonlocal cash, liqs
        if is_liq:
            exec_px = p.liq_px
            fee_u = leg_qty * exec_px * TAKER_FEE
            margin_share = p.margin_usdt
            net_exec = -margin_share
            liqs += 1
            liqs_by_side[p.side] += 1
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

    cap = profile.capital_usdt
    tot_abs_pnl = sum(abs(x[1]) for x in closed_records)

    def _side_stats(
        label: str, recs: list[tuple[Any, float, float, float, float]]
    ) -> dict[str, Any]:
        nt = len(recs)
        pnls = [x[1] for x in recs]
        rs = [x[2] for x in recs]
        st01 = [x[3] for x in recs]
        st03 = [x[4] for x in recs]
        wins = sum(1 for v in pnls if v > 0.0)
        net = sum(pnls)
        abs_contrib = (100.0 * sum(abs(v) for v in pnls) / tot_abs_pnl) if tot_abs_pnl > 0 else 0.0
        return {
            "side_slice": label,
            "trades_closed": nt,
            "insufficient_evidence": nt < 30,
            "win_rate_pct": round(100.0 * wins / nt, 2) if nt else 0.0,
            "net_return_usdt": round(net, 4),
            "net_return_pct": round(100.0 * net / cap, 2),
            "profit_factor": _calc_pf(pnls),
            "expectancy_r": round(sum(rs) / nt, 4) if nt else 0.0,
            "abs_pnl_share_pct": round(abs_contrib, 2),
            "stress_001_net_usdt": round(sum(st01), 4),
            "stress_003_net_usdt": round(sum(st03), 4),
            "max_drawdown_pct": round(max_dd_pct, 2) if label == "TOTAL" else None,
            "liquidations": liqs if label == "TOTAL" else liqs_by_side.get(label, 0),
            "rej_maxP": rej.get("MAX_POSITIONS_REACHED", 0) if label == "TOTAL" else None,
            "rej_minQ": rej.get("BELOW_MIN_QTY", 0) if label == "TOTAL" else None,
            "rej_minN": rej.get("BELOW_MIN_NOTIONAL", 0) if label == "TOTAL" else None,
            "rej_liqS": rej.get("STOP_BEYOND_LIQUIDATION", 0) if label == "TOTAL" else None,
            "rej_noM": rej.get("NO_AVAILABLE_MARGIN", 0) if label == "TOTAL" else None,
            "rej_maxRisk": rej.get("MAX_TOTAL_RISK_REACHED", 0) if label == "TOTAL" else None,
        }

    long_recs = [x for x in closed_records if x[0] == "LONG"]
    short_recs = [x for x in closed_records if x[0] == "SHORT"]
    return {
        "rows": [
            _side_stats("TOTAL", closed_records),
            _side_stats("LONG", long_recs),
            _side_stats("SHORT", short_recs),
        ]
    }


def _collect_window_symbol(
    *,
    api: BitgetPublicClient,
    symbol: str,
    window: WindowSpec,
    macro_warmup_days: int = 45,
) -> tuple[dict[str, tuple[OHLCVBar, ...]], list[dict[str, Any]], dict[str, Any]]:
    series: dict[str, tuple[OHLCVBar, ...]] = {}
    q_rows: list[dict[str, Any]] = []
    for tf in ("1H", "30m"):
        mkt, qm = api.fetch_candles(
            symbol=symbol,
            timeframe=tf,
            start_ms=window.start_ms,
            end_ms=window.end_ms,
            is_mark_price=False,
        )
        mark, qk = api.fetch_candles(
            symbol=symbol,
            timeframe=tf,
            start_ms=window.start_ms,
            end_ms=window.end_ms,
            is_mark_price=True,
        )
        merged = _merge_mark_bars(mkt, mark)
        series[tf] = merged
        for kind, q in (("market", qm), ("mark", qk)):
            q_rows.append(
                {
                    "window_id": window.window_id,
                    "symbol": symbol,
                    "timeframe": tf,
                    "kind": kind,
                    "raw_count": q.raw_count,
                    "valid_count": q.valid_count,
                    "gaps_count": len(q.gaps),
                    "missing_bars_total": q.missing_bars_total,
                    "is_clean": q.is_clean,
                    "first_bar_utc": iso_utc(q.first_timestamp_ms),
                    "last_bar_open_utc": iso_utc(q.last_timestamp_ms),
                }
            )
    bars_2h, _ = aggregate_1h_to_2h(series["1H"])
    series["2H"] = bars_2h

    start_4h = window.start_ms - macro_warmup_days * 24 * 3_600_000
    mkt_4h, q4 = api.fetch_candles(
        symbol=symbol, timeframe="4H", start_ms=start_4h, end_ms=window.end_ms, is_mark_price=False
    )
    series["4H"] = mkt_4h
    q_rows.append(
        {
            "window_id": window.window_id,
            "symbol": symbol,
            "timeframe": "4H",
            "kind": "market",
            "raw_count": q4.raw_count,
            "valid_count": q4.valid_count,
            "gaps_count": len(q4.gaps),
            "missing_bars_total": q4.missing_bars_total,
            "is_clean": q4.is_clean,
            "first_bar_utc": iso_utc(q4.first_timestamp_ms),
            "last_bar_open_utc": iso_utc(q4.last_timestamp_ms),
        }
    )

    avail = {
        "window_id": window.window_id,
        "symbol": symbol,
        "bars_1h": len(series["1H"]),
        "bars_2h": len(series["2H"]),
        "bars_30m": len(series["30m"]),
        "bars_4h": len(series["4H"]),
        "first_30m_utc": iso_utc(series["30m"][0].timestamp_ms) if series["30m"] else "",
        "last_30m_utc": iso_utc(series["30m"][-1].close_timestamp_ms) if series["30m"] else "",
        "available": len(series["2H"]) >= 50 and len(series["30m"]) >= 100,
    }
    return series, q_rows, avail


def run_batch13_collect_shard(
    *,
    shard_index: int,
    num_shards: int,
    output_dir: Path,
    cache_dir: Path,
    request_interval_seconds: float = 0.08,
) -> dict[str, Any]:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    syms = tuple(s for i, s in enumerate(BATCH12_SYMBOLS) if i % num_shards == shard_index)
    out_s = output_dir / "shards" / f"shard_{shard_index}"
    out_s.mkdir(parents=True, exist_ok=True)
    api = BitgetPublicClient(
        cache=MarketDataCache(cache_dir), request_interval_seconds=request_interval_seconds
    )
    api.fetch_contracts(use_cache=True)

    q_all: list[dict[str, Any]] = []
    av_all: list[dict[str, Any]] = []
    for win in BATCH13_WINDOWS:
        for sym in syms:
            _, q_rows, avail = _collect_window_symbol(api=api, symbol=sym, window=win)
            q_all.extend(q_rows)
            av_all.append(avail)
            print(
                f"[shard {shard_index}] {win.window_id} {sym}: "
                f"2H={avail['bars_2h']} 30m={avail['bars_30m']} avail={avail['available']}",
                flush=True,
            )
    write_csv(out_s / "quality.csv", q_all)
    write_csv(out_s / "availability.csv", av_all)
    return {"shard_index": shard_index, "symbols": list(syms), "quality_rows": len(q_all)}


def run_batch13_aggregate_and_simulate(
    *,
    num_shards: int,
    output_dir: Path,
    cache_dir: Path,
) -> dict[str, Any]:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    import csv

    all_q: list[dict[str, Any]] = []
    all_av: list[dict[str, Any]] = []
    for idx in range(num_shards):
        sd = output_dir / "shards" / f"shard_{idx}"
        with (sd / "quality.csv").open(encoding="utf-8") as fp:
            all_q.extend(csv.DictReader(fp))
        with (sd / "availability.csv").open(encoding="utf-8") as fp:
            all_av.extend(csv.DictReader(fp))

    api = BitgetPublicClient(cache=MarketDataCache(cache_dir), request_interval_seconds=0.05)
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    cfg = load_lab_config()
    p20, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))

    results_rows: list[dict[str, Any]] = []
    for win in BATCH13_WINDOWS:
        # Carrega ativos disponíveis diretamente do cache (zero imputação)
        assets_tf: dict[str, dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]]] = {
            "2H": {},
            "30m": {},
        }
        macro_map: dict[str, tuple[OHLCVBar, ...]] = {}
        atr_tf: dict[str, dict[str, list[float]]] = {"2H": {}, "30m": {}}
        qvol_tf: dict[str, dict[str, list[float]]] = {"2H": {}, "30m": {}}

        for sym in BATCH12_SYMBOLS:
            if sym not in contracts:
                continue
            series, _, avail = _collect_window_symbol(api=api, symbol=sym, window=win)
            if not avail["available"]:
                continue
            ct = contracts[sym]
            macro_map[sym] = series["4H"]
            for tf in ("2H", "30m"):
                bars = series[tf]
                assets_tf[tf][sym] = (ct, bars)
                atr_tf[tf][sym] = _compute_atr_filled(bars, ct.tick_size, 14)
                pq = [0.0] * (len(bars) + 1)
                for bi, b in enumerate(bars):
                    pq[bi + 1] = pq[bi] + max(0.0, b.volume * b.close)
                qvol_tf[tf][sym] = pq

        print(
            f"[{win.window_id}] Simulating 12 arms x 3 filters | "
            f"2H syms={len(assets_tf['2H'])} 30m syms={len(assets_tf['30m'])}",
            flush=True,
        )

        # Pré-gera sinais brutos LONG_AND_SHORT por (strategy_id, timeframe)
        raw_sigs_cache: dict[tuple[str, str], dict[str, list[EntrySignal]]] = {}
        for arm in BATCH13_ARMS:
            ck = (arm.strategy_id, arm.timeframe)
            if ck not in raw_sigs_cache:
                d: dict[str, list[EntrySignal]] = {}
                for sym, (_, bars) in assets_tf[arm.timeframe].items():
                    re_e, _ = generate_strategy_signals(
                        strategy_id=arm.strategy_id,
                        bars=bars,
                        side_mode="LONG_AND_SHORT",
                        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                        exit_config=ExitManagementConfig(
                            target_r_multiple=2.0, allow_signal_exit=False
                        ),
                    )
                    d[sym] = re_e
                raw_sigs_cache[ck] = d

            raw_by_sym = raw_sigs_cache[ck]
            for fmode in FILTER_MODES:
                filt_by_sym = {
                    sym: apply_causal_filter(
                        raw_by_sym[sym], assets_tf[arm.timeframe][sym][1], macro_map[sym], fmode
                    )
                    for sym in raw_by_sym
                }
                for prof in (p50, p20):
                    for em in arm.exec_modes:
                        sim = simulate_bidirectional_portfolio(
                            assets_data=assets_tf[arm.timeframe],
                            signals_by_sym=filt_by_sym,
                            atr_by_sym=atr_tf[arm.timeframe],
                            qvol_by_sym=qvol_tf[arm.timeframe],
                            exit_mode=arm.exit_mode,
                            timeframe=arm.timeframe,
                            profile=prof,
                            exec_mode=em,
                            tie_breaker="volume_24h",
                        )
                        for srow in sim["rows"]:
                            results_rows.append(
                                {
                                    "window_id": win.window_id,
                                    "window_label": win.label,
                                    "symbols_count": len(assets_tf[arm.timeframe]),
                                    "arm_id": arm.arm_id,
                                    "strategy_id": arm.strategy_id,
                                    "timeframe": arm.timeframe,
                                    "exit_mode": arm.exit_mode.mode_id,
                                    "filter_mode": fmode,
                                    "profile_id": prof.id,
                                    "exec_mode": em,
                                    **srow,
                                }
                            )

    av_2024 = [r for r in all_av if r["window_id"] == "W2_2024_BULL_MIX"]
    write_csv(output_dir / "data_quality_report.csv", all_q)
    write_csv(output_dir / "availability_all_windows.csv", all_av)
    write_csv(output_dir / "availability_2024.csv", av_2024)
    write_csv(output_dir / "bidirectional_results.csv", results_rows)

    manifest = {
        "batch": "lote_empirico_13_bidirecional_multi_regime",
        "git_commit_sha": resolve_git_commit_sha(),
        "generated_at_utc": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "windows": [
            {
                "window_id": w.window_id,
                "label": w.label,
                "start": w.start_str,
                "end": w.end_str,
            }
            for w in BATCH13_WINDOWS
        ],
        "symbols_requested": list(BATCH12_SYMBOLS),
        "symbols_available_2024": sum(1 for r in av_2024 if str(r["available"]) == "True"),
        "symbols_excluded_2024": [
            r["symbol"] for r in av_2024 if str(r["available"]) != "True"
        ],
        "filter_modes": list(FILTER_MODES),
        "arms": [a.arm_id for a in BATCH13_ARMS],
        "caveats": list(BATCH13_CAVEATS),
        "counts": {
            "data_quality_rows": len(all_q),
            "availability_rows": len(all_av),
            "bidirectional_results_rows": len(results_rows),
        },
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest
