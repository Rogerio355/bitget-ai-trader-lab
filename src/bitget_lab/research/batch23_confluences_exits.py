"""Lote Empírico 23 — Confluências Causais (1C + 1O) e Novos Modelos de Saída/Stop (Offline).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; zero API keys; zero chamadas à API Bitget.
- Reaproveita 100% o cache local do Lote 13 (trava `_forbid_http`, nenhum holdout novo).
- Sem alterações nos 15 workflows de paper trading, painel unificado ou paper-state/*.
- Duas janelas opostas: W1_2025_2026_BEAR_MIX (20 moedas) e W2_2024_BULL_MIX (17 moedas reais,
  zero imputação).
- Modo `taker_taker`, 5x isolado, 2 slots globais, `tie_breaker="volume_24h"`.
- Parte A — Confluências causais (1C + 1O) em `2H`, `4H` e `6H` (`LONG` e `SHORT` separados):
  * Candles líderes: `C05`, `C34`, `C43`, `C47`, `C50`, `C51`.
  * Confirmações de estado no fechamento da barra (zero look-ahead): `NONE` (controle),
    `VOL_SMA20` (`volume > SMA20_vol`), `S14` (`EMA7/EMA200`), `S19` (`EMA50/EMA200`),
    `S25` (`SMA50/SMA200`), `S32` (`Triple SMA 20/50/200`), `S59` (`Supertrend 10/3.0`),
    `S60` (`Ichimoku 9/26/52/26`).
  * Filtro macro causal `4H_EMA200_CAUSAL` e saída padronizada `fixed_2_0r`.
- Parte B — Novos modelos de saída/stop sobre os 4 campeões ativos:
  * `C05_LONG_HYBRID | 4H`, `C43_LS_2R | 2H`, `S32_LS_HYBRID | 6H`, `S14_LS_2R | 6H`.
  * Variantes: `native_baseline`, `time_stop_12`, `time_stop_24`, `swing5_cap_3atr`
    (swing low/high das últimas 5 barras fechadas, cap máximo em `3.0× ATR(14)`).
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
from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.engine.types import TradeSide
from bitget_lab.indicators import ema, ichimoku, sma, supertrend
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

Batch23Tf = Literal["2H", "4H", "6H"]
SideDir = Literal["LONG", "SHORT"]
StopOverride = Literal["native", "swing5_cap_3atr"]

BATCH23_TIMEFRAMES: tuple[Batch23Tf, ...] = ("2H", "4H", "6H")
BATCH23_SIDES: tuple[SideDir, ...] = ("LONG", "SHORT")
BATCH23_CANDLES: tuple[str, ...] = ("C05", "C34", "C43", "C47", "C50", "C51")
BATCH23_CONFIRMS: tuple[str, ...] = (
    "NONE",
    "VOL_SMA20",
    "S14",
    "S19",
    "S25",
    "S32",
    "S59",
    "S60",
)

_BARS_PER_24H: dict[Batch23Tf, int] = {"2H": 12, "4H": 6, "6H": 4}
_HOURS_BY_TF: dict[Batch23Tf, int] = {"2H": 2, "4H": 4, "6H": 6}
W1_ID = "W1_2025_2026_BEAR_MIX"
W2_ID = "W2_2024_BULL_MIX"

_FIXED_2R = ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0)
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

BATCH23_CAVEATS: tuple[str, ...] = (
    "offline_cache_only: zero chamadas à API pública da Bitget; dados carregados "
    "exclusivamente do cache local do Lote 13 (batch13-shard-0..4, Run 52400568469).",
    "no_new_holdout_unlocked: estudo multi-regime sobre W1_2025_2026_BEAR_MIX (20 moedas) "
    "e W2_2024_BULL_MIX (17 moedas reais, zero imputação) sem desbloquear holdout novo.",
    "confluence_state_definition: confirmações S14/S19/S25/S32/S59/S60 e VOL_SMA20 avaliam o "
    "estado causal do indicador NO FECHAMENTO da barra de sinal (i), antes da abertura de i+1.",
    "structural_stop_causality: `swing5_cap_3atr` usa min(low)/max(high) das últimas 5 barras "
    "fechadas [i-4..i] e limita a distância máxima em 3.0× ATR(14) sobre o preço real de fill; "
    "gaps além do swing são rejeitados como `INVALID_STOP_LEVEL`.",
    "time_stop_causality: `time_stop_12` e `time_stop_24` fecham a mercado no `close` da barra "
    "em que `(cur_idx - entry_bar_idx) >= N`, após checar liquidação, stop, parcial e alvo.",
    "availability_2024: INITUSDT, HOMEUSDT e SKYAIUSDT inexistem em W2_2024 (zero imputação).",
)


@dataclass(frozen=True)
class ChampionSpec:
    champion_id: str
    strategy_id: str
    timeframe: Batch23Tf
    side_mode: SideMode
    exit_mode: ExitModeSpec


ACTIVE_CHAMPIONS: tuple[ChampionSpec, ...] = (
    ChampionSpec("C05_LONG_HYBRID", "C05", "4H", "LONG", _HYB_2R),
    ChampionSpec("C43_LS_2R", "C43", "2H", "LONG_AND_SHORT", _FIXED_2R),
    ChampionSpec("S32_LS_HYBRID", "S32", "6H", "LONG_AND_SHORT", _HYB_2R),
    ChampionSpec("S14_LS_2R", "S14", "6H", "LONG_AND_SHORT", _FIXED_2R),
)


@dataclass(frozen=True)
class ExitStopVariant:
    variant_id: str
    time_stop_bars: int | None
    stop_override: StopOverride


PART_B_VARIANTS: tuple[ExitStopVariant, ...] = (
    ExitStopVariant("native_baseline", None, "native"),
    ExitStopVariant("time_stop_12", 12, "native"),
    ExitStopVariant("time_stop_24", 24, "native"),
    ExitStopVariant("swing5_cap_3atr", None, "swing5_cap_3atr"),
)


@dataclass
class _ArmedOrd:
    symbol: str
    sig: EntrySignal
    armed_bar: int
    expiry_bar: int
    atr_val: float
    score: float
    swing_level: float | None


@dataclass
class _OpenPos:
    symbol: str
    side: TradeSide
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
    initial_risk_usdt: float
    risk_usdt: float
    intrabar_entry_bar: int = -1
    partial_done: bool = False
    trailing_on: bool = False
    realized_leg_net: float = 0.0
    exit_fees: float = 0.0
    legs_info: list[tuple[int, float, float]] = field(default_factory=list)


def _forbid_http(url: str, params: dict[str, Any]) -> dict[str, Any]:
    raise RuntimeError(f"OFFLINE_CACHE_ONLY: HTTP call forbidden ({url}, {params})")


def _calc_pf(pnls: Sequence[float]) -> float | None:
    gw = sum(v for v in pnls if v > 0.0)
    gl = abs(sum(v for v in pnls if v < 0.0))
    if gl <= 0.0:
        return None if gw <= 0.0 else 999.0
    return round(gw / gl, 4)


def compute_causal_confirm_masks(
    bars: Sequence[OHLCVBar],
) -> dict[tuple[str, SideDir], list[bool]]:
    """Pré-calcula máscaras booleanas 100% causais no fechamento da barra (1C + 1O)."""
    n = len(bars)
    closes = [b.close for b in bars]
    highs = [b.high for b in bars]
    lows = [b.low for b in bars]
    vols = [b.volume for b in bars]

    e7 = ema(closes, 7)
    e50 = ema(closes, 50)
    e200 = ema(closes, 200)
    s20 = sma(closes, 20)
    s50 = sma(closes, 50)
    s200 = sma(closes, 200)
    v20 = sma(vols, 20)
    st = supertrend(highs, lows, closes, 10, 3.0)
    ich = ichimoku(highs, lows, closes, 9, 26, 52, 26)

    masks: dict[tuple[str, SideDir], list[bool]] = {
        (cid, sd): [False] * n for cid in BATCH23_CONFIRMS for sd in BATCH23_SIDES
    }
    for i in range(n):
        masks[("NONE", "LONG")][i] = True
        masks[("NONE", "SHORT")][i] = True

        if math.isfinite(v20[i]) and vols[i] > v20[i]:
            masks[("VOL_SMA20", "LONG")][i] = True
            masks[("VOL_SMA20", "SHORT")][i] = True

        if math.isfinite(e7[i]) and math.isfinite(e200[i]):
            if e7[i] > e200[i]:
                masks[("S14", "LONG")][i] = True
            elif e7[i] < e200[i]:
                masks[("S14", "SHORT")][i] = True

        if math.isfinite(e50[i]) and math.isfinite(e200[i]):
            if e50[i] > e200[i]:
                masks[("S19", "LONG")][i] = True
            elif e50[i] < e200[i]:
                masks[("S19", "SHORT")][i] = True

        if math.isfinite(s50[i]) and math.isfinite(s200[i]):
            if s50[i] > s200[i]:
                masks[("S25", "LONG")][i] = True
            elif s50[i] < s200[i]:
                masks[("S25", "SHORT")][i] = True

        if math.isfinite(s20[i]) and math.isfinite(s50[i]) and math.isfinite(s200[i]):
            if s20[i] > s50[i] > s200[i]:
                masks[("S32", "LONG")][i] = True
            elif s20[i] < s50[i] < s200[i]:
                masks[("S32", "SHORT")][i] = True

        if st.direction[i] == 1:
            masks[("S59", "LONG")][i] = True
        elif st.direction[i] == -1:
            masks[("S59", "SHORT")][i] = True

        tk = ich.tenkan_sen[i]
        kj = ich.kijun_sen[i]
        sa = ich.senkou_span_a[i]
        sb = ich.senkou_span_b[i]
        if math.isfinite(tk) and math.isfinite(kj) and math.isfinite(sa) and math.isfinite(sb):
            ctop = max(sa, sb)
            cbot = min(sa, sb)
            if closes[i] > ctop and tk > kj:
                masks[("S60", "LONG")][i] = True
            elif closes[i] < cbot and tk < kj:
                masks[("S60", "SHORT")][i] = True

    return masks


def compute_swing5_structural_stop(
    *,
    side: TradeSide,
    entry_price: float,
    swing_level: float,
    atr_value: float,
    tick_size: float,
    atr_cap_mult: float = 3.0,
) -> float:
    """Stop estrutural causal (swing 5 barras fechadas) limitado a `atr_cap_mult × ATR(14)`."""
    if not (math.isfinite(entry_price) and math.isfinite(swing_level) and math.isfinite(atr_value)):
        raise ValueError("Non-finite stop inputs.")
    if atr_value <= 0.0:
        raise ValueError("ATR must be positive.")
    max_dist = atr_cap_mult * atr_value
    if side == "LONG":
        raw_dist = entry_price - swing_level
        if raw_dist <= 0.0:
            raise ValueError("LONG swing low is not below entry price.")
        dist = min(raw_dist, max_dist)
        aligned = round_price_to_tick(entry_price - dist, tick_size, mode="down")
        if aligned >= entry_price:
            raise ValueError("Aligned LONG structural stop must be below entry.")
        return aligned

    raw_dist = swing_level - entry_price
    if raw_dist <= 0.0:
        raise ValueError("SHORT swing high is not above entry price.")
    dist = min(raw_dist, max_dist)
    aligned = round_price_to_tick(entry_price + dist, tick_size, mode="up")
    if aligned <= entry_price:
        raise ValueError("Aligned SHORT structural stop must be above entry.")
    return aligned


def simulate_batch23_portfolio(
    *,
    assets_data: dict[str, tuple[ContractSpec, Sequence[OHLCVBar]]],
    signals_by_sym: dict[str, Sequence[EntrySignal]],
    atr_by_sym: dict[str, list[float]],
    qvol_by_sym: dict[str, list[float]],
    exit_mode: ExitModeSpec,
    timeframe: Batch23Tf,
    profile: AccountProfile,
    time_stop_bars: int | None = None,
    stop_override: StopOverride = "native",
) -> dict[str, Any]:
    """Simulador causal unificado (`2H`/`4H`/`6H`, `taker_taker`, 2 slots, time-stop e swing5)."""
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
    armed_orders: list[_ArmedOrd] = []
    closed_records: list[tuple[TradeSide, float, float, float, float]] = []
    rej: Counter[str] = Counter()
    liqs = 0
    liqs_by_side: Counter[str] = Counter()
    time_stops_closed = 0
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

        ordered = sorted(armed_orders, key=lambda o: (o.armed_bar, -o.score, o.symbol))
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

            if (
                time_stop_bars is not None
                and pos.open_qty > 0.0
                and (cur_idx - pos.entry_bar_idx) >= time_stop_bars
            ):
                _close_leg(pos, pos.open_qty, bar.close, bar.close_timestamp_ms)
                time_stops_closed += 1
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
            score = pq[si + 1] - pq[max(0, si - lookback + 1)]
            eb = 1 if sig.order_type == "MARKET_NEXT_OPEN" else sig.expiry_bars
            armed_orders.append(
                _ArmedOrd(sym, sig, si, si + eb, atr_by_sym[sym][si], score, swing_lvl)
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
            "time_stops_closed": time_stops_closed if label == "TOTAL" else None,
            "rej_maxP": rej.get("MAX_POSITIONS_REACHED", 0) if label == "TOTAL" else None,
            "rej_minQ": rej.get("BELOW_MIN_QTY", 0) if label == "TOTAL" else None,
            "rej_minN": rej.get("BELOW_MIN_NOTIONAL", 0) if label == "TOTAL" else None,
            "rej_liqS": rej.get("STOP_BEYOND_LIQUIDATION", 0) if label == "TOTAL" else None,
            "rej_noM": rej.get("NO_AVAILABLE_MARGIN", 0) if label == "TOTAL" else None,
            "rej_maxRisk": rej.get("MAX_TOTAL_RISK_REACHED", 0) if label == "TOTAL" else None,
            "rej_invalidStop": rej.get("INVALID_STOP_LEVEL", 0) if label == "TOTAL" else None,
        }

    return {
        "rows": [
            _side_stats("TOTAL", closed_records),
            _side_stats("LONG", [x for x in closed_records if x[0] == "LONG"]),
            _side_stats("SHORT", [x for x in closed_records if x[0] == "SHORT"]),
        ]
    }


def _load_window_tf_data(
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
    dict[Batch23Tf, dict[str, dict[tuple[str, SideDir], list[bool]]]],
]:
    assets_tf: dict[Batch23Tf, dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]]] = {
        tf: {} for tf in BATCH23_TIMEFRAMES
    }
    macro_map: dict[str, tuple[OHLCVBar, ...]] = {}
    atr_tf: dict[Batch23Tf, dict[str, list[float]]] = {tf: {} for tf in BATCH23_TIMEFRAMES}
    qvol_tf: dict[Batch23Tf, dict[str, list[float]]] = {tf: {} for tf in BATCH23_TIMEFRAMES}
    masks_tf: dict[Batch23Tf, dict[str, dict[tuple[str, SideDir], list[bool]]]] = {
        tf: {} for tf in BATCH23_TIMEFRAMES
    }

    start_4h = start_ms - macro_warmup_days * 24 * 3_600_000
    for sym in BATCH12_SYMBOLS:
        if sym not in contracts:
            continue
        mkt_1h, _ = api.fetch_candles(
            symbol=sym, timeframe="1H", start_ms=start_ms, end_ms=end_ms, is_mark_price=False
        )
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
            masks_tf[tf][sym] = compute_causal_confirm_masks(bars)
    return assets_tf, macro_map, atr_tf, qvol_tf, masks_tf


def _write_readme(
    output_dir: Path,
    manifest: dict[str, Any],
    part_a_top: list[dict[str, Any]],
    part_b_comp: list[dict[str, Any]],
    baselines: list[dict[str, Any]],
) -> None:
    c = manifest["counts"]
    lines = [
        "# Lote Empírico 23 — Confluências Causais (`1C + 1O`) e Novos Modelos de Saída/Stop",
        "",
        f"- **Fonte de dados:** `{manifest['cache_source']}` — **zero chamadas à API Bitget**.",
        "- **Travas:** `LIVE_TRADING_ENABLED = False`, zero API keys, nenhum holdout novo.",
        "- **Configuração:** `taker_taker`, `5x` isolado, `2` slots globais, "
        "`tie_breaker=\"volume_24h\"`, filtro macro `4H_EMA200_CAUSAL`.",
        f"- **Parte A (`1C + 1O` em `2H`/`4H`/`6H`):** `{c['part_a_simulations']}` sims "
        f"(`{c['part_a_pairs_total']}` pares avaliados; `{c['part_a_both_pos_pairs']}` pos. em "
        f"W1+W2; `{c['part_a_both_st03_suff']}` pos. em W1+W2 + `St03>0` + `n>=30`).",
        f"- **Parte B (4 campeões × 4 variantes de saída/stop):** "
        f"`{c['part_b_simulations']}` sims.",
        "",
        "## 1. Baselines Ativos de Referência (`reference_50_5x` e `reference_20_5x`)",
        "",
        "| Campeão | TF | Lado | Janela | Perfil | Trades | WR% | Ret% | PF | E[R] | DD% | St03% "
        "| Liq |",
        "|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for b in baselines:
        if b["side_slice"] != "TOTAL":
            continue
        bt = f"{b['trades_closed']}{'*' if b['insufficient_evidence'] else ''}"
        lines.append(
            f"| `{b['champion_id']}` | `{b['timeframe']}` | `{b['side_mode']}` "
            f"| `{b['window_id'][:2]}` | `{b['profile_id']}` | {bt} | {b['win_rate_pct']}% "
            f"| {b['net_return_pct']}% | {b['profit_factor']} | {b['expectancy_r']} "
            f"| {b['max_drawdown_pct']}% | {b['stress_003_net_pct']}% | {b['liquidations']} |"
        )

    lines += [
        "",
        "## 2. Parte A — Top 20 Confluências (`1C + 1O`, `reference_50_5x`, `fixed_2_0r`)",
        "",
        "| TF | Lado | Candle | Confirm | W1 tr | W1 Ret% | W1 PF | W1 DD% | W1 St03% "
        "| W2 tr | W2 Ret% | W2 PF | W2 DD% | W2 St03% | ΔMin vs NONE |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in [x for x in part_a_top if x["profile_id"] == "reference_50_5x"][:20]:
        w1_t = f"{r['w1_trades']}{'*' if r['w1_trades'] < 30 else ''}"
        w2_t = f"{r['w2_trades']}{'*' if r['w2_trades'] < 30 else ''}"
        d_none = r.get("delta_min_ret_pct_vs_none")
        d_str = f"{d_none:+.2f}%" if d_none is not None else "—"
        lines.append(
            f"| `{r['timeframe']}` | `{r['side']}` | `{r['candle_id']}` | `{r['confirm_id']}` "
            f"| {w1_t} | {r['w1_net_return_pct']}% | {r['w1_pf']} | {r['w1_dd_pct']}% "
            f"| {r['w1_st03_pct']}% | {w2_t} | {r['w2_net_return_pct']}% | {r['w2_pf']} "
            f"| {r['w2_dd_pct']}% | {r['w2_st03_pct']}% | {d_str} |"
        )

    lines += [
        "",
        "## 3. Parte B — Time-Stop (`N=12/24`) e Stop Estrutural (`swing5_cap_3atr`)",
        "",
        "| Campeão | Variante | Perfil | W1 tr | W1 Ret% | W1 PF | W1 E[R] | W1 DD% | W1 St03% "
        "| W2 tr | W2 Ret% | W2 PF | W2 E[R] | W2 DD% | W2 St03% | ΔMinRet | TS(W1/W2) |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for r in part_b_comp:
        w1_t = f"{r['w1_trades']}{'*' if r['w1_trades'] < 30 else ''}"
        w2_t = f"{r['w2_trades']}{'*' if r['w2_trades'] < 30 else ''}"
        lines.append(
            f"| `{r['champion_id']}` | `{r['variant_id']}` | `{r['profile_id']}` "
            f"| {w1_t} | {r['w1_net_return_pct']}% | {r['w1_pf']} | {r['w1_er']} "
            f"| {r['w1_dd_pct']}% | {r['w1_st03_pct']}% | {w2_t} | {r['w2_net_return_pct']}% "
            f"| {r['w2_pf']} | {r['w2_er']} | {r['w2_dd_pct']}% | {r['w2_st03_pct']}% "
            f"| {r['delta_min_ret_pct_vs_native']:+.2f}% "
            f"| {r['w1_time_stops']}/{r['w2_time_stops']} |"
        )

    lines += ["", "_`*` indica `insufficient_evidence` (`< 30` trades fechados)._", ""]
    lines += ["## 4. Ressalvas", ""]
    for cv in BATCH23_CAVEATS:
        lines.append(f"- {cv}")
    (output_dir / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_batch23_confluences_exits_study(
    *,
    cache_dir: Path,
    output_dir: Path,
    cache_source_label: str = "batch13-shard-0..4 (Run 52400568469)",
) -> dict[str, Any]:
    """Executa Lote 23 100% offline (Parte A: 1C+1O; Parte B: time-stop e swing5)."""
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

    baseline_rows: list[dict[str, Any]] = []
    baseline_lookup: dict[tuple[str, str, str], dict[str, Any]] = {}
    part_a_rows: list[dict[str, Any]] = []
    part_b_rows: list[dict[str, Any]] = []

    for win in BATCH13_WINDOWS:
        print(f"[Lote 23] Carregando cache {win.window_id}...", flush=True)
        assets_tf, macro_map, atr_tf, qvol_tf, masks_tf = _load_window_tf_data(
            api, contracts, win.start_ms, win.end_ms
        )

        # Baselines ativos + Parte B (4 campeões × 4 variantes × 2 perfis)
        for ch in ACTIVE_CHAMPIONS:
            raw_ch: dict[str, list[EntrySignal]] = {}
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
                raw_ch[sym] = apply_causal_filter(
                    raw_e, bars, macro_map[sym], "4H_EMA200_CAUSAL"
                )
            for var in PART_B_VARIANTS:
                for prof in profiles:
                    sim = simulate_batch23_portfolio(
                        assets_data=assets_tf[ch.timeframe],
                        signals_by_sym=raw_ch,
                        atr_by_sym=atr_tf[ch.timeframe],
                        qvol_by_sym=qvol_tf[ch.timeframe],
                        exit_mode=ch.exit_mode,
                        timeframe=ch.timeframe,
                        profile=prof,
                        time_stop_bars=var.time_stop_bars,
                        stop_override=var.stop_override,
                    )
                    for srow in sim["rows"]:
                        rec = {
                            "champion_id": ch.champion_id,
                            "strategy_id": ch.strategy_id,
                            "timeframe": ch.timeframe,
                            "side_mode": ch.side_mode,
                            "exit_mode": ch.exit_mode.mode_id,
                            "variant_id": var.variant_id,
                            "window_id": win.window_id,
                            "symbols_count": len(assets_tf[ch.timeframe]),
                            "profile_id": prof.id,
                            **srow,
                        }
                        part_b_rows.append(rec)
                        if var.variant_id == "native_baseline":
                            baseline_rows.append(rec)
                            if srow["side_slice"] == "TOTAL":
                                baseline_lookup[(ch.champion_id, win.window_id, prof.id)] = rec

        # Parte A — Confluências causais 1C + 1O em 2H, 4H e 6H (LONG e SHORT separados)
        for tf in BATCH23_TIMEFRAMES:
            champ_ref_id = (
                "C43_LS_2R"
                if tf == "2H"
                else ("C05_LONG_HYBRID" if tf == "4H" else "S32_LS_HYBRID")
            )
            for candle_id in BATCH23_CANDLES:
                for side in BATCH23_SIDES:
                    base_filt: dict[str, list[EntrySignal]] = {}
                    for sym, (_, bars) in assets_tf[tf].items():
                        raw_e, _ = generate_strategy_signals(
                            strategy_id=candle_id,
                            bars=bars,
                            side_mode=side,
                            stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                            exit_config=ExitManagementConfig(
                                target_r_multiple=2.0, allow_signal_exit=False
                            ),
                        )
                        base_filt[sym] = apply_causal_filter(
                            raw_e, bars, macro_map[sym], "4H_EMA200_CAUSAL"
                        )
                    for conf_id in BATCH23_CONFIRMS:
                        if conf_id == "NONE":
                            sig_map = base_filt
                        else:
                            sig_map = {}
                            for sym in base_filt:
                                fmask = masks_tf[tf][sym][(conf_id, side)]
                                sig_map[sym] = [
                                    e
                                    for e in base_filt[sym]
                                    if 0 <= e.signal_bar_index < len(fmask)
                                    and fmask[e.signal_bar_index]
                                ]
                        for prof in profiles:
                            sim = simulate_batch23_portfolio(
                                assets_data=assets_tf[tf],
                                signals_by_sym=sig_map,
                                atr_by_sym=atr_tf[tf],
                                qvol_by_sym=qvol_tf[tf],
                                exit_mode=_FIXED_2R,
                                timeframe=tf,
                                profile=prof,
                            )
                            tot = next(x for x in sim["rows"] if x["side_slice"] == "TOTAL")
                            ch_bl = baseline_lookup.get((champ_ref_id, win.window_id, prof.id))
                            part_a_rows.append(
                                {
                                    "window_id": win.window_id,
                                    "symbols_count": len(assets_tf[tf]),
                                    "timeframe": tf,
                                    "side": side,
                                    "candle_id": candle_id,
                                    "confirm_id": conf_id,
                                    "exit_mode": _FIXED_2R.mode_id,
                                    "profile_id": prof.id,
                                    **tot,
                                    "matched_champion_id": champ_ref_id,
                                    "delta_ret_pct_vs_champion": (
                                        round(
                                            float(tot["net_return_pct"])
                                            - float(ch_bl["net_return_pct"]),
                                            2,
                                        )
                                        if ch_bl
                                        else None
                                    ),
                                }
                            )
        print(f"[Lote 23] Janela {win.window_id} concluída.", flush=True)

    # Pareia W1 e W2 para Parte A
    pa_idx: dict[tuple[str, str, str, str, str], dict[str, dict[str, Any]]] = {}
    for r in part_a_rows:
        k = (r["timeframe"], r["side"], r["candle_id"], r["confirm_id"], r["profile_id"])
        pa_idx.setdefault(k, {})[r["window_id"]] = r

    part_a_top: list[dict[str, Any]] = []
    for (tf, side, cid, conf, pid), wm in pa_idx.items():
        w1 = wm[W1_ID]
        w2 = wm[W2_ID]
        n1 = int(w1["trades_closed"])
        n2 = int(w2["trades_closed"])
        r1 = float(w1["net_return_pct"])
        r2 = float(w2["net_return_pct"])
        s1 = float(w1["stress_003_net_pct"])
        s2 = float(w2["stress_003_net_pct"])
        none_wm = pa_idx.get((tf, side, cid, "NONE", pid), {})
        d_none: float | None = None
        if W1_ID in none_wm and W2_ID in none_wm:
            none_min = min(
                float(none_wm[W1_ID]["net_return_pct"]), float(none_wm[W2_ID]["net_return_pct"])
            )
            d_none = round(min(r1, r2) - none_min, 2)
        both_pos = r1 > 0.0 and r2 > 0.0
        both_st03 = s1 > 0.0 and s2 > 0.0
        insuff = n1 < 30 or n2 < 30
        part_a_top.append(
            {
                "timeframe": tf,
                "side": side,
                "candle_id": cid,
                "confirm_id": conf,
                "profile_id": pid,
                "both_positive": both_pos,
                "both_st03_positive": both_st03,
                "insufficient_evidence": insuff,
                "min_ret_pct": round(min(r1, r2), 2),
                "delta_min_ret_pct_vs_none": d_none,
                "w1_trades": n1,
                "w1_wr_pct": w1["win_rate_pct"],
                "w1_net_return_pct": r1,
                "w1_pf": w1["profit_factor"],
                "w1_er": w1["expectancy_r"],
                "w1_dd_pct": w1["max_drawdown_pct"],
                "w1_st01_pct": w1["stress_001_net_pct"],
                "w1_st03_pct": s1,
                "w1_liqs": w1["liquidations"],
                "w2_trades": n2,
                "w2_wr_pct": w2["win_rate_pct"],
                "w2_net_return_pct": r2,
                "w2_pf": w2["profit_factor"],
                "w2_er": w2["expectancy_r"],
                "w2_dd_pct": w2["max_drawdown_pct"],
                "w2_st01_pct": w2["stress_001_net_pct"],
                "w2_st03_pct": s2,
                "w2_liqs": w2["liquidations"],
            }
        )
    part_a_top.sort(
        key=lambda x: (
            not (x["both_positive"] and x["both_st03_positive"] and not x["insufficient_evidence"]),
            not x["both_positive"],
            -float(x["min_ret_pct"]),
        )
    )

    # Pareia W1 e W2 para Parte B (TOTAL)
    pb_idx: dict[tuple[str, str, str], dict[str, dict[str, Any]]] = {}
    for r in part_b_rows:
        if r["side_slice"] != "TOTAL":
            continue
        k = (r["champion_id"], r["variant_id"], r["profile_id"])
        pb_idx.setdefault(k, {})[r["window_id"]] = r

    part_b_comp: list[dict[str, Any]] = []
    for (chid, vid, pid), wm in pb_idx.items():
        w1 = wm[W1_ID]
        w2 = wm[W2_ID]
        nat = pb_idx[(chid, "native_baseline", pid)]
        nat_min = min(float(nat[W1_ID]["net_return_pct"]), float(nat[W2_ID]["net_return_pct"]))
        cur_min = min(float(w1["net_return_pct"]), float(w2["net_return_pct"]))
        part_b_comp.append(
            {
                "champion_id": chid,
                "timeframe": w1["timeframe"],
                "variant_id": vid,
                "profile_id": pid,
                "insufficient_evidence": (
                    int(w1["trades_closed"]) < 30 or int(w2["trades_closed"]) < 30
                ),
                "delta_min_ret_pct_vs_native": round(cur_min - nat_min, 2),
                "w1_trades": w1["trades_closed"],
                "w1_wr_pct": w1["win_rate_pct"],
                "w1_net_return_pct": w1["net_return_pct"],
                "w1_pf": w1["profit_factor"],
                "w1_er": w1["expectancy_r"],
                "w1_dd_pct": w1["max_drawdown_pct"],
                "w1_st01_pct": w1["stress_001_net_pct"],
                "w1_st03_pct": w1["stress_003_net_pct"],
                "w1_liqs": w1["liquidations"],
                "w1_time_stops": w1["time_stops_closed"],
                "w1_invalid_stop_rej": w1["rej_invalidStop"],
                "w2_trades": w2["trades_closed"],
                "w2_wr_pct": w2["win_rate_pct"],
                "w2_net_return_pct": w2["net_return_pct"],
                "w2_pf": w2["profit_factor"],
                "w2_er": w2["expectancy_r"],
                "w2_dd_pct": w2["max_drawdown_pct"],
                "w2_st01_pct": w2["stress_001_net_pct"],
                "w2_st03_pct": w2["stress_003_net_pct"],
                "w2_liqs": w2["liquidations"],
                "w2_time_stops": w2["time_stops_closed"],
                "w2_invalid_stop_rej": w2["rej_invalidStop"],
            }
        )
    part_b_comp.sort(key=lambda x: (x["champion_id"], x["profile_id"], x["variant_id"]))

    write_csv(output_dir / "active_baselines.csv", baseline_rows)
    write_csv(output_dir / "part_a_confluences.csv", part_a_rows)
    write_csv(output_dir / "part_a_top_summary.csv", part_a_top)
    write_csv(output_dir / "part_b_exits_stops.csv", part_b_rows)
    write_csv(output_dir / "part_b_comparison.csv", part_b_comp)
    (output_dir / "results.json").write_text(
        json.dumps(
            {
                "baselines": baseline_rows,
                "part_a_top": part_a_top[:100],
                "part_b_comparison": part_b_comp,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    pa_ref50 = [x for x in part_a_top if x["profile_id"] == "reference_50_5x"]
    manifest = {
        "batch": "lote_empirico_23_confluencias_saidas",
        "git_commit_sha": resolve_git_commit_sha(),
        "generated_at_utc": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "bitget_api_calls": 0,
        "cache_source": cache_source_label,
        "holdout_unlocked": False,
        "timeframes": list(BATCH23_TIMEFRAMES),
        "candles": list(BATCH23_CANDLES),
        "confirmations": list(BATCH23_CONFIRMS),
        "champions": [c.champion_id for c in ACTIVE_CHAMPIONS],
        "variants_part_b": [v.variant_id for v in PART_B_VARIANTS],
        "caveats": list(BATCH23_CAVEATS),
        "counts": {
            "part_a_simulations": len(part_a_rows),
            "part_a_pairs_total": len(part_a_top),
            "part_a_both_pos_pairs": sum(1 for x in pa_ref50 if x["both_positive"]),
            "part_a_both_st03_suff": sum(
                1
                for x in pa_ref50
                if x["both_positive"] and x["both_st03_positive"] and not x["insufficient_evidence"]
            ),
            "part_b_simulations": len(part_b_rows) // 3,
            "part_a_liquidations": sum(int(r["liquidations"]) for r in part_a_rows),
            "part_b_liquidations": sum(
                int(r["liquidations"]) for r in part_b_rows if r["side_slice"] == "TOTAL"
            ),
        },
        "top_10_part_a_ref50": pa_ref50[:10],
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    _write_readme(output_dir, manifest, part_a_top, part_b_comp, baseline_rows)
    return manifest
