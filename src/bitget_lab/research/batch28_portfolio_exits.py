"""Lote Empírico 28 — Portfólio Multi-Estratégia (2 Slots) e Regras de Saída em HTF.

Estudo 100% offline (`_forbid_http`) sobre o cache local SHA-256 do Lote 13
(`W1_2025_2026_BEAR_MIX` e `W2_2024_BULL_MIX`, zero imputação).
Padrão: `taker_taker`, `5x` isolado, `2` slots globais, `CAP_MARGIN_50PCT`,
`tie_breaker="volume_24h"`, bancas `reference_50_5x` e `reference_20_5x`.

Bloco A — Carteiras Multi-Estratégia (máx. 2 slots globais e máx. 1 posição por símbolo):
- Individuais: `C43_LS_2R` (2H), `C05_LONG_HYBRID_SWING5` (4H), `S32_LS_HYBRID` (6H),
  `S14_LS_2R` (6H).
- Carteiras:
  * `PORT_HTF_CORE`: `C05_LONG_HYBRID_SWING5` + `S32_LS_HYBRID` + `S14_LS_2R`
  * `PORT_ALL_4`: `C43_LS_2R` + `C05_LONG_HYBRID_SWING5` + `S32_LS_HYBRID` + `S14_LS_2R`
  * `PORT_DUO_C05_S32`: `C05_LONG_HYBRID_SWING5` + `S32_LS_HYBRID`
  * `PORT_DUO_C05_S14`: `C05_LONG_HYBRID_SWING5` + `S14_LS_2R`

Bloco B — Gestão ativa de saída em HTF (`C05_LONG_HYBRID_SWING5` 4H, `S32_LS_HYBRID` 6H,
`S14_LS_2R` 6H) vs `NATIVE`:
- `NATIVE`: regra nativa de saída do campeão (`hybrid_p50_2_0r_be_trail` ou `fixed_2_0r`).
- `BE_AT_1R`: move stop para breakeven após atingir `+1R` favorável (causal, efeito na barra
  seguinte em diante).
- `TRAIL_ATR_2_0`: trailing stop `2.0 * ATR14` ativado a partir de `+1R` (causal, efeito na
  barra seguinte em diante; para os híbridos, atrasa o trailing até `+1R`).
- `PARTIAL_50_AT_1_5R`: realiza 50% em `+1.5R` e move stop do restante para breakeven
  (mantendo trailing 2.0x nos híbridos ou TP 2.0R em `S14_LS_2R`).

Trava rígida: `LIVE_TRADING_ENABLED = False`, zero API keys e zero alteração nos 17 scanners.
"""

from __future__ import annotations

import json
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
from bitget_lab.research.batch11_exits import (
    TAKER_FEE,
    TAKER_ONE_WAY_SLIP_RATE,
    ExitModeSpec,
    _funding_events_count,
    _taker_cost_model,
    write_csv,
)
from bitget_lab.research.batch13_bidirectional import BATCH13_WINDOWS, apply_causal_filter
from bitget_lab.research.batch23_confluences_exits import (
    _BARS_PER_24H,
    Batch23Tf,
    StopOverride,
    _calc_pf,
    _forbid_http,
    compute_swing5_structural_stop,
)
from bitget_lab.research.batch25_liquidation_shield import (
    BATCH25_CHAMPIONS,
    Batch25ChampionSpec,
    _load_window_tf_data_safe,
)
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

ExitRuleId28 = Literal["NATIVE", "BE_AT_1R", "TRAIL_ATR_2_0", "PARTIAL_50_AT_1_5R"]

BLOCK_B_EXIT_RULES: tuple[ExitRuleId28, ...] = (
    "NATIVE",
    "BE_AT_1R",
    "TRAIL_ATR_2_0",
    "PARTIAL_50_AT_1_5R",
)

BASELINE_MARGIN_FRACTION = 0.50

_CHAMPIONS_BY_ID: dict[str, Batch25ChampionSpec] = {c.champion_id: c for c in BATCH25_CHAMPIONS}

BLOCK_A_GROUPS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("IND_C43_LS_2R", "individual", ("C43_LS_2R",)),
    ("IND_C05_SWING5", "individual", ("C05_LONG_HYBRID_SWING5",)),
    ("IND_S32_LS_HYBRID", "individual", ("S32_LS_HYBRID",)),
    ("IND_S14_LS_2R", "individual", ("S14_LS_2R",)),
    (
        "PORT_HTF_CORE",
        "portfolio",
        ("C05_LONG_HYBRID_SWING5", "S32_LS_HYBRID", "S14_LS_2R"),
    ),
    (
        "PORT_ALL_4",
        "portfolio",
        ("C43_LS_2R", "C05_LONG_HYBRID_SWING5", "S32_LS_HYBRID", "S14_LS_2R"),
    ),
    ("PORT_DUO_C05_S32", "portfolio", ("C05_LONG_HYBRID_SWING5", "S32_LS_HYBRID")),
    ("PORT_DUO_C05_S14", "portfolio", ("C05_LONG_HYBRID_SWING5", "S14_LS_2R")),
)

BLOCK_B_CHAMPIONS: tuple[str, ...] = (
    "C05_LONG_HYBRID_SWING5",
    "S32_LS_HYBRID",
    "S14_LS_2R",
)

_TF_ORDER: dict[Batch23Tf, int] = {"2H": 0, "4H": 1, "6H": 2}

BATCH28_CAVEATS: tuple[str, ...] = (
    "offline_cache_only: zero chamadas HTTP (`_forbid_http`); cache SHA-256 do Lote 13 "
    "(batch13-shard-0..4, Run 52400568469).",
    "zero_imputation: INITUSDT, HOMEUSDT e SKYAIUSDT inexistem em W2_2024_BULL_MIX (17 moedas).",
    "shared_clock_portfolio: Bloco A usa relógio unificado de abertura/fechamento em UTC "
    "(múltiplos de 2H), avaliando saídas no fechamento de cada TF antes de novas entradas no "
    "mesmo timestamp, com máx. 2 slots globais, máx. 1 posição por símbolo, `CAP_MARGIN_50PCT` "
    "e desempate causal `tie_breaker=\"volume_24h\"`.",
    "block_b_be_at_1r: move stop para breakeven (arredondado conservadoramente ao tick) no "
    "fechamento da barra em que o extremo favorável atingir +1R; efeito somente a partir da "
    "barra seguinte (zero look-ahead).",
    "block_b_trail_atr_2_0: ativa trailing de 2.0*ATR14 no fechamento após atingir +1R; efeito "
    "somente a partir da barra seguinte (nos híbridos, adia o trailing até +1R).",
    "block_b_partial_50_1_5r: realiza 50% em +1.5R e move stop do restante para breakeven "
    "(mantém trailing 2.0*ATR14 nos híbridos ou TP 2.0R em S14_LS_2R).",
)


@dataclass(frozen=True)
class PortfolioMemberInput:
    champion_id: str
    timeframe: Batch23Tf
    exit_mode: ExitModeSpec
    stop_override: StopOverride
    assets_data: dict[str, tuple[ContractSpec, Sequence[OHLCVBar]]]
    signals_by_sym: dict[str, Sequence[EntrySignal]]
    atr_by_sym: dict[str, list[float]]
    qvol_by_sym: dict[str, list[float]]
    exit_rule: ExitRuleId28 = "NATIVE"


@dataclass(frozen=True)
class _PortArmedOrd:
    champion_id: str
    timeframe: Batch23Tf
    symbol: str
    sig: EntrySignal
    armed_close_ts: int
    expiry_idx: int
    atr_val: float
    score_vol24h: float
    swing_level: float | None
    exit_mode: ExitModeSpec
    stop_override: StopOverride
    exit_rule: ExitRuleId28


@dataclass
class _PortOpenPos:
    champion_id: str
    timeframe: Batch23Tf
    symbol: str
    side: TradeSide
    entry_bar_open_ts: int
    entry_ts: int
    entry_price: float
    initial_stop_price: float
    one_r_px: float
    initial_qty: float
    open_qty: float
    margin_usdt: float
    stop_price: float
    partial_px: float | None
    partial_fraction: float
    move_be_on_partial: bool
    target_px: float | None
    trailing_atr_mult: float | None
    exit_rule: ExitRuleId28
    liq_px: float
    entry_fee: float
    initial_risk_usdt: float
    risk_usdt: float
    intrabar_entry_ts: int
    partial_done: bool = False
    one_r_reached: bool = False
    realized_leg_net: float = 0.0
    exit_fees: float = 0.0
    legs_info: list[tuple[int, float, float]] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.legs_info is None:
            self.legs_info = []


def _resolve_exit_params(
    exit_mode: ExitModeSpec, timeframe: Batch23Tf, exit_rule: ExitRuleId28
) -> tuple[float | None, float | None, float, bool, float | None]:
    """Retorna `(target_r, partial_r, partial_frac, move_be, trailing_atr_mult)`."""
    cfg = exit_mode.to_exit_config(timeframe)
    if exit_rule == "PARTIAL_50_AT_1_5R":
        return (
            cfg.target_r_multiple,
            1.5,
            0.5,
            True,
            cfg.trailing_atr_multiplier,
        )
    if exit_rule == "TRAIL_ATR_2_0":
        return (
            cfg.target_r_multiple,
            cfg.partial_exit_r_multiple,
            cfg.partial_exit_fraction,
            cfg.move_stop_to_breakeven_on_partial,
            2.0,
        )
    return (
        cfg.target_r_multiple,
        cfg.partial_exit_r_multiple,
        cfg.partial_exit_fraction,
        cfg.move_stop_to_breakeven_on_partial,
        cfg.trailing_atr_multiplier,
    )


def simulate_batch28_portfolio(
    *,
    members: Sequence[PortfolioMemberInput],
    profile: AccountProfile,
    max_margin_fraction_of_cash: float = BASELINE_MARGIN_FRACTION,
) -> dict[str, Any]:
    """Simulador multi-estratégia / multi-TF causal em relógio UTC unificado."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    if not members:
        raise ValueError("members must not be empty.")

    costs = _taker_cost_model()
    slip_rate = TAKER_ONE_WAY_SLIP_RATE

    member_map: dict[str, PortfolioMemberInput] = {m.champion_id: m for m in members}
    bars_open_by_ts: dict[int, dict[tuple[str, str], tuple[int, OHLCVBar]]] = {}
    bars_close_by_ts: dict[int, dict[tuple[str, str], tuple[int, OHLCVBar]]] = {}
    arms_by_close_ts: dict[int, list[_PortArmedOrd]] = {}
    # Finest-TF mark price at open & close timestamps for accurate MTM marking.
    open_mark_by_ts_sym: dict[int, dict[str, tuple[int, float]]] = {}
    close_mark_by_ts_sym: dict[int, dict[str, tuple[int, float]]] = {}
    event_ts_set: set[int] = set()

    for m in members:
        lookback = _BARS_PER_24H[m.timeframe]
        tf_rank = _TF_ORDER[m.timeframe]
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
                    window_slice = bars[lo_i : si + 1]
                    swing_lvl = (
                        min(x.low for x in window_slice)
                        if sig.side == "LONG"
                        else max(x.high for x in window_slice)
                    )
                score_v = pq[si + 1] - pq[max(0, si - lookback + 1)]
                eb = 1 if sig.order_type == "MARKET_NEXT_OPEN" else sig.expiry_bars
                arms_by_close_ts.setdefault(sig_bar.close_timestamp_ms, []).append(
                    _PortArmedOrd(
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
                        exit_rule=m.exit_rule,
                    )
                )

    cash = profile.capital_usdt
    peak_eq = cash
    max_dd_pct = 0.0
    open_positions: list[_PortOpenPos] = []
    pos_entry_eq: dict[int, float] = {}
    armed_orders: list[_PortArmedOrd] = []
    closed_trades: list[ClosedTrade27] = []
    trades_by_member: Counter[str] = Counter()
    rej: Counter[str] = Counter()
    liqs = 0
    liqs_by_side: Counter[str] = Counter()
    cap_scaled_count = 0
    latest_mark_close: dict[str, float] = {}

    def _close_leg(
        p: _PortOpenPos, leg_qty: float, raw_px: float, exit_ts: int, *, is_liq: bool = False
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
        # ── Phase 1: avalia fechamento de barras em `ts` (exits + MTM + novos sinais) ──
        close_map = bars_close_by_ts.get(ts, {})
        if close_map:
            still: list[_PortOpenPos] = []
            for pos in open_positions:
                key = (pos.champion_id, pos.symbol)
                entry_pair = close_map.get(key)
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
                    reached_1r = bar.high >= pos.one_r_px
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
                    reached_1r = bar.low <= pos.one_r_px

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

                if reached_1r:
                    pos.one_r_reached = True

                # Atualizações causais de stop (efeito SOMENTE na barra seguinte).
                if pos.exit_rule == "BE_AT_1R":
                    if pos.one_r_reached:
                        mode_r = "up" if pos.side == "LONG" else "down"
                        be = round_price_to_tick(pos.entry_price, ct.tick_size, mode=mode_r)
                        new_stop = (
                            max(pos.stop_price, be)
                            if pos.side == "LONG"
                            else min(pos.stop_price, be)
                        )
                        if new_stop != pos.stop_price:
                            pos.stop_price = new_stop
                            pos.risk_usdt = abs(pos.entry_price - pos.stop_price) * pos.open_qty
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
                elif pos.exit_rule == "TRAIL_ATR_2_0":
                    if pos.one_r_reached and pos.trailing_atr_mult is not None:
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
                elif pos.trailing_atr_mult is not None and pos.open_qty > 0.0:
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

            new_arms = arms_by_close_ts.get(ts)
            if new_arms:
                armed_orders.extend(new_arms)

        # ── Phase 2: avalia aberturas de barras em `ts` (preenchimento de ordens armadas) ──
        open_map = bars_open_by_ts.get(ts, {})
        if armed_orders and open_map:
            ordered = sorted(
                armed_orders,
                key=lambda o: (o.armed_close_ts, -o.score_vol24h, o.symbol, o.champion_id),
            )
            next_armed: list[_PortArmedOrd] = []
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
                target_r, partial_r, partial_frac, move_be, trail_mult = _resolve_exit_params(
                    ord_req.exit_mode, ord_req.timeframe, ord_req.exit_rule
                )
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
                            r_multiple=target_r,
                            tick_size=ct.tick_size,
                        )
                        if target_r is not None
                        else None
                    )
                    part_px = (
                        compute_r_target_price(
                            side=sig.side,
                            entry_price=entry_px,
                            initial_stop_price=stop_px,
                            r_multiple=partial_r,
                            tick_size=ct.tick_size,
                        )
                        if partial_r is not None
                        else None
                    )
                    one_r_px = compute_r_target_price(
                        side=sig.side,
                        entry_price=entry_px,
                        initial_stop_price=stop_px,
                        r_multiple=1.0,
                        tick_size=ct.tick_size,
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
                pos = _PortOpenPos(
                    champion_id=ord_req.champion_id,
                    timeframe=ord_req.timeframe,
                    symbol=ord_req.symbol,
                    side=sig.side,
                    entry_bar_open_ts=bar.timestamp_ms,
                    entry_ts=bar.timestamp_ms if vg else (bar.timestamp_ms + 1),
                    entry_price=entry_px,
                    initial_stop_price=stop_px,
                    one_r_px=one_r_px,
                    initial_qty=sizing.qty,
                    open_qty=sizing.qty,
                    margin_usdt=sizing.required_margin_usdt,
                    stop_price=stop_px,
                    partial_px=part_px,
                    partial_fraction=partial_frac,
                    move_be_on_partial=move_be,
                    target_px=tp_px,
                    trailing_atr_mult=trail_mult,
                    exit_rule=ord_req.exit_rule,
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


def _fmt_pf(val: Any) -> str:
    return "n/a" if val is None else f"{float(val):.2f}"


def _write_readme(
    output_dir: Path,
    manifest: dict[str, Any],
    block_a_rows: list[dict[str, Any]],
    block_b_rows: list[dict[str, Any]],
    block_b_deltas: list[dict[str, Any]],
) -> None:
    lines = [
        "# Lote Empírico 28 — Portfólio Multi-Estratégia (2 Slots) e Regras de Saída em HTF",
        "",
        f"- **Gerado em (UTC):** `{manifest['generated_at_utc']}`",
        f"- **Commit SHA:** `{manifest['git_commit_sha']}`",
        f"- **Fonte de cache:** `{manifest['cache_source']}` (`_forbid_http`, 0 chamadas API)",
        "- **Configuração:** `CAP_MARGIN_50PCT`, `5x` isolado, `taker_taker`, `2` slots globais, "
        "máx. `1` posição por símbolo, `tie_breaker=\"volume_24h\"`",
        "- **Trava:** `LIVE_TRADING_ENABLED = False`",
        "",
    ]

    for pid in ("reference_50_5x", "reference_20_5x"):
        lines.extend(
            [
                f"## Bloco A — Carteiras Multi-Estratégia vs Individuais (`{pid}`)",
                "",
                (
                    "| Grupo | Tipo | Janela | Trades | WR% | Ret% | PF | E[R] | DD% | Liq | "
                    "St01% | St03% | Top-3 % | Sem T3 Ret% (PF) | L / S Ret% | Membros |"
                ),
                "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
            ]
        )
        tots = [r for r in block_a_rows if r["profile_id"] == pid and r["side_slice"] == "TOTAL"]
        for r in tots:
            lrow = next(
                x
                for x in block_a_rows
                if x["profile_id"] == pid
                and x["group_id"] == r["group_id"]
                and x["window_id"] == r["window_id"]
                and x["side_slice"] == "LONG"
            )
            srow = next(
                x
                for x in block_a_rows
                if x["profile_id"] == pid
                and x["group_id"] == r["group_id"]
                and x["window_id"] == r["window_id"]
                and x["side_slice"] == "SHORT"
            )
            fl = "*" if r["insufficient_evidence"] else ""
            sh = (
                "n/a"
                if r["top3_share_of_net_pct"] is None
                else f"{r['top3_share_of_net_pct']:.1f}%"
            )
            lines.append(
                f"| `{r['group_id']}` | `{r['group_type']}` | `{r['window_id']}` | "
                f"{r['trades_closed']}{fl} | {r['win_rate_pct']:.1f}% | "
                f"{r['net_return_pct']:+.2f}% | {_fmt_pf(r['profit_factor'])} | "
                f"{r['expectancy_r']:+.3f} | {r['max_drawdown_pct']:.2f}% | {r['liquidations']} | "
                f"{r['stress_001_net_pct']:+.2f}% | {r['stress_003_net_pct']:+.2f}% | {sh} | "
                f"{r['no_top3_net_pct']:+.2f}% ({_fmt_pf(r['no_top3_profit_factor'])}) | "
                f"{lrow['net_return_pct']:+.1f}% / {srow['net_return_pct']:+.1f}% | "
                f"`{r['trades_by_member']}` |"
            )
        lines.append("")

        lines.extend(
            [
                f"## Bloco B — Gestão Ativa de Saída em HTF vs `NATIVE` (`{pid}`)",
                "",
                (
                    "| Campeão | TF | Regra | W1 Ret% (tr/WR/PF/E[R]/DD) | "
                    "W2 Ret% (tr/WR/PF/E[R]/DD) | ΔMinRet | ΔMaxDD | "
                    "W1 St03 | W2 St03 | Top-3 W1/W2 |"
                ),
                "|---|---|---|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for d in block_b_deltas:
            if d["profile_id"] != pid:
                continue
            r1 = next(
                x
                for x in block_b_rows
                if x["profile_id"] == pid
                and x["champion_id"] == d["champion_id"]
                and x["exit_rule"] == d["exit_rule"]
                and x["window_id"] == "W1_2025_2026_BEAR_MIX"
                and x["side_slice"] == "TOTAL"
            )
            r2 = next(
                x
                for x in block_b_rows
                if x["profile_id"] == pid
                and x["champion_id"] == d["champion_id"]
                and x["exit_rule"] == d["exit_rule"]
                and x["window_id"] == "W2_2024_BULL_MIX"
                and x["side_slice"] == "TOTAL"
            )
            f1 = "*" if r1["insufficient_evidence"] else ""
            f2 = "*" if r2["insufficient_evidence"] else ""
            s1 = (
                "n/a"
                if r1["top3_share_of_net_pct"] is None
                else f"{r1['top3_share_of_net_pct']:.1f}%"
            )
            s2 = (
                "n/a"
                if r2["top3_share_of_net_pct"] is None
                else f"{r2['top3_share_of_net_pct']:.1f}%"
            )
            lines.append(
                f"| `{d['champion_id']}` | `{d['timeframe']}` | `{d['exit_rule']}` | "
                f"{r1['net_return_pct']:+.2f}% ({r1['trades_closed']}{f1}/"
                f"{r1['win_rate_pct']:.1f}%/{_fmt_pf(r1['profit_factor'])}/"
                f"{r1['expectancy_r']:+.3f}/{r1['max_drawdown_pct']:.2f}%) | "
                f"{r2['net_return_pct']:+.2f}% ({r2['trades_closed']}{f2}/"
                f"{r2['win_rate_pct']:.1f}%/{_fmt_pf(r2['profit_factor'])}/"
                f"{r2['expectancy_r']:+.3f}/{r2['max_drawdown_pct']:.2f}%) | "
                f"{d['delta_min_ret_pct']:+.2f}% | {d['delta_max_dd_pct']:+.2f}% | "
                f"{r1['stress_003_net_pct']:+.2f}% | {r2['stress_003_net_pct']:+.2f}% | "
                f"{s1} / {s2} |"
            )
        lines.append("")

    lines.append("_`*` indica `insufficient_evidence` (`< 30` trades fechados)._")
    (output_dir / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_batch28_portfolio_exits_study(
    *,
    cache_dir: Path,
    output_dir: Path,
    cache_source_label: str = "batch13-shard-0..4 (Run 52400568469)",
) -> dict[str, Any]:
    """Executa o Lote Empírico 28 (Bloco A + Bloco B) 100% offline (`_forbid_http`)."""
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

    block_a_rows: list[dict[str, Any]] = []
    block_b_rows: list[dict[str, Any]] = []

    needed_champ_ids = tuple(
        dict.fromkeys([*(cid for _, _, cids in BLOCK_A_GROUPS for cid in cids), *BLOCK_B_CHAMPIONS])
    )

    for win in BATCH13_WINDOWS:
        print(f"[Lote 28] Carregando cache {win.window_id}...", flush=True)
        assets_tf, macro_map, atr_tf, qvol_tf = _load_window_tf_data_safe(
            api, contracts, win.start_ms, win.end_ms
        )
        sig_cache: dict[tuple[str, Batch23Tf, SideMode], dict[str, list[EntrySignal]]] = {}
        members_base: dict[str, PortfolioMemberInput] = {}

        for cid in needed_champ_ids:
            ch = _CHAMPIONS_BY_ID[cid]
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
            members_base[cid] = PortfolioMemberInput(
                champion_id=ch.champion_id,
                timeframe=ch.timeframe,
                exit_mode=ch.exit_mode,
                stop_override=ch.stop_override,
                assets_data=assets_tf[ch.timeframe],
                signals_by_sym=sig_cache[sk],
                atr_by_sym=atr_tf[ch.timeframe],
                qvol_by_sym=qvol_tf[ch.timeframe],
                exit_rule="NATIVE",
            )

        # Bloco A: carteiras multi-estratégia vs individuais
        for group_id, group_type, member_ids in BLOCK_A_GROUPS:
            group_members = [members_base[mid] for mid in member_ids]
            for prof in profiles:
                sim = simulate_batch28_portfolio(
                    members=group_members,
                    profile=prof,
                    max_margin_fraction_of_cash=BASELINE_MARGIN_FRACTION,
                )
                for srow in sim["rows"]:
                    block_a_rows.append(
                        {
                            "window_id": win.window_id,
                            "group_id": group_id,
                            "group_type": group_type,
                            "members": "+".join(member_ids),
                            "profile_id": prof.id,
                            **srow,
                        }
                    )
            print(f"[Lote 28] {win.window_id} | Bloco A | {group_id} concluído.", flush=True)

        # Bloco B: regras de saída ativa em HTF vs NATIVE
        for cid in BLOCK_B_CHAMPIONS:
            base_m = members_base[cid]
            for rule_id in BLOCK_B_EXIT_RULES:
                m_rule = PortfolioMemberInput(
                    champion_id=base_m.champion_id,
                    timeframe=base_m.timeframe,
                    exit_mode=base_m.exit_mode,
                    stop_override=base_m.stop_override,
                    assets_data=base_m.assets_data,
                    signals_by_sym=base_m.signals_by_sym,
                    atr_by_sym=base_m.atr_by_sym,
                    qvol_by_sym=base_m.qvol_by_sym,
                    exit_rule=rule_id,
                )
                for prof in profiles:
                    sim = simulate_batch28_portfolio(
                        members=[m_rule],
                        profile=prof,
                        max_margin_fraction_of_cash=BASELINE_MARGIN_FRACTION,
                    )
                    for srow in sim["rows"]:
                        block_b_rows.append(
                            {
                                "window_id": win.window_id,
                                "champion_id": cid,
                                "timeframe": base_m.timeframe,
                                "stop_override": base_m.stop_override,
                                "native_exit_mode": base_m.exit_mode.mode_id,
                                "exit_rule": rule_id,
                                "profile_id": prof.id,
                                **srow,
                            }
                        )
            print(f"[Lote 28] {win.window_id} | Bloco B | {cid} concluído.", flush=True)

    # Deltas do Bloco B vs NATIVE
    b_idx: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for r in block_b_rows:
        if r["side_slice"] == "TOTAL":
            b_idx[(r["champion_id"], r["exit_rule"], r["profile_id"], r["window_id"])] = r

    w1_id, w2_id = BATCH13_WINDOWS[0].window_id, BATCH13_WINDOWS[1].window_id
    block_b_deltas: list[dict[str, Any]] = []
    for cid in BLOCK_B_CHAMPIONS:
        tf = _CHAMPIONS_BY_ID[cid].timeframe
        for prof in profiles:
            n1 = b_idx[(cid, "NATIVE", prof.id, w1_id)]
            n2 = b_idx[(cid, "NATIVE", prof.id, w2_id)]
            b_min_ret = min(float(n1["net_return_pct"]), float(n2["net_return_pct"]))
            b_max_dd = max(float(n1["max_drawdown_pct"]), float(n2["max_drawdown_pct"]))
            b_liqs = int(n1["liquidations"]) + int(n2["liquidations"])
            for rule_id in BLOCK_B_EXIT_RULES:
                r1 = b_idx[(cid, rule_id, prof.id, w1_id)]
                r2 = b_idx[(cid, rule_id, prof.id, w2_id)]
                cur_min_ret = min(float(r1["net_return_pct"]), float(r2["net_return_pct"]))
                cur_max_dd = max(float(r1["max_drawdown_pct"]), float(r2["max_drawdown_pct"]))
                cur_liqs = int(r1["liquidations"]) + int(r2["liquidations"])
                block_b_deltas.append(
                    {
                        "champion_id": cid,
                        "timeframe": tf,
                        "exit_rule": rule_id,
                        "profile_id": prof.id,
                        "base_min_ret_pct": round(b_min_ret, 2),
                        "min_ret_pct": round(cur_min_ret, 2),
                        "delta_min_ret_pct": round(cur_min_ret - b_min_ret, 2),
                        "base_max_dd_pct": round(b_max_dd, 2),
                        "max_dd_pct": round(cur_max_dd, 2),
                        "delta_max_dd_pct": round(cur_max_dd - b_max_dd, 2),
                        "delta_total_liqs": cur_liqs - b_liqs,
                        "w1_trades": int(r1["trades_closed"]),
                        "w1_ret_pct": r1["net_return_pct"],
                        "w1_pf": r1["profit_factor"],
                        "w1_dd_pct": r1["max_drawdown_pct"],
                        "w1_st03_pct": r1["stress_003_net_pct"],
                        "w2_trades": int(r2["trades_closed"]),
                        "w2_ret_pct": r2["net_return_pct"],
                        "w2_pf": r2["profit_factor"],
                        "w2_dd_pct": r2["max_drawdown_pct"],
                        "w2_st03_pct": r2["stress_003_net_pct"],
                    }
                )

    write_csv(output_dir / "block_a_portfolios.csv", block_a_rows)
    write_csv(output_dir / "block_b_htf_exits.csv", block_b_rows)
    write_csv(output_dir / "block_b_deltas_vs_native.csv", block_b_deltas)
    (output_dir / "results.json").write_text(
        json.dumps(
            {
                "block_a_portfolios": block_a_rows,
                "block_b_htf_exits": block_b_rows,
                "block_b_deltas_vs_native": block_b_deltas,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    manifest = {
        "batch": "lote_empirico_28_portfolio_e_saidas_htf",
        "git_commit_sha": resolve_git_commit_sha(),
        "generated_at_utc": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "bitget_api_calls": 0,
        "cache_source": cache_source_label,
        "holdout_unlocked": False,
        "baseline_rule": "CAP_MARGIN_50PCT",
        "block_a_groups": [g[0] for g in BLOCK_A_GROUPS],
        "block_b_champions": list(BLOCK_B_CHAMPIONS),
        "block_b_exit_rules": list(BLOCK_B_EXIT_RULES),
        "windows": [w.window_id for w in BATCH13_WINDOWS],
        "profiles": [p.id for p in profiles],
        "caveats": list(BATCH28_CAVEATS),
        "counts": {
            "block_a_simulations": len(block_a_rows) // 3,
            "block_a_rows": len(block_a_rows),
            "block_b_simulations": len(block_b_rows) // 3,
            "block_b_rows": len(block_b_rows),
            "block_b_delta_rows": len(block_b_deltas),
            "total_liquidations": sum(
                int(r["liquidations"])
                for r in (*block_a_rows, *block_b_rows)
                if r["side_slice"] == "TOTAL"
            ),
        },
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    _write_readme(output_dir, manifest, block_a_rows, block_b_rows, block_b_deltas)
    return manifest
