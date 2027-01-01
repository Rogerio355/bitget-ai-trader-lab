"""Lote Empírico 27 — Walk-Forward em Sub-janelas, Monte Carlo e Dependência de Outliers.

Estudo 100% offline (`_forbid_http`) sobre o cache local SHA-256 do Lote 13
(`W1_2025_2026_BEAR_MIX` e `W2_2024_BULL_MIX`, zero imputação).
Avalia os 5 campeões sob o baseline `CAP_MARGIN_50PCT` (`5x` isolado, `taker_taker`,
2 slots globais, `tie_breaker="volume_24h"`) nas bancas `reference_50_5x` e `reference_20_5x`:
- `C43_LS_2R` (`2H`, `LONG_AND_SHORT`, `fixed_2_0r`, stop nativo)
- `C05_LONG_HYBRID` (`4H`, `LONG`, `hybrid_p50_2_0r_be_trail`, stop nativo)
- `C05_LONG_HYBRID_SWING5` (`4H`, `LONG`, `hybrid_p50_2_0r_be_trail`, stop `swing5_cap_3atr`)
- `S32_LS_HYBRID` (`6H`, `LONG_AND_SHORT`, `hybrid_p50_2_0r_be_trail`, stop nativo)
- `S14_LS_2R` (`6H`, `LONG_AND_SHORT`, `fixed_2_0r`, stop nativo)

Análises executadas:
1. Walk-forward temporal em 3 sub-períodos cronológicos iguais (`P1`, `P2`, `P3`) sem look-ahead
   (estado e equity reiniciados por sub-período, corte estrito `ts < sub_end_ms`).
2. Monte Carlo (`10.000` iterações, seed fixa `270001`): bootstrap com reposição dos pares
   `(r_multiple, risk_fraction)` realizados de cada trade fechado, reportando Retorno
   `p5`/`p50`/`p95`, Max DD `p50`/`p95`/`p99` e probabilidade empírica de `DD >= 30%` e `DD >= 50%`.
3. Dependência de outliers: retorno líquido e Profit Factor removendo os top-3 melhores trades
   de cada janela (`net_pnl_usdt` decrescente).
4. Sinalização `insufficient_evidence` quando `< 30` trades fechados.

Trava rígida: `LIVE_TRADING_ENABLED = False`, zero API keys e zero alteração nos 17 scanners.
"""

from __future__ import annotations

import json
import random
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import AccountProfile, load_lab_config
from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.engine.types import TradeSide
from bitget_lab.metrics import resolve_git_commit_sha
from bitget_lab.metrics.validation import _percentile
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
    _OpenPos,
    compute_swing5_structural_stop,
)
from bitget_lab.research.batch25_liquidation_shield import (
    BATCH25_CHAMPIONS,
    _ArmedOrd25,
    _load_window_tf_data_safe,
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

DEFAULT_MC_ITERATIONS = 10_000
DEFAULT_MC_SEED = 270001
DEFAULT_SUBPERIODS = 3
BASELINE_MARGIN_FRACTION = 0.50

BATCH27_CAVEATS: tuple[str, ...] = (
    "offline_cache_only: zero chamadas HTTP (`_forbid_http`); cache SHA-256 do Lote 13 "
    "(batch13-shard-0..4, Run 52400568469).",
    "zero_imputation: INITUSDT, HOMEUSDT e SKYAIUSDT inexistem em W2_2024_BULL_MIX (17 moedas).",
    "baseline_config: `CAP_MARGIN_50PCT`, 5x isolado, `taker_taker`, 2 slots globais, "
    "`tie_breaker=\"volume_24h\"`, slippage padrão.",
    "walk_forward_subperiods: cada janela (W1 e W2) é dividida em 3 sub-períodos cronológicos "
    "iguais (`P1`, `P2`, `P3`) com equity reiniciado e corte estrito `ts < sub_end_ms` "
    "(zero look-ahead; sinais/ATR/volume 24h usam apenas histórico <= barra).",
    "monte_carlo_bootstrap: 10.000 iterações com seed fixa `270001`, bootstrap com reposição "
    "dos pares `(r_multiple, realized_risk_fraction)` de cada trade fechado, com atualização "
    "`eq *= max(0.0, 1.0 + r * f)` (preserva o efeito do teto `CAP_MARGIN_50PCT` no risco real).",
    "outlier_top3: remove os 3 trades de maior `net_pnl_usdt` em cada janela e recalcula retorno "
    "líquido linear (`sum(pnl) / capital`) e Profit Factor.",
)


@dataclass(frozen=True)
class ClosedTrade27:
    symbol: str
    side: TradeSide
    entry_ts: int
    exit_ts: int
    net_pnl_usdt: float
    r_multiple: float
    initial_risk_usdt: float
    equity_at_entry: float
    risk_fraction: float
    stress_001_net_usdt: float
    stress_003_net_usdt: float
    is_liquidation: bool


def _ms_to_iso_utc(ts_ms: int) -> str:
    return datetime.fromtimestamp(ts_ms / 1000.0, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def split_window_subperiods(
    start_ms: int, end_ms: int, n_subperiods: int = DEFAULT_SUBPERIODS
) -> list[tuple[int, int, str]]:
    """Divide `[start_ms, end_ms]` em `n_subperiods` sub-períodos cronológicos iguais."""
    if n_subperiods < 1:
        raise ValueError("n_subperiods must be >= 1.")
    if end_ms <= start_ms:
        raise ValueError("end_ms must be > start_ms.")
    span = end_ms - start_ms
    bounds: list[tuple[int, int, str]] = []
    for k in range(n_subperiods):
        s_ms = start_ms + (span * k) // n_subperiods
        e_ms = end_ms if k == n_subperiods - 1 else start_ms + (span * (k + 1)) // n_subperiods
        bounds.append((s_ms, e_ms, f"P{k + 1}"))
    return bounds


def simulate_batch27_portfolio(
    *,
    assets_data: dict[str, tuple[ContractSpec, Sequence[OHLCVBar]]],
    signals_by_sym: dict[str, Sequence[EntrySignal]],
    atr_by_sym: dict[str, list[float]],
    qvol_by_sym: dict[str, list[float]],
    exit_mode: ExitModeSpec,
    timeframe: Batch23Tf,
    profile: AccountProfile,
    stop_override: StopOverride = "native",
    max_margin_fraction_of_cash: float = BASELINE_MARGIN_FRACTION,
    bar_start_ms: int | None = None,
    bar_end_ms_exclusive: int | None = None,
) -> dict[str, Any]:
    """Simulador causal (`CAP_MARGIN_50PCT`, 5x, `taker_taker`, 2 slots, `volume_24h`).

    Quando `bar_start_ms` / `bar_end_ms_exclusive` são fornecidos, restringe estritamente
    a simulação a barras `[bar_start_ms, bar_end_ms_exclusive)` sem olhar o futuro.
    """
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")

    exit_cfg = exit_mode.to_exit_config(timeframe)
    costs = _taker_cost_model()
    slip_rate = TAKER_ONE_WAY_SLIP_RATE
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
            ts = b.timestamp_ms
            if bar_start_ms is not None and ts < bar_start_ms:
                continue
            if bar_end_ms_exclusive is not None and ts >= bar_end_ms_exclusive:
                continue
            all_ts.add(ts)
            bars_by_ts_sym.setdefault(ts, {})[sym] = b
            idx_by_ts_sym.setdefault(ts, {})[sym] = bi
        for sig in signals_by_sym.get(sym, ()):
            si = sig.signal_bar_index
            if not (0 <= si < len(bars) - 1):
                continue
            ts_sig = bars[si].timestamp_ms
            if bar_start_ms is not None and ts_sig < bar_start_ms:
                continue
            if bar_end_ms_exclusive is not None and ts_sig >= bar_end_ms_exclusive:
                continue
            swing_lvl: float | None = None
            if stop_override == "swing5_cap_3atr":
                lo_i = max(0, si - 4)
                window_slice = bars[lo_i : si + 1]
                swing_lvl = (
                    min(b.low for b in window_slice)
                    if sig.side == "LONG"
                    else max(b.high for b in window_slice)
                )
            entries_by_arm_ts.setdefault(ts_sig, []).append((sym, sig, si, swing_lvl))

    cash = profile.capital_usdt
    peak_eq = cash
    max_dd_pct = 0.0
    open_positions: list[_OpenPos] = []
    pos_entry_eq: dict[int, float] = {}
    armed_orders: list[_ArmedOrd25] = []
    closed_trades: list[ClosedTrade27] = []
    rej: Counter[str] = Counter()
    liqs = 0
    liqs_by_side: Counter[str] = Counter()
    cap_scaled_count = 0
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

    for ts in sorted(all_ts):
        bar_map = bars_by_ts_sym.get(ts, {})
        idx_map = idx_by_ts_sym.get(ts, {})
        bar_counter += 1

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
                raw_fill * (1.0 + slip_rate)
                if sig.side == "LONG"
                else raw_fill * (1.0 - slip_rate)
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
            pos_entry_eq[id(pos)] = eff_eq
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
            a_val = atr_by_sym[sym][si]
            eb = 1 if sig.order_type == "MARKET_NEXT_OPEN" else sig.expiry_bars
            armed_orders.append(
                _ArmedOrd25(sym, sig, si, si + eb, a_val, score_v, 0.0, swing_lvl)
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
    tot_abs_pnl = sum(abs(t.net_pnl_usdt) for t in closed_trades)

    def _side_stats(label: str, recs: list[ClosedTrade27]) -> dict[str, Any]:
        nt = len(recs)
        pnls = [t.net_pnl_usdt for t in recs]
        rs = [t.r_multiple for t in recs]
        st01 = sum(t.stress_001_net_usdt for t in recs)
        st03 = sum(t.stress_003_net_usdt for t in recs)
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
            "cap_scaled_count": cap_scaled_count if label == "TOTAL" else None,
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
            _side_stats("TOTAL", closed_trades),
            _side_stats("LONG", [t for t in closed_trades if t.side == "LONG"]),
            _side_stats("SHORT", [t for t in closed_trades if t.side == "SHORT"]),
        ],
        "trades": closed_trades,
        "max_dd_pct": max_dd_pct,
        "liquidations": liqs,
    }


def run_monte_carlo_r_bootstrap(
    trades: Sequence[ClosedTrade27],
    *,
    nominal_risk_pct: float,
    iterations: int = DEFAULT_MC_ITERATIONS,
    seed: int = DEFAULT_MC_SEED,
) -> dict[str, Any]:
    """Bootstrap dos pares `(r_multiple, risk_fraction)` realizados (equity composto)."""
    if iterations < 1:
        raise ValueError("iterations must be >= 1.")
    n = len(trades)
    if n == 0:
        return {
            "trades_closed": 0,
            "insufficient_evidence": True,
            "iterations": iterations,
            "seed": seed,
            "nominal_risk_pct": round(nominal_risk_pct, 4),
            "mean_realized_risk_pct": 0.0,
            "ret_p5_pct": 0.0,
            "ret_p50_pct": 0.0,
            "ret_p95_pct": 0.0,
            "dd_p50_pct": 0.0,
            "dd_p95_pct": 0.0,
            "dd_p99_pct": 0.0,
            "prob_dd_ge_30_pct": 0.0,
            "prob_dd_ge_50_pct": 0.0,
        }

    mults = [max(0.0, 1.0 + t.r_multiple * t.risk_fraction) for t in trades]
    mean_risk_pct = 100.0 * sum(t.risk_fraction for t in trades) / n
    rng = random.Random(seed)
    choices = rng.choices

    rets: list[float] = []
    dds: list[float] = []
    dd_ge_30 = 0
    dd_ge_50 = 0

    for _ in range(iterations):
        eq = 1.0
        peak = 1.0
        max_dd = 0.0
        for m in choices(mults, k=n):
            eq *= m
            if eq > peak:
                peak = eq
            elif peak > 0.0:
                dd = (peak - eq) / peak
                if dd > max_dd:
                    max_dd = dd
            if eq <= 0.0:
                max_dd = 1.0
                break
        rets.append((eq - 1.0) * 100.0)
        dd_pct = max_dd * 100.0
        dds.append(dd_pct)
        if dd_pct >= 30.0:
            dd_ge_30 += 1
        if dd_pct >= 50.0:
            dd_ge_50 += 1

    rets.sort()
    dds.sort()

    return {
        "trades_closed": n,
        "insufficient_evidence": n < 30,
        "iterations": iterations,
        "seed": seed,
        "nominal_risk_pct": round(nominal_risk_pct, 4),
        "mean_realized_risk_pct": round(mean_risk_pct, 4),
        "ret_p5_pct": round(_percentile(rets, 0.05), 2),
        "ret_p50_pct": round(_percentile(rets, 0.50), 2),
        "ret_p95_pct": round(_percentile(rets, 0.95), 2),
        "dd_p50_pct": round(_percentile(dds, 0.50), 2),
        "dd_p95_pct": round(_percentile(dds, 0.95), 2),
        "dd_p99_pct": round(_percentile(dds, 0.99), 2),
        "prob_dd_ge_30_pct": round(100.0 * dd_ge_30 / iterations, 2),
        "prob_dd_ge_50_pct": round(100.0 * dd_ge_50 / iterations, 2),
    }


def analyze_top3_outliers(
    trades: Sequence[ClosedTrade27],
    *,
    capital_usdt: float,
    remove_k: int = 3,
) -> dict[str, Any]:
    """Recalcula retorno líquido linear e PF removendo os top-`remove_k` melhores trades."""
    n = len(trades)
    base_pnls = [t.net_pnl_usdt for t in trades]
    base_net = sum(base_pnls)
    base_ret_pct = (100.0 * base_net / capital_usdt) if capital_usdt > 0 else 0.0
    base_pf = _calc_pf(base_pnls)
    base_er = (sum(t.r_multiple for t in trades) / n) if n else 0.0

    ranked = sorted(
        enumerate(trades),
        key=lambda pair: (-pair[1].net_pnl_usdt, pair[1].exit_ts, pair[1].symbol),
    )
    removed_idxs = {idx for idx, _ in ranked[:remove_k]}
    top_trades = [t for _, t in ranked[:remove_k]]
    remaining = [t for idx, t in enumerate(trades) if idx not in removed_idxs]

    rem_pnls = [t.net_pnl_usdt for t in remaining]
    rem_net = sum(rem_pnls)
    rem_ret_pct = (100.0 * rem_net / capital_usdt) if capital_usdt > 0 else 0.0
    rem_pf = _calc_pf(rem_pnls)
    rem_er = (sum(t.r_multiple for t in remaining) / len(remaining)) if remaining else 0.0
    top_sum = sum(t.net_pnl_usdt for t in top_trades)
    top_share = (100.0 * top_sum / base_net) if base_net > 0.0 else None
    delta_pf = (
        round(rem_pf - base_pf, 4) if (rem_pf is not None and base_pf is not None) else None
    )

    top_summary = "; ".join(
        f"{t.symbol} {t.side} {t.net_pnl_usdt:+.4f} USDT ({t.r_multiple:+.2f}R)"
        for t in top_trades
    )

    return {
        "trades_closed": n,
        "insufficient_evidence": n < 30,
        "base_net_return_usdt": round(base_net, 4),
        "base_net_return_pct": round(base_ret_pct, 2),
        "base_profit_factor": base_pf,
        "base_expectancy_r": round(base_er, 4),
        "top3_removed_count": len(top_trades),
        "top3_sum_usdt": round(top_sum, 4),
        "top3_share_of_net_pct": round(top_share, 2) if top_share is not None else None,
        "top3_trades_summary": top_summary,
        "no_top3_trades_closed": len(remaining),
        "no_top3_net_usdt": round(rem_net, 4),
        "no_top3_net_pct": round(rem_ret_pct, 2),
        "no_top3_profit_factor": rem_pf,
        "no_top3_expectancy_r": round(rem_er, 4),
        "delta_ret_pct": round(rem_ret_pct - base_ret_pct, 2),
        "delta_pf": delta_pf,
    }


def _fmt_pf(val: Any) -> str:
    return "n/a" if val is None else f"{float(val):.2f}"


def _write_readme(
    output_dir: Path,
    manifest: dict[str, Any],
    wf_sub_rows: list[dict[str, Any]],
    wf_sum_rows: list[dict[str, Any]],
    mc_rows: list[dict[str, Any]],
    out_rows: list[dict[str, Any]],
) -> None:
    lines = [
        "# Lote Empírico 27 — Walk-Forward (3 Sub-janelas), Monte Carlo e Outliers Top-3",
        "",
        f"- **Gerado em (UTC):** `{manifest['generated_at_utc']}`",
        f"- **Commit SHA:** `{manifest['git_commit_sha']}`",
        f"- **Fonte de cache:** `{manifest['cache_source']}` (`_forbid_http`, 0 chamadas API)",
        "- **Configuração:** `CAP_MARGIN_50PCT`, `5x` isolado, `taker_taker`, `2` slots, "
        "`tie_breaker=\"volume_24h\"`",
        f"- **Monte Carlo:** `{manifest['mc_iterations']}` iterações, "
        f"seed `{manifest['mc_seed']}` (bootstrap de pares `(r_multiple, risk_fraction)`)",
        "- **Trava:** `LIVE_TRADING_ENABLED = False`",
        "",
    ]

    for pid in ("reference_50_5x", "reference_20_5x"):
        lines.extend(
            [
                f"## Walk-Forward em 3 Sub-janelas (`{pid}`)",
                "",
                (
                    "| Campeão | TF | Janela | P1 Ret% (tr/WR/PF/E[R]/DD) | "
                    "P2 Ret% (tr/WR/PF/E[R]/DD) | P3 Ret% (tr/WR/PF/E[R]/DD) | +Sub (%) |"
                ),
                "|---|---|---|---:|---:|---:|---:|",
            ]
        )
        for s in wf_sum_rows:
            if s["profile_id"] != pid:
                continue
            subs = [
                r
                for r in wf_sub_rows
                if r["profile_id"] == pid
                and r["champion_id"] == s["champion_id"]
                and r["window_id"] == s["window_id"]
            ]
            subs.sort(key=lambda r: int(r["sub_index"]))
            cells = []
            for r in subs:
                fl = "*" if r["insufficient_evidence"] else ""
                cells.append(
                    f"{r['net_return_pct']:+.2f}% ({r['trades_closed']}{fl}/"
                    f"{r['win_rate_pct']:.1f}%/{_fmt_pf(r['profit_factor'])}/"
                    f"{r['expectancy_r']:+.2f}/{r['max_drawdown_pct']:.2f}%)"
                )
            lines.append(
                f"| `{s['champion_id']}` | `{s['timeframe']}` | `{s['window_id']}` | "
                f"{cells[0]} | {cells[1]} | {cells[2]} | "
                f"{s['positive_subperiods_count']}/3 ({s['positive_subperiods_pct']:.1f}%) |"
            )
        lines.append("")

        lines.extend(
            [
                f"## Monte Carlo ({manifest['mc_iterations']} iter., seed {manifest['mc_seed']}) "
                f"— `{pid}`",
                "",
                (
                    "| Campeão | TF | Janela | Trades | Risco méd.% | Ret p5% | Ret p50% | "
                    "Ret p95% | DD p50% | DD p95% | DD p99% | P(DD>=30%) | P(DD>=50%) |"
                ),
                "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for r in mc_rows:
            if r["profile_id"] != pid:
                continue
            fl = "*" if r["insufficient_evidence"] else ""
            lines.append(
                f"| `{r['champion_id']}` | `{r['timeframe']}` | `{r['window_id']}` | "
                f"{r['trades_closed']}{fl} | {r['mean_realized_risk_pct']:.2f}% | "
                f"{r['ret_p5_pct']:+.2f}% | {r['ret_p50_pct']:+.2f}% | {r['ret_p95_pct']:+.2f}% | "
                f"{r['dd_p50_pct']:.2f}% | {r['dd_p95_pct']:.2f}% | {r['dd_p99_pct']:.2f}% | "
                f"{r['prob_dd_ge_30_pct']:.2f}% | {r['prob_dd_ge_50_pct']:.2f}% |"
            )
        lines.append("")

        lines.extend(
            [
                f"## Dependência de Outliers Top-3 (`{pid}`)",
                "",
                (
                    "| Campeão | TF | Janela | Trades | Base Ret% | Base PF | Top-3 (USDT / %) | "
                    "Sem Top-3 Ret% | Sem Top-3 PF | ΔRet% | ΔPF |"
                ),
                "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for r in out_rows:
            if r["profile_id"] != pid:
                continue
            fl = "*" if r["insufficient_evidence"] else ""
            sh = (
                "n/a"
                if r["top3_share_of_net_pct"] is None
                else f"{r['top3_share_of_net_pct']:.1f}%"
            )
            dpf = "n/a" if r["delta_pf"] is None else f"{r['delta_pf']:+.2f}"
            lines.append(
                f"| `{r['champion_id']}` | `{r['timeframe']}` | `{r['window_id']}` | "
                f"{r['trades_closed']}{fl} | {r['base_net_return_pct']:+.2f}% | "
                f"{_fmt_pf(r['base_profit_factor'])} | {r['top3_sum_usdt']:+.2f} ({sh}) | "
                f"{r['no_top3_net_pct']:+.2f}% | {_fmt_pf(r['no_top3_profit_factor'])} | "
                f"{r['delta_ret_pct']:+.2f}% | {dpf} |"
            )
        lines.append("")

    lines.append("_`*` indica `insufficient_evidence` (`< 30` trades fechados)._")
    (output_dir / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_batch27_walkforward_mc_study(
    *,
    cache_dir: Path,
    output_dir: Path,
    cache_source_label: str = "batch13-shard-0..4 (Run 52400568469)",
    mc_iterations: int = DEFAULT_MC_ITERATIONS,
    mc_seed: int = DEFAULT_MC_SEED,
    n_subperiods: int = DEFAULT_SUBPERIODS,
) -> dict[str, Any]:
    """Executa o Lote Empírico 27 100% offline (`_forbid_http`)."""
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
    wf_sub_rows: list[dict[str, Any]] = []
    wf_sum_rows: list[dict[str, Any]] = []
    mc_rows: list[dict[str, Any]] = []
    out_rows: list[dict[str, Any]] = []

    for win in BATCH13_WINDOWS:
        print(f"[Lote 27] Carregando cache {win.window_id}...", flush=True)
        assets_tf, macro_map, atr_tf, qvol_tf = _load_window_tf_data_safe(
            api, contracts, win.start_ms, win.end_ms
        )
        sub_bounds = split_window_subperiods(win.start_ms, win.end_ms, n_subperiods=n_subperiods)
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

            for prof in profiles:
                base_sim = simulate_batch27_portfolio(
                    assets_data=assets_tf[ch.timeframe],
                    signals_by_sym=sig_cache[sk],
                    atr_by_sym=atr_tf[ch.timeframe],
                    qvol_by_sym=qvol_tf[ch.timeframe],
                    exit_mode=ch.exit_mode,
                    timeframe=ch.timeframe,
                    profile=prof,
                    stop_override=ch.stop_override,
                    max_margin_fraction_of_cash=BASELINE_MARGIN_FRACTION,
                )
                for srow in base_sim["rows"]:
                    baseline_rows.append(
                        {
                            "window_id": win.window_id,
                            "symbols_count": len(assets_tf[ch.timeframe]),
                            "champion_id": ch.champion_id,
                            "strategy_id": ch.strategy_id,
                            "timeframe": ch.timeframe,
                            "side_mode": ch.side_mode,
                            "stop_override": ch.stop_override,
                            "exit_mode": ch.exit_mode.mode_id,
                            "profile_id": prof.id,
                            **srow,
                        }
                    )

                trades: list[ClosedTrade27] = base_sim["trades"]
                tot_row = base_sim["rows"][0]

                # 1) Walk-forward em sub-períodos cronológicos iguais (sem look-ahead)
                sub_rets: list[float] = []
                sub_dds: list[float] = []
                sub_trades = 0
                pos_cnt = 0
                any_insuff = False
                for idx, (s_ms, e_ms, sub_label) in enumerate(sub_bounds, start=1):
                    sub_sim = simulate_batch27_portfolio(
                        assets_data=assets_tf[ch.timeframe],
                        signals_by_sym=sig_cache[sk],
                        atr_by_sym=atr_tf[ch.timeframe],
                        qvol_by_sym=qvol_tf[ch.timeframe],
                        exit_mode=ch.exit_mode,
                        timeframe=ch.timeframe,
                        profile=prof,
                        stop_override=ch.stop_override,
                        max_margin_fraction_of_cash=BASELINE_MARGIN_FRACTION,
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
                            "champion_id": ch.champion_id,
                            "timeframe": ch.timeframe,
                            "stop_override": ch.stop_override,
                            "profile_id": prof.id,
                            "sub_index": idx,
                            "sub_label": sub_label,
                            "sub_start_utc": _ms_to_iso_utc(s_ms),
                            "sub_end_utc": _ms_to_iso_utc(e_ms),
                            "trades_closed": st["trades_closed"],
                            "insufficient_evidence": st["insufficient_evidence"],
                            "win_rate_pct": st["win_rate_pct"],
                            "net_return_usdt": st["net_return_usdt"],
                            "net_return_pct": st["net_return_pct"],
                            "profit_factor": st["profit_factor"],
                            "expectancy_r": st["expectancy_r"],
                            "max_drawdown_pct": st["max_drawdown_pct"],
                            "liquidations": st["liquidations"],
                            "is_positive": is_pos,
                        }
                    )
                wf_sum_rows.append(
                    {
                        "window_id": win.window_id,
                        "champion_id": ch.champion_id,
                        "timeframe": ch.timeframe,
                        "stop_override": ch.stop_override,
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

                # 2) Monte Carlo (bootstrap dos pares (r_multiple, risk_fraction) realizados)
                mc = run_monte_carlo_r_bootstrap(
                    trades,
                    nominal_risk_pct=prof.max_risk_per_trade_pct,
                    iterations=mc_iterations,
                    seed=mc_seed,
                )
                mc_rows.append(
                    {
                        "window_id": win.window_id,
                        "champion_id": ch.champion_id,
                        "timeframe": ch.timeframe,
                        "stop_override": ch.stop_override,
                        "profile_id": prof.id,
                        "base_net_return_pct": tot_row["net_return_pct"],
                        "base_max_dd_pct": tot_row["max_drawdown_pct"],
                        **mc,
                    }
                )

                # 3) Dependência de outliers (remoção dos top-3 melhores trades)
                out = analyze_top3_outliers(trades, capital_usdt=prof.capital_usdt, remove_k=3)
                out_rows.append(
                    {
                        "window_id": win.window_id,
                        "champion_id": ch.champion_id,
                        "timeframe": ch.timeframe,
                        "stop_override": ch.stop_override,
                        "profile_id": prof.id,
                        **out,
                    }
                )
            print(f"[Lote 27] {win.window_id} | {ch.champion_id} concluído.", flush=True)

    write_csv(output_dir / "baseline_windows.csv", baseline_rows)
    write_csv(output_dir / "walk_forward_subperiods.csv", wf_sub_rows)
    write_csv(output_dir / "walk_forward_summary.csv", wf_sum_rows)
    write_csv(output_dir / "monte_carlo.csv", mc_rows)
    write_csv(output_dir / "outliers_top3.csv", out_rows)
    (output_dir / "results.json").write_text(
        json.dumps(
            {
                "baseline_windows": baseline_rows,
                "walk_forward_subperiods": wf_sub_rows,
                "walk_forward_summary": wf_sum_rows,
                "monte_carlo": mc_rows,
                "outliers_top3": out_rows,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    manifest = {
        "batch": "lote_empirico_27_walkforward_montecarlo",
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
        "champions": [c.champion_id for c in BATCH25_CHAMPIONS],
        "windows": [w.window_id for w in BATCH13_WINDOWS],
        "profiles": [p.id for p in profiles],
        "caveats": list(BATCH27_CAVEATS),
        "counts": {
            "baseline_simulations": len(baseline_rows) // 3,
            "wf_subperiod_runs": len(wf_sub_rows),
            "wf_summary_rows": len(wf_sum_rows),
            "mc_rows": len(mc_rows),
            "outlier_rows": len(out_rows),
            "total_liquidations": sum(
                int(r["liquidations"]) for r in baseline_rows if r["side_slice"] == "TOTAL"
            ),
        },
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    _write_readme(output_dir, manifest, wf_sub_rows, wf_sum_rows, mc_rows, out_rows)
    return manifest
