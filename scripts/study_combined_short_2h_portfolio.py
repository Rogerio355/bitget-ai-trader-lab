"""Estudo rápido offline: carteira combinada vs isoladas (C43, C09, S43 | SHORT 2H).

Reaproveita exclusivamente o cache local de 50 moedas (Run 52090848995) sem acessar a rede
e mantendo o holdout final do Lote 7 100% SELADO (untouched=True, unlock_count=0).

Compara na calibração (80%, 2025-07-01..~2026-09-07, 4H_EMA200_CAUSAL, volume_24h):
- Cada scanner isolado (2 slots): C43_SHORT_2R, C09_SHORT_2R, S43_SHORT_ATR2R.
- Carteira combinada livre (2 slots globais compartilhados): C43 + C09 + S43.
- Carteira combinada diversificada por família: máx. 1 Candles (C43/C09) + 1 Oscilador (S43).
- Referência de 3 contas separadas com capital igual (1/3 em cada scanner independente).
- Sobreposição de sinais (mesmo candle+moeda e mesmo candle) e correlação de PnL realizado.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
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
from bitget_lab.indicators import atr
from bitget_lab.metrics import split_dataset_chronologically
from bitget_lab.paper.c43_scanner import PAPER_2H_ARMS_BY_ID
from bitget_lab.research.batch3_altcoins import _collect_symbol_series, _derive_batch3_profiles
from bitget_lab.research.batch4_market_wide import (
    FixedStrategyArm,
    _generate_filtered_signals,
    load_universe_symbols,
)
from bitget_lab.research.batch6_new_templates import SPLIT_CONFIG_60_20_20
from bitget_lab.research.robustness_batch1 import EIGHT_HOURS_MS
from bitget_lab.risk import (
    ContractSpec,
    CostModelConfig,
    compute_initial_stop_price,
    compute_r_target_price,
    size_position,
)

STUDY_ARMS: tuple[str, ...] = ("C43_SHORT_2R", "C09_SHORT_2R", "S43_SHORT_ATR2R")
ARM_FAMILY: dict[str, str] = {
    "C43_SHORT_2R": "CANDLES",
    "C09_SHORT_2R": "CANDLES",
    "S43_SHORT_ATR2R": "OSCILLATOR",
}
_BARS_PER_24H_2H = 12
_DAY_MS = 86_400_000


@dataclass
class _OpenPos:
    arm_id: str
    family: str
    symbol: str
    entry_ts: int
    entry_price: float
    qty: float
    margin_usdt: float
    stop_price: float
    target_price: float | None
    liq_price: float
    entry_fee: float
    risk_usdt: float


def _ms(date_str: str) -> int:
    return int(datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=UTC).timestamp() * 1000)


def _pf(vals: Sequence[float]) -> float | None:
    w = sum(x for x in vals if x > 0.0)
    lo = abs(sum(x for x in vals if x < 0.0))
    return round(w / lo, 4) if lo > 0.0 else None


def _pearson(xs: Sequence[float], ys: Sequence[float]) -> float:
    n = len(xs)
    if n == 0 or n != len(ys):
        return 0.0
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if dx == 0.0 or dy == 0.0:
        return 0.0
    return num / (dx * dy)


def _max_dd_from_curve(equity_curve: Sequence[float]) -> float:
    peak = 0.0
    max_dd = 0.0
    for eq in equity_curve:
        if eq > peak:
            peak = eq
        elif peak > 0.0:
            max_dd = max(max_dd, 100.0 * (peak - eq) / peak)
    return round(max_dd, 2)


def _write_csv(path: Path, rows: Sequence[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fields = list(rows[0].keys())
    with path.open("w", encoding="utf-8", newline="") as fp:
        w = csv.DictWriter(fp, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def _simulate_portfolio(
    *,
    label: str,
    profile: AccountProfile,
    active_arms: Sequence[str],
    arm_priority: dict[str, int],
    family_caps: dict[str, int] | None,
    assets_data: dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]],
    arms_map: dict[str, FixedStrategyArm],
    signals_by_arm_sym: dict[str, dict[str, list[EntrySignal]]],
    atr_by_sym: dict[str, list[float]],
    prefix_qvol_by_sym: dict[str, list[float]],
    bars_by_ts_sym: dict[int, dict[str, OHLCVBar]],
    all_timestamps: Sequence[int],
) -> tuple[dict[str, Any], list[float], dict[int, float]]:
    costs = CostModelConfig()
    slip_bps = costs.slippage_bps + 0.5 * costs.spread_bps

    # Indexa sinais causais por exec_ts com volume_24h causal
    signals_by_ts: dict[int, list[tuple[float, int, str, str, EntrySignal, float]]] = {}
    for arm_id in active_arms:
        prio = arm_priority[arm_id]
        for sym, (_, cal_bars) in sorted(assets_data.items()):
            pq = prefix_qvol_by_sym[sym]
            a14 = atr_by_sym[sym]
            for sig in signals_by_arm_sym[arm_id][sym]:
                sig_i = sig.signal_bar_index
                exec_i = sig_i + 1
                if exec_i >= len(cal_bars):
                    continue
                a_val = a14[sig_i]
                if not math.isfinite(a_val) or a_val <= 0.0:
                    continue
                win_start = max(0, sig_i - _BARS_PER_24H_2H + 1)
                vol_24h = pq[sig_i + 1] - pq[win_start]
                ts = cal_bars[exec_i].timestamp_ms
                signals_by_ts.setdefault(ts, []).append((vol_24h, prio, sym, arm_id, sig, a_val))

    cash = profile.capital_usdt
    peak_eq = cash
    max_dd_pct = 0.0
    open_positions: list[_OpenPos] = []
    closed_pnls: list[float] = []
    closed_r: list[float] = []
    st01_pnls: list[float] = []
    st03_pnls: list[float] = []
    arm_trade_counts: Counter[str] = Counter()
    arm_net_pnl: Counter[str] = Counter()
    rej_counts: Counter[str] = Counter()
    sym_counts: Counter[str] = Counter()
    total_fees = 0.0
    total_slip = 0.0
    liquidations = 0
    orders_attempted = 0
    equity_curve: list[float] = []
    daily_pnl: dict[int, float] = {}

    for ts in all_timestamps:
        bar_map = bars_by_ts_sym.get(ts, {})
        day_key = ts // _DAY_MS
        bar_pnl_sum = 0.0

        # 1. Saídas (liquidação -> stop -> alvo, regra conservadora stop primeiro)
        still_open: list[_OpenPos] = []
        for pos in open_positions:
            bar = bar_map.get(pos.symbol)
            if bar is None:
                still_open.append(pos)
                continue
            contract = assets_data[pos.symbol][0]
            m_high = bar.mark_high if bar.mark_high is not None else bar.high
            hit_liq = m_high >= pos.liq_price
            hit_stop = bar.high >= pos.stop_price
            hit_tp = pos.target_price is not None and bar.low <= pos.target_price

            exit_raw: float | None = None
            if hit_liq:
                exit_raw = pos.liq_price
                liquidations += 1
            elif hit_stop:
                exit_raw = pos.stop_price
            elif hit_tp and pos.target_price is not None:
                exit_raw = pos.target_price

            if exit_raw is None:
                still_open.append(pos)
                continue

            exit_px = exit_raw * (1.0 + slip_bps / 10_000.0)
            gross = (pos.entry_price - exit_px) * pos.qty
            exit_fee = abs(exit_px * pos.qty) * contract.taker_fee_rate
            total_slip += abs(exit_raw - exit_px) * pos.qty
            total_fees += pos.entry_fee + exit_fee
            net_pnl = gross - pos.entry_fee - exit_fee

            cash += pos.margin_usdt + net_pnl
            bar_pnl_sum += net_pnl
            closed_pnls.append(net_pnl)
            closed_r.append((net_pnl / pos.risk_usdt) if pos.risk_usdt > 0.0 else 0.0)
            arm_trade_counts[pos.arm_id] += 1
            arm_net_pnl[pos.arm_id] += net_pnl
            sym_counts[pos.symbol] += 1

            ref_px = 0.5 * (pos.entry_price + exit_px)
            first_f = ((pos.entry_ts + EIGHT_HOURS_MS - 1) // EIGHT_HOURS_MS) * EIGHT_HOURS_MS
            ev_cnt = (1 + (ts - 1 - first_f) // EIGHT_HOURS_MS) if ts > first_f else 0
            st01_pnls.append(net_pnl - ev_cnt * pos.qty * ref_px * 0.0001)
            st03_pnls.append(net_pnl - ev_cnt * pos.qty * ref_px * 0.0003)

        open_positions = still_open
        if bar_pnl_sum != 0.0:
            daily_pnl[day_key] = daily_pnl.get(day_key, 0.0) + bar_pnl_sum

        # 2. Novas entradas ordenadas causalmente por (-volume_24h, arm_priority, symbol)
        open_syms = {p.symbol for p in open_positions}
        fam_open: Counter[str] = Counter(p.family for p in open_positions)
        candidates = sorted(signals_by_ts.get(ts, ()), key=lambda x: (-x[0], x[1], x[2]))

        for _vol, _prio, sym, arm_id, sig, atr_val in candidates:
            bar = bar_map.get(sym)
            if bar is None:
                continue
            orders_attempted += 1
            if len(open_positions) >= profile.max_simultaneous_positions:
                rej_counts["MAX_POSITIONS_REACHED"] += 1
                continue
            fam = ARM_FAMILY[arm_id]
            if family_caps is not None and fam_open[fam] >= family_caps.get(fam, 99):
                rej_counts["FAMILY_CAP_REACHED"] += 1
                continue
            if sym in open_syms:
                rej_counts["ALREADY_OPEN_SYMBOL"] += 1
                continue

            arm = arms_map[arm_id]
            contract = assets_data[sym][0]
            raw_entry = bar.open
            if sig.order_type == "STOP" and sig.trigger_price is not None:
                if bar.low > sig.trigger_price:
                    continue
                raw_entry = min(bar.open, sig.trigger_price)

            entry_px = raw_entry * (1.0 - slip_bps / 10_000.0)
            try:
                stop_px = compute_initial_stop_price(
                    side="SHORT",
                    entry_price=entry_px,
                    tick_size=contract.tick_size,
                    stop_config=arm.stop_config,
                    atr_value=atr_val,
                )
                target_px = compute_r_target_price(
                    side="SHORT",
                    entry_price=entry_px,
                    initial_stop_price=stop_px,
                    r_multiple=arm.exit_config.target_r_multiple,
                    tick_size=contract.tick_size,
                )
            except ValueError:
                rej_counts["INVALID_STOP_LEVEL"] += 1
                continue

            cur_eq = cash + sum(p.margin_usdt for p in open_positions)
            open_risk = sum(p.risk_usdt for p in open_positions)
            sizing = size_position(
                side="SHORT",
                entry_price=entry_px,
                stop_price=stop_px,
                equity_usdt=cur_eq,
                available_margin_usdt=cash,
                open_positions_count=len(open_positions),
                current_open_risk_usdt=open_risk,
                profile=profile,
                contract=contract,
                cost_config=costs,
                entry_is_maker=False,
            )
            if not sizing.approved:
                rej_counts[sizing.rejection_reason or "REJECTED"] += 1
                continue

            entry_fee = abs(entry_px * sizing.qty) * contract.taker_fee_rate
            total_slip += abs(entry_px - raw_entry) * sizing.qty
            cash -= sizing.required_margin_usdt
            open_positions.append(
                _OpenPos(
                    arm_id=arm_id,
                    family=fam,
                    symbol=sym,
                    entry_ts=ts,
                    entry_price=entry_px,
                    qty=sizing.qty,
                    margin_usdt=sizing.required_margin_usdt,
                    stop_price=stop_px,
                    target_price=target_px,
                    liq_price=sizing.liquidation_price,
                    entry_fee=entry_fee,
                    risk_usdt=sizing.estimated_risk_usdt,
                )
            )
            open_syms.add(sym)
            fam_open[fam] += 1

        eq_now = cash + sum(p.margin_usdt for p in open_positions)
        equity_curve.append(eq_now)
        if eq_now > peak_eq:
            peak_eq = eq_now
        elif peak_eq > 0.0:
            max_dd_pct = max(max_dd_pct, 100.0 * (peak_eq - eq_now) / peak_eq)

    n = len(closed_pnls)
    net_usdt = sum(closed_pnls)
    wr = (100.0 * sum(1 for x in closed_pnls if x > 0) / n) if n else 0.0
    exp_r = (sum(closed_r) / n) if n else 0.0
    row = {
        "profile_id": profile.id,
        "mode": label,
        "capital_usdt": profile.capital_usdt,
        "orders_attempted": orders_attempted,
        "trades_closed": n,
        "unique_symbols": len(sym_counts),
        "trades_c43": arm_trade_counts.get("C43_SHORT_2R", 0),
        "trades_c09": arm_trade_counts.get("C09_SHORT_2R", 0),
        "trades_s43": arm_trade_counts.get("S43_SHORT_ATR2R", 0),
        "pnl_c43_usdt": round(arm_net_pnl.get("C43_SHORT_2R", 0.0), 4),
        "pnl_c09_usdt": round(arm_net_pnl.get("C09_SHORT_2R", 0.0), 4),
        "pnl_s43_usdt": round(arm_net_pnl.get("S43_SHORT_ATR2R", 0.0), 4),
        "net_return_usdt": round(net_usdt, 4),
        "net_return_pct": round(100.0 * net_usdt / profile.capital_usdt, 2),
        "profit_factor": _pf(closed_pnls),
        "expectancy_r": round(exp_r, 4),
        "win_rate_pct": round(wr, 2),
        "max_drawdown_pct": round(max_dd_pct, 2),
        "liquidations": liquidations,
        "fees_usdt": round(total_fees, 4),
        "slippage_usdt": round(total_slip, 4),
        "stress_001_net_usdt": round(sum(st01_pnls), 4),
        "stress_001_pf": _pf(st01_pnls),
        "stress_003_net_usdt": round(sum(st03_pnls), 4),
        "stress_003_pf": _pf(st03_pnls),
        "rej_maxP": rej_counts.get("MAX_POSITIONS_REACHED", 0),
        "rej_family_cap": rej_counts.get("FAMILY_CAP_REACHED", 0),
        "rej_already_open": rej_counts.get("ALREADY_OPEN_SYMBOL", 0),
        "rej_minQ": rej_counts.get("BELOW_MIN_QTY", 0),
        "rej_minN": rej_counts.get("BELOW_MIN_NOTIONAL", 0),
        "rej_liqS": rej_counts.get("STOP_BEYOND_LIQUIDATION", 0),
    }
    return row, equity_curve, daily_pnl


def main() -> None:
    assert LIVE_TRADING_ENABLED is False, "LIVE_TRADING_ENABLED must remain False."
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache-dir", required=True)
    ap.add_argument("--output-dir", default="reports/estudo_carteira_combinada_c43_c09_s43")
    ap.add_argument(
        "--universe-csv", default="reports/lote_empirico_4_probe/eligible_universe_18m.csv"
    )
    ap.add_argument("--start", default="2025-07-01")
    ap.add_argument("--end", default="2026-12-25")
    args = ap.parse_args()

    cache = MarketDataCache(args.cache_dir)

    def _no_network(url: str, _params: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError(f"Offline cache-only study attempted network call: {url}")

    api = BitgetPublicClient(http_get=_no_network, cache=cache, request_interval_seconds=0.0)
    symbols = load_universe_symbols(args.universe_csv)
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    cfg = load_lab_config()
    p20, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))

    start_ms, end_ms = _ms(args.start), _ms(args.end)
    assets_data: dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]] = {}
    signals_by_arm_sym: dict[str, dict[str, list[EntrySignal]]] = {a: {} for a in STUDY_ARMS}
    atr_by_sym: dict[str, list[float]] = {}
    prefix_qvol_by_sym: dict[str, list[float]] = {}
    bars_by_ts_sym: dict[int, dict[str, OHLCVBar]] = {}
    all_ts_set: set[int] = set()

    for sym in symbols:
        if sym not in contracts:
            continue
        series, _ = _collect_symbol_series(
            client=api, symbol=sym, start_ms=start_ms, end_ms=end_ms, timeframes=("1H", "2H")
        )
        sp = split_dataset_chronologically(series["2H"], config=SPLIT_CONFIG_60_20_20)
        if not sp.holdout_is_untouched or sp.holdout_unlock_count != 0:
            raise RuntimeError(f"Holdout seal broken for {sym} 2H!")
        cb = sp.calibration_bars
        cut = cb[-1].close_timestamp_ms
        macro_4h = tuple(b for b in series["4H"] if b.close_timestamp_ms <= cut)
        assets_data[sym] = (contracts[sym], cb)
        atr_by_sym[sym] = atr([b.high for b in cb], [b.low for b in cb], [b.close for b in cb], 14)

        pq = [0.0] * (len(cb) + 1)
        for i_b, b in enumerate(cb):
            all_ts_set.add(b.timestamp_ms)
            bars_by_ts_sym.setdefault(b.timestamp_ms, {})[sym] = b
            pq[i_b + 1] = pq[i_b] + max(0.0, b.volume * b.close)
        prefix_qvol_by_sym[sym] = pq

        for arm_id in STUDY_ARMS:
            entries, _ = _generate_filtered_signals(PAPER_2H_ARMS_BY_ID[arm_id], cb, macro_4h)
            signals_by_arm_sym[arm_id][sym] = entries

    all_timestamps = sorted(all_ts_set)
    all_days = sorted({ts // _DAY_MS for ts in all_timestamps})

    # 1. Análise de sobreposição exata de sinais (exec_ts, symbol) e co-ativação por candle
    sig_pairs: dict[str, set[tuple[int, str]]] = {a: set() for a in STUDY_ARMS}
    sig_bars: dict[str, set[int]] = {a: set() for a in STUDY_ARMS}
    for arm_id in STUDY_ARMS:
        for sym, (_, cb) in assets_data.items():
            for sig in signals_by_arm_sym[arm_id][sym]:
                exec_i = sig.signal_bar_index + 1
                if exec_i < len(cb):
                    ts = cb[exec_i].timestamp_ms
                    sig_pairs[arm_id].add((ts, sym))
                    sig_bars[arm_id].add(ts)

    overlap_rows: list[dict[str, Any]] = []
    for i, a in enumerate(STUDY_ARMS):
        for b in STUDY_ARMS[i + 1 :]:
            pa, pb = sig_pairs[a], sig_pairs[b]
            inter_p = len(pa & pb)
            union_p = len(pa | pb) or 1
            ba, bb = sig_bars[a], sig_bars[b]
            inter_b = len(ba & bb)
            union_b = len(ba | bb) or 1
            overlap_rows.append(
                {
                    "arm_a": a,
                    "arm_b": b,
                    "signals_a": len(pa),
                    "signals_b": len(pb),
                    "exact_ts_sym_overlap": inter_p,
                    "pct_a_covered_by_b": round(100.0 * inter_p / max(1, len(pa)), 2),
                    "pct_b_covered_by_a": round(100.0 * inter_p / max(1, len(pb)), 2),
                    "jaccard_ts_sym_pct": round(100.0 * inter_p / union_p, 2),
                    "active_bars_a": len(ba),
                    "active_bars_b": len(bb),
                    "same_bar_overlap": inter_b,
                    "jaccard_bar_pct": round(100.0 * inter_b / union_b, 2),
                }
            )

    # 2. Simulações isoladas, combinada livre (2 prioridades) e combinada diversificada (1C + 1O)
    prio_s43_first = {"S43_SHORT_ATR2R": 0, "C09_SHORT_2R": 1, "C43_SHORT_2R": 2}
    prio_c43_first = {"C43_SHORT_2R": 0, "C09_SHORT_2R": 1, "S43_SHORT_ATR2R": 2}
    configs = [
        ("isolated_C43_SHORT_2R", ("C43_SHORT_2R",), prio_c43_first, None),
        ("isolated_C09_SHORT_2R", ("C09_SHORT_2R",), prio_c43_first, None),
        ("isolated_S43_SHORT_ATR2R", ("S43_SHORT_ATR2R",), prio_c43_first, None),
        ("combined_free_2slots_prio_S43", STUDY_ARMS, prio_s43_first, None),
        ("combined_free_2slots_prio_C43", STUDY_ARMS, prio_c43_first, None),
        (
            "combined_diversified_1C_1O_prio_S43",
            STUDY_ARMS,
            prio_s43_first,
            {"CANDLES": 1, "OSCILLATOR": 1},
        ),
        (
            "combined_diversified_1C_1O_prio_C43",
            STUDY_ARMS,
            prio_c43_first,
            {"CANDLES": 1, "OSCILLATOR": 1},
        ),
    ]

    summary_rows: list[dict[str, Any]] = []
    corr_rows: list[dict[str, Any]] = []
    for prof in (p20, p50):
        iso_curves: dict[str, list[float]] = {}
        iso_daily: dict[str, dict[int, float]] = {}
        iso_rows: dict[str, dict[str, Any]] = {}
        for label, arms, prio, fcaps in configs:
            row, curve, dpnl = _simulate_portfolio(
                label=label,
                profile=prof,
                active_arms=arms,
                arm_priority=prio,
                family_caps=fcaps,
                assets_data=assets_data,
                arms_map=PAPER_2H_ARMS_BY_ID,
                signals_by_arm_sym=signals_by_arm_sym,
                atr_by_sym=atr_by_sym,
                prefix_qvol_by_sym=prefix_qvol_by_sym,
                bars_by_ts_sym=bars_by_ts_sym,
                all_timestamps=all_timestamps,
            )
            summary_rows.append(row)
            if label.startswith("isolated_"):
                aid = label.removeprefix("isolated_")
                iso_curves[aid] = curve
                iso_daily[aid] = dpnl
                iso_rows[aid] = row

        # Referência teórica: 3 contas independentes com 1/3 do capital em cada scanner
        eq_basket = [
            sum(iso_curves[a][idx] for a in STUDY_ARMS) / 3.0 for idx in range(len(all_timestamps))
        ]
        net_basket = eq_basket[-1] - prof.capital_usdt
        s01_basket = sum(iso_rows[a]["stress_001_net_usdt"] for a in STUDY_ARMS) / 3.0
        s03_basket = sum(iso_rows[a]["stress_003_net_usdt"] for a in STUDY_ARMS) / 3.0
        summary_rows.append(
            {
                "profile_id": prof.id,
                "mode": "separate_3_equal_capital_basket",
                "capital_usdt": prof.capital_usdt,
                "orders_attempted": sum(iso_rows[a]["orders_attempted"] for a in STUDY_ARMS),
                "trades_closed": sum(iso_rows[a]["trades_closed"] for a in STUDY_ARMS),
                "unique_symbols": None,
                "trades_c43": iso_rows["C43_SHORT_2R"]["trades_closed"],
                "trades_c09": iso_rows["C09_SHORT_2R"]["trades_closed"],
                "trades_s43": iso_rows["S43_SHORT_ATR2R"]["trades_closed"],
                "pnl_c43_usdt": round(iso_rows["C43_SHORT_2R"]["net_return_usdt"] / 3.0, 4),
                "pnl_c09_usdt": round(iso_rows["C09_SHORT_2R"]["net_return_usdt"] / 3.0, 4),
                "pnl_s43_usdt": round(iso_rows["S43_SHORT_ATR2R"]["net_return_usdt"] / 3.0, 4),
                "net_return_usdt": round(net_basket, 4),
                "net_return_pct": round(100.0 * net_basket / prof.capital_usdt, 2),
                "profit_factor": None,
                "expectancy_r": round(
                    sum(iso_rows[a]["expectancy_r"] for a in STUDY_ARMS) / 3.0, 4
                ),
                "win_rate_pct": round(
                    sum(iso_rows[a]["win_rate_pct"] for a in STUDY_ARMS) / 3.0, 2
                ),
                "max_drawdown_pct": _max_dd_from_curve(eq_basket),
                "liquidations": sum(iso_rows[a]["liquidations"] for a in STUDY_ARMS),
                "fees_usdt": round(sum(iso_rows[a]["fees_usdt"] for a in STUDY_ARMS) / 3.0, 4),
                "slippage_usdt": round(
                    sum(iso_rows[a]["slippage_usdt"] for a in STUDY_ARMS) / 3.0, 4
                ),
                "stress_001_net_usdt": round(s01_basket, 4),
                "stress_001_pf": None,
                "stress_003_net_usdt": round(s03_basket, 4),
                "stress_003_pf": None,
                "rej_maxP": sum(iso_rows[a]["rej_maxP"] for a in STUDY_ARMS),
                "rej_family_cap": 0,
                "rej_already_open": sum(iso_rows[a]["rej_already_open"] for a in STUDY_ARMS),
                "rej_minQ": sum(iso_rows[a]["rej_minQ"] for a in STUDY_ARMS),
                "rej_minN": sum(iso_rows[a]["rej_minN"] for a in STUDY_ARMS),
                "rej_liqS": sum(iso_rows[a]["rej_liqS"] for a in STUDY_ARMS),
            }
        )

        # Correlação diária de PnL realizado entre as 3 carteiras isoladas
        for i, a in enumerate(STUDY_ARMS):
            for b in STUDY_ARMS[i + 1 :]:
                xa = [iso_daily[a].get(d, 0.0) for d in all_days]
                xb = [iso_daily[b].get(d, 0.0) for d in all_days]
                corr_rows.append(
                    {
                        "profile_id": prof.id,
                        "arm_a": a,
                        "arm_b": b,
                        "days_observed": len(all_days),
                        "daily_pnl_pearson": round(_pearson(xa, xb), 4),
                    }
                )

    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in (
        ("portfolio_comparison", summary_rows),
        ("signal_overlap", overlap_rows),
        ("daily_pnl_correlation", corr_rows),
    ):
        _write_csv(out / f"{name}.csv", rows)
        (out / f"{name}.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")

    manifest = {
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "holdout_final_unlocked": False,
        "holdout_unlock_count": 0,
        "source_cache_run_id": 52090848995,
        "calibration_window_utc": {
            "start": "2025-07-01T00:00:00Z",
            "end_approx": "2026-09-07T14:00:00Z",
        },
        "symbols_count": len(assets_data),
        "arms": list(STUDY_ARMS),
        "timeframe": "2H",
        "macro_regime_filter": "4H_EMA200_CAUSAL",
        "tie_breaker": "volume_24h",
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
    )
    print("STUDY_DONE", json.dumps(manifest))


if __name__ == "__main__":
    main()
