"""Lote Empírico 14 — Estudo Controlado de `tie_breaker` Causal.

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; zero API keys; zero chamadas à API Bitget.
- Reaproveita exclusivamente o cache local de W1_2025_2026 e W2_2024 do Lote 13,
  sem desbloquear nenhum holdout novo.
- Sem alterações nos 10 workflows de paper trading, painel unificado ou paper-state/*.
- Todos os 5 critérios de `tie_breaker` são 100% causais (usam apenas barras fechadas <= t):
  (a) volume_24h             — volume financeiro móvel 24h até a barra de sinal (baseline)
  (b) atr_pct_desc           — ATR(14) / close na barra de sinal
  (c) adx_14_desc            — ADX(14) de Wilder na barra de sinal
  (d) distance_ema200_4h_desc — distância % causal até a EMA(200) 4H fechada a favor do lado
  (e) signal_body_atr_desc   — |close - open| / ATR(14) no candle de sinal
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
from bitget_lab.data import BitgetPublicClient, MarketDataCache, align_htf_to_ltf
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.indicators import ema
from bitget_lab.indicators.trend import adx
from bitget_lab.metrics import resolve_git_commit_sha
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch11_exits import (
    MAKER_FEE,
    TAKER_FEE,
    TAKER_ONE_WAY_SLIP_RATE,
    ExecMode,
    ExitModeSpec,
    _compute_atr_filled,
    _funding_events_count,
    _taker_cost_model,
    write_csv,
)
from bitget_lab.research.batch12_ltf_scan import BATCH12_SYMBOLS
from bitget_lab.research.batch13_bidirectional import (
    _BARS_PER_24H,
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

TieBreakerMode = Literal[
    "volume_24h",
    "atr_pct_desc",
    "adx_14_desc",
    "distance_ema200_4h_desc",
    "signal_body_atr_desc",
]

TIE_BREAKERS: tuple[TieBreakerMode, ...] = (
    "volume_24h",
    "atr_pct_desc",
    "adx_14_desc",
    "distance_ema200_4h_desc",
    "signal_body_atr_desc",
)

BATCH14_CAVEATS: tuple[str, ...] = (
    "offline_cache_only: zero chamadas à API pública da Bitget; dados carregados "
    "exclusivamente do cache local do Lote 13 (batch13-shard-0..4, Run 52400568469).",
    "no_new_holdout_unlocked: nenhum holdout novo foi desbloqueado; estudo controlado "
    "sobre as duas janelas já auditadas no Lote 13 (W1_2025_2026_BEAR_MIX e W2_2024_BULL_MIX).",
    "maker_taker_ohlcv: simulação em barras OHLCV não modela fila do livro, parciais nem "
    "non-fill de ordens limite maker; stop-loss/trailing/BE são sempre executados como taker.",
)


@dataclass(frozen=True)
class Batch14ArmSpec:
    arm_id: str
    strategy_id: str
    timeframe: Literal["2H", "30m"]
    side_mode: Literal["LONG", "SHORT", "LONG_AND_SHORT"]
    exit_mode: ExitModeSpec
    filter_mode: FilterMode
    exec_modes: tuple[ExecMode, ...]


BATCH14_ARMS: tuple[Batch14ArmSpec, ...] = (
    # 2H (taker_taker)
    Batch14ArmSpec(
        "C43_LS_2R", "C43", "2H", "LONG_AND_SHORT", _FIXED_2R, "4H_EMA200_CAUSAL", ("taker_taker",)
    ),
    Batch14ArmSpec(
        "C09_SHORT_2R", "C09", "2H", "SHORT", _FIXED_2R, "4H_EMA200_CAUSAL", ("taker_taker",)
    ),
    Batch14ArmSpec(
        "S60_SHORT_HYBRID",
        "S60",
        "2H",
        "SHORT",
        _HYB_2R,
        "4H_EMA200_CAUSAL",
        ("taker_taker",),
    ),
    Batch14ArmSpec(
        "S60_SHORT_2R", "S60", "2H", "SHORT", _FIXED_2R, "4H_EMA200_CAUSAL", ("taker_taker",)
    ),
    Batch14ArmSpec(
        "S32_SHORT_2R", "S32", "2H", "SHORT", _FIXED_2R, "4H_EMA200_CAUSAL", ("taker_taker",)
    ),
    # 30m (taker_taker + maker_taker realista)
    Batch14ArmSpec(
        "C34_LONG_3_5R",
        "C34",
        "30m",
        "LONG",
        _FIXED_3_5R,
        "4H_EMA200_CAUSAL",
        ("taker_taker", "maker_taker"),
    ),
    Batch14ArmSpec(
        "C51_SHORT_3_5R",
        "C51",
        "30m",
        "SHORT",
        _FIXED_3_5R,
        "4H_EMA200_CAUSAL",
        ("taker_taker", "maker_taker"),
    ),
    Batch14ArmSpec(
        "C35_SHORT_HYBRID",
        "C35",
        "30m",
        "SHORT",
        _HYB_2R,
        "LOCAL_EMA100_CAUSAL",
        ("taker_taker", "maker_taker"),
    ),
)


@dataclass(frozen=True)
class CausalTieBreakerFeatures:
    """Séries pré-computadas 100% causais para um ativo em um timeframe."""

    qvol_prefix: list[float]
    atr_14: list[float]
    adx_14: list[float]
    dist_ema200_4h_long_pct: list[float]  # 100 * (h_close - ema200) / ema200; NaN se em warmup
    bars: Sequence[OHLCVBar]
    lookback_24h: int


def build_causal_tie_breaker_features(
    *,
    bars: Sequence[OHLCVBar],
    macro_4h: Sequence[OHLCVBar],
    tick_size: float,
    timeframe: str,
) -> CausalTieBreakerFeatures:
    """Constrói séries estritamente causais para todos os 5 critérios de tie_breaker."""
    n = len(bars)
    qvol_prefix = [0.0] * (n + 1)
    highs: list[float] = []
    lows: list[float] = []
    closes: list[float] = []
    for i, b in enumerate(bars):
        qvol_prefix[i + 1] = qvol_prefix[i] + max(0.0, b.volume * b.close)
        highs.append(b.high)
        lows.append(b.low)
        closes.append(b.close)

    atr_vals = _compute_atr_filled(bars, tick_size, 14)
    adx_vals = adx(highs, lows, closes, period=14).adx if n > 14 else [float("nan")] * n

    dist_long: list[float] = [float("nan")] * n
    if macro_4h and n > 0:
        htf_closes = [hb.close for hb in macro_4h]
        htf_ema200 = ema(htf_closes, 200)
        ema_by_ts = {hb.timestamp_ms: ev for hb, ev in zip(macro_4h, htf_ema200, strict=True)}
        aligned_htf = align_htf_to_ltf(bars, macro_4h)
        for i, h_bar in enumerate(aligned_htf):
            if h_bar is None:
                continue
            ev = ema_by_ts.get(h_bar.timestamp_ms, float("nan"))
            if math.isfinite(ev) and ev > 0.0:
                dist_long[i] = 100.0 * (h_bar.close - ev) / ev

    return CausalTieBreakerFeatures(
        qvol_prefix=qvol_prefix,
        atr_14=atr_vals,
        adx_14=adx_vals,
        dist_ema200_4h_long_pct=dist_long,
        bars=bars,
        lookback_24h=_BARS_PER_24H.get(timeframe, 12),
    )


def compute_tie_breaker_score(
    *,
    mode: TieBreakerMode,
    features: CausalTieBreakerFeatures,
    signal_bar_index: int,
    side: Literal["LONG", "SHORT"],
) -> float:
    """Retorna score estritamente causal na barra `signal_bar_index` (maior = maior prioridade)."""
    si = signal_bar_index
    if si < 0 or si >= len(features.bars):
        return float("-inf")
    bar = features.bars[si]

    if mode == "volume_24h":
        pq = features.qvol_prefix
        lb = features.lookback_24h
        return float(pq[si + 1] - pq[max(0, si - lb + 1)])

    if mode == "atr_pct_desc":
        av = features.atr_14[si]
        if math.isfinite(av) and bar.close > 0.0:
            return float(av / bar.close)
        return 0.0

    if mode == "adx_14_desc":
        dv = features.adx_14[si]
        return float(dv) if math.isfinite(dv) else 0.0

    if mode == "distance_ema200_4h_desc":
        raw = features.dist_ema200_4h_long_pct[si]
        if not math.isfinite(raw):
            return float("-inf")
        return float(raw if side == "LONG" else -raw)

    if mode == "signal_body_atr_desc":
        av = features.atr_14[si]
        if math.isfinite(av) and av > 0.0:
            return float(abs(bar.close - bar.open) / av)
        return 0.0

    raise ValueError(f"Unsupported tie_breaker mode: {mode}")


def simulate_portfolio_with_tie_breaker(
    *,
    assets_data: dict[str, tuple[ContractSpec, Sequence[OHLCVBar]]],
    signals_by_sym: dict[str, Sequence[EntrySignal]],
    features_by_sym: dict[str, CausalTieBreakerFeatures],
    exit_mode: ExitModeSpec,
    timeframe: str,
    profile: AccountProfile,
    exec_mode: ExecMode,
    tie_breaker: TieBreakerMode,
) -> dict[str, Any]:
    """Simulador causal multi-ativo (2 slots globais) parametrizado por `tie_breaker`."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")

    exit_cfg = exit_mode.to_exit_config(timeframe)
    costs = _taker_cost_model()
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
    rej: Counter[str] = Counter()
    liqs = 0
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
            a_val = features_by_sym[pos.symbol].atr_14[cur_idx]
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
            feats = features_by_sym[sym]
            score = compute_tie_breaker_score(
                mode=tie_breaker,
                features=feats,
                signal_bar_index=si,
                side=sig.side,
            )
            eb = 1 if sig.order_type == "MARKET_NEXT_OPEN" else sig.expiry_bars
            armed_orders.append(_ArmedOrd(sym, sig, si, si + eb, feats.atr_14[si], score))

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
    nt = len(closed_records)
    pnls = [x[1] for x in closed_records]
    rs = [x[2] for x in closed_records]
    st01 = sum(x[3] for x in closed_records)
    st03 = sum(x[4] for x in closed_records)
    wins = sum(1 for v in pnls if v > 0.0)
    net = sum(pnls)
    return {
        "trades_closed": nt,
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
        "rej_maxP": rej.get("MAX_POSITIONS_REACHED", 0),
        "rej_minQ": rej.get("BELOW_MIN_QTY", 0),
        "rej_minN": rej.get("BELOW_MIN_NOTIONAL", 0),
        "rej_liqS": rej.get("STOP_BEYOND_LIQUIDATION", 0),
        "rej_noM": rej.get("NO_AVAILABLE_MARGIN", 0),
        "rej_maxRisk": rej.get("MAX_TOTAL_RISK_REACHED", 0),
    }


def _forbid_http(url: str, params: dict[str, Any]) -> dict[str, Any]:
    raise RuntimeError(f"OFFLINE_CACHE_ONLY: HTTP call forbidden ({url}, {params})")


def _compute_rankings_and_summaries(
    rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Calcula deltas vs volume_24h, ranking médio consolidado e resumo por janela."""
    # Índice do baseline volume_24h por fatia (window, arm, exec_mode, profile)
    base_map: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    groups: dict[tuple[str, str, str, str], list[dict[str, Any]]] = {}
    for r in rows:
        gk = (r["window_id"], r["arm_id"], r["exec_mode"], r["profile_id"])
        groups.setdefault(gk, []).append(r)
        if r["tie_breaker"] == "volume_24h":
            base_map[gk] = r

    for gk, grp in groups.items():
        base = base_map[gk]
        # Rank por net_return_pct desc (empate: PF desc, MaxDD asc)
        ranked = sorted(
            grp,
            key=lambda x: (
                -float(x["net_return_pct"]),
                -(float(x["profit_factor"]) if x["profit_factor"] is not None else -1.0),
                float(x["max_drawdown_pct"]),
            ),
        )
        for pos, r in enumerate(ranked, start=1):
            r["slice_rank_ret"] = pos
            r["delta_ret_pct_vs_vol24h"] = round(
                float(r["net_return_pct"]) - float(base["net_return_pct"]), 2
            )
            r["delta_er_vs_vol24h"] = round(
                float(r["expectancy_r"]) - float(base["expectancy_r"]), 4
            )
            r["delta_dd_vs_vol24h"] = round(
                float(r["max_drawdown_pct"]) - float(base["max_drawdown_pct"]), 2
            )
            if r["profit_factor"] is not None and base["profit_factor"] is not None:
                r["delta_pf_vs_vol24h"] = round(
                    float(r["profit_factor"]) - float(base["profit_factor"]), 4
                )
            else:
                r["delta_pf_vs_vol24h"] = None
            r["delta_st03_pct_vs_vol24h"] = round(
                float(r["stress_003_net_pct"]) - float(base["stress_003_net_pct"]), 2
            )

    def _agg_for_subset(scope: str, subset: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for tb in TIE_BREAKERS:
            sub = [x for x in subset if x["tie_breaker"] == tb]
            n = len(sub)
            if n == 0:
                continue
            pfs = [float(x["profit_factor"]) for x in sub if x["profit_factor"] is not None]
            dpfs = [
                float(x["delta_pf_vs_vol24h"]) for x in sub if x["delta_pf_vs_vol24h"] is not None
            ]
            out.append(
                {
                    "scope": scope,
                    "tie_breaker": tb,
                    "slices_count": n,
                    "avg_rank_ret": round(sum(x["slice_rank_ret"] for x in sub) / n, 3),
                    "wins_rank_1": sum(1 for x in sub if x["slice_rank_ret"] == 1),
                    "beats_vol24h_count": sum(
                        1 for x in sub if float(x["delta_ret_pct_vs_vol24h"]) > 0.0
                    ),
                    "avg_trades": round(sum(x["trades_closed"] for x in sub) / n, 1),
                    "avg_net_return_pct": round(
                        sum(float(x["net_return_pct"]) for x in sub) / n, 2
                    ),
                    "avg_delta_ret_pct_vs_vol24h": round(
                        sum(float(x["delta_ret_pct_vs_vol24h"]) for x in sub) / n, 2
                    ),
                    "avg_pf": round(sum(pfs) / len(pfs), 4) if pfs else None,
                    "avg_delta_pf_vs_vol24h": round(sum(dpfs) / len(dpfs), 4) if dpfs else None,
                    "avg_expectancy_r": round(sum(float(x["expectancy_r"]) for x in sub) / n, 4),
                    "avg_delta_er_vs_vol24h": round(
                        sum(float(x["delta_er_vs_vol24h"]) for x in sub) / n, 4
                    ),
                    "avg_max_dd_pct": round(sum(float(x["max_drawdown_pct"]) for x in sub) / n, 2),
                    "avg_delta_dd_vs_vol24h": round(
                        sum(float(x["delta_dd_vs_vol24h"]) for x in sub) / n, 2
                    ),
                    "total_liquidations": sum(int(x["liquidations"]) for x in sub),
                    "avg_stress_001_pct": round(
                        sum(float(x["stress_001_net_pct"]) for x in sub) / n, 2
                    ),
                    "avg_stress_003_pct": round(
                        sum(float(x["stress_003_net_pct"]) for x in sub) / n, 2
                    ),
                    "avg_delta_st03_pct_vs_vol24h": round(
                        sum(float(x["delta_st03_pct_vs_vol24h"]) for x in sub) / n, 2
                    ),
                    "total_rej_maxP": sum(int(x["rej_maxP"]) for x in sub),
                }
            )
        out.sort(key=lambda r: (r["avg_rank_ret"], -r["avg_net_return_pct"]))
        return out

    overall = _agg_for_subset("ALL_WINDOWS", rows)
    by_window: list[dict[str, Any]] = []
    for win in BATCH13_WINDOWS:
        by_window.extend(
            _agg_for_subset(win.window_id, [r for r in rows if r["window_id"] == win.window_id])
        )

    # Pivot compacto por (window, arm, exec_mode, profile)
    pivot: list[dict[str, Any]] = []
    for gk, grp in sorted(groups.items()):
        win_id, arm_id, em, prof_id = gk
        rec: dict[str, Any] = {
            "window_id": win_id,
            "arm_id": arm_id,
            "exec_mode": em,
            "profile_id": prof_id,
        }
        by_tb = {r["tie_breaker"]: r for r in grp}
        for tb in TIE_BREAKERS:
            x = by_tb[tb]
            rec[f"{tb}_ret_pct"] = x["net_return_pct"]
            rec[f"{tb}_pf"] = x["profit_factor"]
            rec[f"{tb}_dd_pct"] = x["max_drawdown_pct"]
            rec[f"{tb}_trades"] = x["trades_closed"]
        pivot.append(rec)

    return overall, by_window, pivot


def run_batch14_tie_breaker_study(
    *,
    cache_dir: Path,
    output_dir: Path,
    cache_source_label: str = "batch13-shard-0..4 (Run 52400568469)",
) -> dict[str, Any]:
    """Executa o Lote Empírico 14 exclusivamente a partir do cache local (zero HTTP)."""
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

    rows: list[dict[str, Any]] = []
    for win in BATCH13_WINDOWS:
        assets_tf: dict[str, dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]]] = {
            "2H": {},
            "30m": {},
        }
        macro_map: dict[str, tuple[OHLCVBar, ...]] = {}
        feats_tf: dict[str, dict[str, CausalTieBreakerFeatures]] = {"2H": {}, "30m": {}}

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
                feats_tf[tf][sym] = build_causal_tie_breaker_features(
                    bars=bars,
                    macro_4h=series["4H"],
                    tick_size=ct.tick_size,
                    timeframe=tf,
                )

        print(
            f"[{win.window_id}] Offline cache loaded | "
            f"2H syms={len(assets_tf['2H'])} 30m syms={len(assets_tf['30m'])}",
            flush=True,
        )

        # Pré-gera sinais filtrados uma vez por braço
        for arm in BATCH14_ARMS:
            filt_by_sym: dict[str, list[EntrySignal]] = {}
            for sym, (_, bars) in assets_tf[arm.timeframe].items():
                raw_e, _ = generate_strategy_signals(
                    strategy_id=arm.strategy_id,
                    bars=bars,
                    side_mode=arm.side_mode,
                    stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                    exit_config=ExitManagementConfig(
                        target_r_multiple=2.0, allow_signal_exit=False
                    ),
                )
                filt_by_sym[sym] = apply_causal_filter(
                    raw_e, bars, macro_map[sym], arm.filter_mode
                )

            for em in arm.exec_modes:
                for prof in (p50, p20):
                    for tb in TIE_BREAKERS:
                        sim = simulate_portfolio_with_tie_breaker(
                            assets_data=assets_tf[arm.timeframe],
                            signals_by_sym=filt_by_sym,
                            features_by_sym=feats_tf[arm.timeframe],
                            exit_mode=arm.exit_mode,
                            timeframe=arm.timeframe,
                            profile=prof,
                            exec_mode=em,
                            tie_breaker=tb,
                        )
                        rows.append(
                            {
                                "window_id": win.window_id,
                                "window_label": win.label,
                                "symbols_count": len(assets_tf[arm.timeframe]),
                                "arm_id": arm.arm_id,
                                "strategy_id": arm.strategy_id,
                                "timeframe": arm.timeframe,
                                "side_mode": arm.side_mode,
                                "exit_mode": arm.exit_mode.mode_id,
                                "filter_mode": arm.filter_mode,
                                "exec_mode": em,
                                "profile_id": prof.id,
                                "tie_breaker": tb,
                                **sim,
                            }
                        )

    overall, by_window, pivot = _compute_rankings_and_summaries(rows)

    write_csv(output_dir / "tie_breaker_results.csv", rows)
    (output_dir / "tie_breaker_results.json").write_text(
        json.dumps(rows, indent=2), encoding="utf-8"
    )
    write_csv(output_dir / "tie_breaker_ranking_summary.csv", overall)
    write_csv(output_dir / "tie_breaker_by_window_summary.csv", by_window)
    write_csv(output_dir / "tie_breaker_by_strategy_pivot.csv", pivot)

    manifest = {
        "batch": "lote_empirico_14_tie_breaker_causal",
        "git_commit_sha": resolve_git_commit_sha(),
        "generated_at_utc": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "bitget_api_calls": 0,
        "cache_source": cache_source_label,
        "holdout_unlocked": False,
        "windows": [
            {"window_id": w.window_id, "label": w.label, "start": w.start_str, "end": w.end_str}
            for w in BATCH13_WINDOWS
        ],
        "tie_breakers": list(TIE_BREAKERS),
        "arms": [a.arm_id for a in BATCH14_ARMS],
        "caveats": list(BATCH14_CAVEATS),
        "counts": {
            "total_simulations": len(rows),
            "overall_summary_rows": len(overall),
            "by_window_summary_rows": len(by_window),
            "pivot_rows": len(pivot),
        },
        "overall_ranking": overall,
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest
