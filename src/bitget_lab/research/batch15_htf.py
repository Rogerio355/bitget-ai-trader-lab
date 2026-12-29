"""Lote Empírico 15 — Varredura Offline HTF (6H, 12H e 1D) em Duas Janelas Opostas.

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; zero API keys; zero chamadas à API Bitget.
- Reaproveita 100% o cache local do Lote 13 (trava `_forbid_http`, nenhum holdout novo).
- Sem alterações nos 10 workflows de paper trading, painel unificado ou paper-state/*.
- Agregação estritamente causal (barras 1H fechadas em UTC): qualquer bucket incompleto,
  com gap ou desalinhado é descartado e contabilizado (zero imputação).
- Modo sempre `LONG_AND_SHORT`, reportando `TOTAL`, `LONG` e `SHORT` separados.
- Filtros:
  * `4H_EMA200_CAUSAL` em 6H, 12H e 1D.
  * `LOCAL_EMA100_CAUSAL` e `NO_MACRO_FILTER` adicionais como comparação no 6H.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import AccountProfile, load_lab_config
from bitget_lab.data import ONE_HOUR_MS, BitgetPublicClient, MarketDataCache
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.metrics import resolve_git_commit_sha
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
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
from bitget_lab.research.batch13_bidirectional import (
    _FIXED_2R,
    _FIXED_3_5R,
    _HYB_2R,
    BATCH13_WINDOWS,
    FilterMode,
    _ArmedOrd,
    _calc_pf,
    _collect_window_symbol,
    _OpenPos,
    apply_causal_filter,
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

HtfTimeframe = Literal["6H", "12H", "1D"]
HTF_TIMEFRAMES: tuple[HtfTimeframe, ...] = ("6H", "12H", "1D")
_HTF_HOURS: dict[HtfTimeframe, int] = {"6H": 6, "12H": 12, "1D": 24}
_HTF_BARS_PER_24H: dict[str, int] = {"6H": 4, "12H": 2, "1D": 1}

BATCH15_STRATEGIES: tuple[str, ...] = (
    # Candles (6)
    "C43",
    "C09",
    "C34",
    "C51",
    "C35",
    "C02",
    # Indicadores / Médias / Ichimoku / Osciladores (6)
    "S32",
    "S60",
    "S43",
    "S14",
    "S17",
    "S53",
)

BATCH15_EXITS: tuple[ExitModeSpec, ...] = (_FIXED_2R, _FIXED_3_5R, _HYB_2R)

BATCH15_FILTERS_BY_TF: dict[HtfTimeframe, tuple[FilterMode, ...]] = {
    "6H": ("4H_EMA200_CAUSAL", "LOCAL_EMA100_CAUSAL", "NO_MACRO_FILTER"),
    "12H": ("4H_EMA200_CAUSAL",),
    "1D": ("4H_EMA200_CAUSAL",),
}

# Warm-up mínimo estimado (barras) por estratégia para sinal maduro (documentado no relatório)
_STRATEGY_WARMUP_BARS: dict[str, int] = {
    "S32": 200,  # SMA 200
    "S14": 200,  # EMA 200
    "S17": 200,  # EMA 200
    "S43": 200,  # EMA 200
    "S60": 78,  # Ichimoku 52 + 26
    "S53": 50,
    "C43": 20,
    "C09": 20,
    "C34": 20,
    "C51": 20,
    "C35": 20,
    "C02": 20,
}

BATCH15_CAVEATS: tuple[str, ...] = (
    "offline_cache_only: zero chamadas à API pública da Bitget; dados carregados "
    "exclusivamente do cache local do Lote 13 (batch13-shard-0..4, Run 52400568469).",
    "no_new_holdout_unlocked: nenhum holdout novo foi desbloqueado; estudo exploratório "
    "sobre W1_2025_2026_BEAR_MIX (20 moedas) e W2_2024_BULL_MIX (17 moedas reais).",
    "htf_warmup_1d: estratégias com médias longas (S32/S14/S17/S43, 200 barras) exigem "
    "200 dias de warm-up em 1D; como o cache não foi estendido além da janela do Lote 13 "
    "(sem imputação e sem chamadas HTTP), W2_2024 (~366d) e W1_2025_2026 (~542d) têm menos "
    "barras efetivas e vários braços 1D ficam marcados com `insufficient_evidence` (< 30 trades).",
    "availability_2024: INITUSDT, HOMEUSDT e SKYAIUSDT inexistem em W2_2024 (zero imputação).",
)


@dataclass(frozen=True)
class HtfAggregationReport:
    """Auditoria da agregação causal de barras 1H fechadas para 6H/12H/1D (UTC)."""

    hours_per_bar: int
    input_1h_bars: int
    output_htf_bars: int
    discarded_incomplete_windows: int
    discarded_misaligned_bars: int


def aggregate_1h_to_htf(
    bars_1h: Sequence[OHLCVBar],
    *,
    hours: int,
) -> tuple[tuple[OHLCVBar, ...], HtfAggregationReport]:
    """Agrega barras 1H fechadas em candles UTC alinhados de `hours` horas (ex.: 6, 12, 24).

    Invariantes estritos (zero look-ahead):
    - Cada janela começa em múltiplo exato de `hours * ONE_HOUR_MS` (UTC).
    - Barras 1H desalinhadas ou com duração != `ONE_HOUR_MS` são descartadas e contadas.
    - Um candle HTF é emitido SOMENTE quando TODAS as `hours` barras 1H consecutivas
      (`bucket_start + k * ONE_HOUR_MS`, k = 0..hours-1) estão presentes.
    - Campos `mark_*` são agregados apenas quando TODAS as `hours` barras possuem mark price.
    """
    if hours < 1 or 24 % hours != 0:
        raise ValueError(f"hours must be a positive divisor of 24, got {hours}")

    span_ms = hours * ONE_HOUR_MS
    buckets: dict[int, dict[int, OHLCVBar]] = defaultdict(dict)
    misaligned = 0

    for bar in bars_1h:
        duration = bar.close_timestamp_ms - bar.timestamp_ms
        if duration != ONE_HOUR_MS or (bar.timestamp_ms % ONE_HOUR_MS) != 0:
            misaligned += 1
            continue
        bucket_start = (bar.timestamp_ms // span_ms) * span_ms
        buckets[bucket_start][bar.timestamp_ms] = bar

    out: list[OHLCVBar] = []
    discarded_incomplete = 0

    for bucket_start in sorted(buckets):
        slot_map = buckets[bucket_start]
        parts: list[OHLCVBar] = []
        complete = True
        for k in range(hours):
            b = slot_map.get(bucket_start + k * ONE_HOUR_MS)
            if b is None:
                complete = False
                break
            parts.append(b)
        if not complete:
            discarded_incomplete += 1
            continue

        has_mark = all(
            b.mark_open is not None
            and b.mark_high is not None
            and b.mark_low is not None
            and b.mark_close is not None
            for b in parts
        )
        out.append(
            OHLCVBar(
                timestamp_ms=bucket_start,
                close_timestamp_ms=bucket_start + span_ms,
                open=parts[0].open,
                high=max(b.high for b in parts),
                low=min(b.low for b in parts),
                close=parts[-1].close,
                volume=sum(b.volume for b in parts),
                mark_open=parts[0].mark_open if has_mark else None,
                mark_high=(
                    max(b.mark_high for b in parts)  # type: ignore[type-var]
                    if has_mark
                    else None
                ),
                mark_low=(
                    min(b.mark_low for b in parts)  # type: ignore[type-var]
                    if has_mark
                    else None
                ),
                mark_close=parts[-1].mark_close if has_mark else None,
            )
        )

    return tuple(out), HtfAggregationReport(
        hours_per_bar=hours,
        input_1h_bars=len(bars_1h),
        output_htf_bars=len(out),
        discarded_incomplete_windows=discarded_incomplete,
        discarded_misaligned_bars=misaligned,
    )


def _forbid_http(url: str, params: dict[str, Any]) -> dict[str, Any]:
    raise RuntimeError(f"OFFLINE_CACHE_ONLY: HTTP call forbidden ({url}, {params})")


def simulate_htf_bidirectional_portfolio(
    *,
    assets_data: dict[str, tuple[ContractSpec, Sequence[OHLCVBar]]],
    signals_by_sym: dict[str, Sequence[EntrySignal]],
    atr_by_sym: dict[str, list[float]],
    qvol_by_sym: dict[str, list[float]],
    exit_mode: ExitModeSpec,
    timeframe: HtfTimeframe,
    profile: AccountProfile,
) -> dict[str, Any]:
    """Simulador causal HTF LONG_AND_SHORT (2 slots, 5x, volume_24h, taker_taker)."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")

    exit_cfg = exit_mode.to_exit_config(timeframe)
    costs = _taker_cost_model()
    lookback = _HTF_BARS_PER_24H[timeframe]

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
            "rej_maxP": rej.get("MAX_POSITIONS_REACHED", 0) if label == "TOTAL" else None,
            "rej_minQ": rej.get("BELOW_MIN_QTY", 0) if label == "TOTAL" else None,
            "rej_minN": rej.get("BELOW_MIN_NOTIONAL", 0) if label == "TOTAL" else None,
            "rej_liqS": rej.get("STOP_BEYOND_LIQUIDATION", 0) if label == "TOTAL" else None,
            "rej_noM": rej.get("NO_AVAILABLE_MARGIN", 0) if label == "TOTAL" else None,
            "rej_maxRisk": rej.get("MAX_TOTAL_RISK_REACHED", 0) if label == "TOTAL" else None,
        }

    return {
        "rows": [
            _side_stats("TOTAL", closed_records),
            _side_stats("LONG", [x for x in closed_records if x[0] == "LONG"]),
            _side_stats("SHORT", [x for x in closed_records if x[0] == "SHORT"]),
        ]
    }


def _build_top_summary(results_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Consolida candidatos TOTAL em reference_50_5x que rodaram nas duas janelas."""
    by_key: dict[tuple[str, str, str, str], dict[str, dict[str, Any]]] = {}
    for r in results_rows:
        if r["side_slice"] != "TOTAL" or r["profile_id"] != "reference_50_5x":
            continue
        k = (r["timeframe"], r["strategy_id"], r["exit_mode"], r["filter_mode"])
        by_key.setdefault(k, {})[r["window_id"]] = r

    summary: list[dict[str, Any]] = []
    for (tf, sid, ex, fm), wmap in by_key.items():
        w1 = wmap.get("W1_2025_2026_BEAR_MIX")
        w2 = wmap.get("W2_2024_BULL_MIX")
        if w1 is None or w2 is None:
            continue
        both_pos = float(w1["net_return_pct"]) > 0.0 and float(w2["net_return_pct"]) > 0.0
        both_st03_pos = (
            float(w1["stress_003_net_pct"]) > 0.0 and float(w2["stress_003_net_pct"]) > 0.0
        )
        both_suff = (not w1["insufficient_evidence"]) and (not w2["insufficient_evidence"])
        min_ret = min(float(w1["net_return_pct"]), float(w2["net_return_pct"]))
        summary.append(
            {
                "timeframe": tf,
                "strategy_id": sid,
                "exit_mode": ex,
                "filter_mode": fm,
                "both_windows_positive": both_pos,
                "both_windows_st03_positive": both_st03_pos,
                "both_windows_sufficient_n30": both_suff,
                "w1_trades": w1["trades_closed"],
                "w1_ret_pct": w1["net_return_pct"],
                "w1_pf": w1["profit_factor"],
                "w1_er": w1["expectancy_r"],
                "w1_dd_pct": w1["max_drawdown_pct"],
                "w1_st03_pct": w1["stress_003_net_pct"],
                "w1_liqs": w1["liquidations"],
                "w2_trades": w2["trades_closed"],
                "w2_ret_pct": w2["net_return_pct"],
                "w2_pf": w2["profit_factor"],
                "w2_er": w2["expectancy_r"],
                "w2_dd_pct": w2["max_drawdown_pct"],
                "w2_st03_pct": w2["stress_003_net_pct"],
                "w2_liqs": w2["liquidations"],
                "min_window_ret_pct": round(min_ret, 2),
                "avg_window_ret_pct": round(
                    0.5 * (float(w1["net_return_pct"]) + float(w2["net_return_pct"])), 2
                ),
            }
        )
    summary.sort(
        key=lambda x: (
            not x["both_windows_sufficient_n30"],
            not x["both_windows_st03_positive"],
            not x["both_windows_positive"],
            -x["min_window_ret_pct"],
        )
    )
    return summary


def _write_readme(
    output_dir: Path,
    manifest: dict[str, Any],
    summary: list[dict[str, Any]],
    agg_audit: list[dict[str, Any]],
) -> None:
    lines = [
        "# Lote Empírico 15 — Varredura Offline HTF (`6H`, `12H` e `1D`)",
        "",
        f"- **Fonte de dados:** `{manifest['cache_source']}` — **zero chamadas à API Bitget**.",
        "- **Travas:** `LIVE_TRADING_ENABLED = False`, zero API keys, nenhum holdout novo "
        "desbloqueado.",
        f"- **Escopo:** `{manifest['counts']['portfolio_simulations']}` simulações de carteira "
        f"(`{manifest['counts']['results_rows']}` linhas incluindo `TOTAL`/`LONG`/`SHORT`).",
        f"- **Estratégias ({len(BATCH15_STRATEGIES)}):** "
        + ", ".join(f"`{s}`" for s in BATCH15_STRATEGIES),
        "- **Saídas:** `fixed_2_0r`, `fixed_3_5r`, `hybrid_p50_2_0r_be_trail`.",
        "- **Filtros:** `4H_EMA200_CAUSAL` em `6H`/`12H`/`1D` + `LOCAL_EMA100_CAUSAL` e "
        "`NO_MACRO_FILTER` como comparação no `6H`.",
        "- **Carteira:** `reference_50_5x` e `reference_20_5x`, 5x, máx. 2 slots, "
        "`tie_breaker=\"volume_24h\"`, `taker_taker`.",
        "",
        "## 1. Resumo da Agregação Causal UTC (`1H -> 6H / 12H / 1D`)",
        "",
    ]
    for win_id in ("W1_2025_2026_BEAR_MIX", "W2_2024_BULL_MIX"):
        for tf in HTF_TIMEFRAMES:
            sub = [r for r in agg_audit if r["window_id"] == win_id and r["timeframe"] == tf]
            if not sub:
                continue
            tot_out = sum(int(r["output_htf_bars"]) for r in sub)
            tot_inc = sum(int(r["discarded_incomplete_windows"]) for r in sub)
            tot_mis = sum(int(r["discarded_misaligned_bars"]) for r in sub)
            lines.append(
                f"- `{win_id}` | `{tf}`: `{len(sub)}` moedas, `{tot_out}` barras fechadas, "
                f"`{tot_inc}` janelas incompletas descartadas, `{tot_mis}` barras 1H desalinhadas."
            )

    lines += [
        "",
        "## 2. Top 20 Candidatos Robustos (`reference_50_5x`, `TOTAL`, ambas as janelas)",
        "",
        "| TF | Estrat. | Saída | Filtro | W1 tr | W1 Ret% | W1 PF | W1 DD% | W1 St03% "
        "| W2 tr | W2 Ret% | W2 PF | W2 DD% | W2 St03% | n≥30? | St03+>0? |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in summary[:20]:
        lines.append(
            f"| `{r['timeframe']}` | `{r['strategy_id']}` | `{r['exit_mode']}` "
            f"| `{r['filter_mode']}` "
            f"| {r['w1_trades']} | {r['w1_ret_pct']}% | {r['w1_pf']} | {r['w1_dd_pct']}% "
            f"| {r['w1_st03_pct']}% "
            f"| {r['w2_trades']} | {r['w2_ret_pct']}% | {r['w2_pf']} | {r['w2_dd_pct']}% "
            f"| {r['w2_st03_pct']}% "
            f"| {'SIM' if r['both_windows_sufficient_n30'] else 'NÃO'} "
            f"| {'SIM' if r['both_windows_st03_positive'] else 'NÃO'} |"
        )

    lines += ["", "## 3. Ressalvas", ""]
    for c in BATCH15_CAVEATS:
        lines.append(f"- {c}")
    (output_dir / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_batch15_htf_study(
    *,
    cache_dir: Path,
    output_dir: Path,
    cache_source_label: str = "batch13-shard-0..4 (Run 52400568469)",
) -> dict[str, Any]:
    """Executa o Lote Empírico 15 estritamente offline a partir do cache local."""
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

    agg_audit_rows: list[dict[str, Any]] = []
    results_rows: list[dict[str, Any]] = []
    sim_count = 0

    for win in BATCH13_WINDOWS:
        assets_tf: dict[HtfTimeframe, dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]]] = {
            tf: {} for tf in HTF_TIMEFRAMES
        }
        macro_map: dict[str, tuple[OHLCVBar, ...]] = {}
        atr_tf: dict[HtfTimeframe, dict[str, list[float]]] = {tf: {} for tf in HTF_TIMEFRAMES}
        qvol_tf: dict[HtfTimeframe, dict[str, list[float]]] = {tf: {} for tf in HTF_TIMEFRAMES}

        for sym in BATCH12_SYMBOLS:
            if sym not in contracts:
                continue
            series, _, avail = _collect_window_symbol(api=api, symbol=sym, window=win)
            if not avail["available"]:
                continue
            ct = contracts[sym]
            macro_map[sym] = series["4H"]
            bars_1h = series["1H"]
            for tf in HTF_TIMEFRAMES:
                htf_bars, rep = aggregate_1h_to_htf(bars_1h, hours=_HTF_HOURS[tf])
                agg_audit_rows.append(
                    {
                        "window_id": win.window_id,
                        "symbol": sym,
                        "timeframe": tf,
                        "hours_per_bar": rep.hours_per_bar,
                        "input_1h_bars": rep.input_1h_bars,
                        "output_htf_bars": rep.output_htf_bars,
                        "discarded_incomplete_windows": rep.discarded_incomplete_windows,
                        "discarded_misaligned_bars": rep.discarded_misaligned_bars,
                    }
                )
                if len(htf_bars) < 30:
                    continue
                assets_tf[tf][sym] = (ct, htf_bars)
                atr_tf[tf][sym] = _compute_atr_filled(htf_bars, ct.tick_size, 14)
                pq = [0.0] * (len(htf_bars) + 1)
                for bi, b in enumerate(htf_bars):
                    pq[bi + 1] = pq[bi] + max(0.0, b.volume * b.close)
                qvol_tf[tf][sym] = pq

        for tf in HTF_TIMEFRAMES:
            print(
                f"[{win.window_id} | {tf}] syms={len(assets_tf[tf])} "
                f"strategies={len(BATCH15_STRATEGIES)} filters={len(BATCH15_FILTERS_BY_TF[tf])}",
                flush=True,
            )
            if not assets_tf[tf]:
                continue
            for sid in BATCH15_STRATEGIES:
                raw_by_sym: dict[str, list[EntrySignal]] = {}
                for sym, (_, bars) in assets_tf[tf].items():
                    raw_e, _ = generate_strategy_signals(
                        strategy_id=sid,
                        bars=bars,
                        side_mode="LONG_AND_SHORT",
                        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                        exit_config=ExitManagementConfig(
                            target_r_multiple=2.0, allow_signal_exit=False
                        ),
                    )
                    raw_by_sym[sym] = raw_e

                for fmode in BATCH15_FILTERS_BY_TF[tf]:
                    filt_by_sym = {
                        sym: apply_causal_filter(
                            raw_by_sym[sym], assets_tf[tf][sym][1], macro_map[sym], fmode
                        )
                        for sym in raw_by_sym
                    }
                    for ex in BATCH15_EXITS:
                        for prof in (p50, p20):
                            sim = simulate_htf_bidirectional_portfolio(
                                assets_data=assets_tf[tf],
                                signals_by_sym=filt_by_sym,
                                atr_by_sym=atr_tf[tf],
                                qvol_by_sym=qvol_tf[tf],
                                exit_mode=ex,
                                timeframe=tf,
                                profile=prof,
                            )
                            sim_count += 1
                            for srow in sim["rows"]:
                                results_rows.append(
                                    {
                                        "window_id": win.window_id,
                                        "window_label": win.label,
                                        "symbols_count": len(assets_tf[tf]),
                                        "timeframe": tf,
                                        "strategy_id": sid,
                                        "warmup_bars_est": _STRATEGY_WARMUP_BARS.get(sid, 0),
                                        "exit_mode": ex.mode_id,
                                        "filter_mode": fmode,
                                        "profile_id": prof.id,
                                        "exec_mode": "taker_taker",
                                        "tie_breaker": "volume_24h",
                                        **srow,
                                    }
                                )

    summary = _build_top_summary(results_rows)
    write_csv(output_dir / "htf_aggregation_audit.csv", agg_audit_rows)
    write_csv(output_dir / "htf_results.csv", results_rows)
    (output_dir / "htf_results.json").write_text(
        json.dumps(results_rows, indent=2), encoding="utf-8"
    )
    write_csv(output_dir / "htf_multiwindow_summary.csv", summary)

    manifest = {
        "batch": "lote_empirico_15_htf_6h_12h_1d",
        "git_commit_sha": resolve_git_commit_sha(),
        "generated_at_utc": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "bitget_api_calls": 0,
        "cache_source": cache_source_label,
        "holdout_unlocked": False,
        "timeframes": list(HTF_TIMEFRAMES),
        "strategies": list(BATCH15_STRATEGIES),
        "exit_modes": [e.mode_id for e in BATCH15_EXITS],
        "filters_by_timeframe": {k: list(v) for k, v in BATCH15_FILTERS_BY_TF.items()},
        "caveats": list(BATCH15_CAVEATS),
        "counts": {
            "aggregation_audit_rows": len(agg_audit_rows),
            "portfolio_simulations": sim_count,
            "results_rows": len(results_rows),
            "multiwindow_summary_rows": len(summary),
            "total_liquidations": sum(
                int(r["liquidations"]) for r in results_rows if r["side_slice"] == "TOTAL"
            ),
        },
        "top_10_robust": summary[:10],
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    _write_readme(output_dir, manifest, summary, agg_audit_rows)
    return manifest
