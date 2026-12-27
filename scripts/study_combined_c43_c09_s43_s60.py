"""Estudo rápido offline: adição/substituição de S60_SHORT_ATR2R na carteira COMBINED 1C+1O.

Reaproveita exclusivamente o cache local de 50 moedas (Run 52090848995) sem acessar a rede
e mantendo o holdout final do Lote 7 100% SELADO (untouched=True, unlock_count=0).

Compara na calibração (80%, 2025-07-01..~2026-09-07, 4H_EMA200_CAUSAL, volume_24h):
- baseline_1C_1O: 1 CANDLES (C43 > C09) + 1 OSCILLATOR (S43)
- 1C_1NC_prio_S60: 1 CANDLES (C43 > C09) + 1 NON_CANDLE (S60 > S43)
- 1C_1NC_prio_S43: 1 CANDLES (C43 > C09) + 1 NON_CANDLE (S43 > S60)
- 1C_1S60: 1 CANDLES (C43 > C09) + 1 ICHIMOKU (S60) — substituindo S43
- isolated_S60 (e isoladas C43, C09, S43 para correlação diária de PnL e sobreposição)
"""

from __future__ import annotations

import argparse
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
from bitget_lab.research.batch8_short_2h import BATCH8_STRATEGIES
from bitget_lab.research.robustness_batch1 import EIGHT_HOURS_MS
from bitget_lab.risk import (
    ContractSpec,
    CostModelConfig,
    compute_initial_stop_price,
    compute_r_target_price,
    size_position,
)

# Import pure helpers from existing study script
from scripts.study_combined_short_2h_portfolio import _pearson, _pf, _write_csv

STUDY_ARMS: tuple[str, ...] = (
    "C43_SHORT_2R",
    "C09_SHORT_2R",
    "S43_SHORT_ATR2R",
    "S60_SHORT_ATR2R",
)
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


def _simulate_mode(
    *,
    label: str,
    profile: AccountProfile,
    active_arms: Sequence[str],
    arm_priority: dict[str, int],
    arm_family: dict[str, str],
    family_caps: dict[str, int] | None,
    assets_data: dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]],
    arms_map: dict[str, FixedStrategyArm],
    signals_by_arm_sym: dict[str, dict[str, list[EntrySignal]]],
    atr_by_sym: dict[str, list[float]],
    prefix_qvol_by_sym: dict[str, list[float]],
    bars_by_ts_sym: dict[int, dict[str, OHLCVBar]],
    all_timestamps: Sequence[int],
) -> tuple[dict[str, Any], dict[int, float]]:
    costs = CostModelConfig()
    slip_bps = costs.slippage_bps + 0.5 * costs.spread_bps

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
    daily_pnl: dict[int, float] = {}

    for ts in all_timestamps:
        bar_map = bars_by_ts_sym.get(ts, {})
        day_key = ts // _DAY_MS
        bar_pnl_sum = 0.0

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
            fam = arm_family[arm_id]
            if family_caps is not None and fam_open[fam] >= family_caps.get(fam, 99):
                rej_counts["FAMILY_CAP_REACHED"] += 1
                continue
            if sym in open_syms:
                rej_counts["SYMBOL_ALREADY_OPEN"] += 1
                continue

            contract = assets_data[sym][0]
            arm = arms_map[arm_id]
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
                tp_px = compute_r_target_price(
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
                    target_price=tp_px,
                    liq_price=sizing.liquidation_price,
                    entry_fee=entry_fee,
                    risk_usdt=sizing.estimated_risk_usdt,
                )
            )
            open_syms.add(sym)
            fam_open[fam] += 1

        mtm = cash
        for pos in open_positions:
            bar = bar_map.get(pos.symbol)
            unr = (pos.entry_price - bar.close) * pos.qty if bar is not None else 0.0
            mtm += pos.margin_usdt + unr
        if mtm > peak_eq:
            peak_eq = mtm
        elif peak_eq > 0.0:
            max_dd_pct = max(max_dd_pct, 100.0 * (peak_eq - mtm) / peak_eq)

    # Fecha posições residuais no fim da calibração
    last_bars = bars_by_ts_sym.get(all_timestamps[-1], {}) if all_timestamps else {}
    for pos in open_positions:
        bar = last_bars.get(pos.symbol)
        if bar is None:
            cash += pos.margin_usdt
            continue
        contract = assets_data[pos.symbol][0]
        exit_px = bar.close * (1.0 + slip_bps / 10_000.0)
        gross = (pos.entry_price - exit_px) * pos.qty
        exit_fee = abs(exit_px * pos.qty) * contract.taker_fee_rate
        net_pnl = gross - pos.entry_fee - exit_fee
        cash += pos.margin_usdt + net_pnl
        closed_pnls.append(net_pnl)
        closed_r.append((net_pnl / pos.risk_usdt) if pos.risk_usdt > 0.0 else 0.0)
        arm_trade_counts[pos.arm_id] += 1
        arm_net_pnl[pos.arm_id] += net_pnl
        sym_counts[pos.symbol] += 1
        st01_pnls.append(net_pnl)
        st03_pnls.append(net_pnl)

    net_usdt = cash - profile.capital_usdt
    trades = len(closed_pnls)
    wins = sum(1 for x in closed_pnls if x > 0.0)
    row = {
        "profile_id": profile.id,
        "mode": label,
        "capital_usdt": profile.capital_usdt,
        "orders_attempted": orders_attempted,
        "trades_closed": trades,
        "unique_symbols": len(sym_counts),
        "trades_c43": arm_trade_counts["C43_SHORT_2R"],
        "trades_c09": arm_trade_counts["C09_SHORT_2R"],
        "trades_s43": arm_trade_counts["S43_SHORT_ATR2R"],
        "trades_s60": arm_trade_counts["S60_SHORT_ATR2R"],
        "pnl_c43_usdt": round(arm_net_pnl["C43_SHORT_2R"], 4),
        "pnl_c09_usdt": round(arm_net_pnl["C09_SHORT_2R"], 4),
        "pnl_s43_usdt": round(arm_net_pnl["S43_SHORT_ATR2R"], 4),
        "pnl_s60_usdt": round(arm_net_pnl["S60_SHORT_ATR2R"], 4),
        "net_return_usdt": round(net_usdt, 4),
        "net_return_pct": round(100.0 * net_usdt / profile.capital_usdt, 2),
        "profit_factor": _pf(closed_pnls),
        "expectancy_r": round(sum(closed_r) / trades, 4) if trades else 0.0,
        "win_rate_pct": round(100.0 * wins / trades, 2) if trades else 0.0,
        "max_drawdown_pct": round(max_dd_pct, 2),
        "liquidations": liquidations,
        "fees_usdt": round(total_fees, 4),
        "slippage_usdt": round(total_slip, 4),
        "stress_001_net_usdt": round(sum(st01_pnls), 4),
        "stress_001_pf": _pf(st01_pnls),
        "stress_003_net_usdt": round(sum(st03_pnls), 4),
        "stress_003_pf": _pf(st03_pnls),
        "rej_maxP": rej_counts["MAX_POSITIONS_REACHED"],
        "rej_family_cap": rej_counts["FAMILY_CAP_REACHED"],
        "rej_already_open": rej_counts["SYMBOL_ALREADY_OPEN"],
        "rej_minQ": rej_counts["BELOW_MIN_QTY"],
        "rej_minN": rej_counts["BELOW_MIN_NOTIONAL"],
        "rej_liqS": rej_counts["STOP_BEYOND_LIQUIDATION"],
    }
    return row, daily_pnl


def main() -> None:
    assert LIVE_TRADING_ENABLED is False, "Live trading must remain permanently disabled."
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--cache-dir",
        default="/home/antigravity/.gemini/jetski/brain/v1/default/"
        "jetski_remote_agents_3p_devbox/a2b7371d-3bd7-43fa-bfa9-3b551221672b/"
        "scratch/merged_cache",
    )
    ap.add_argument(
        "--universe-csv", default="reports/lote_empirico_4_probe/eligible_universe_18m.csv"
    )
    ap.add_argument("--output-dir", default="reports/estudo_carteira_c43_c09_s43_s60")
    ap.add_argument("--start", default="2025-07-01")
    ap.add_argument("--end", default="2026-12-25")
    args = ap.parse_args()

    cache = MarketDataCache(args.cache_dir)
    client = BitgetPublicClient(cache=cache)
    symbols = load_universe_symbols(args.universe_csv)
    contracts = {c.symbol.upper(): c for c in client.fetch_contracts(use_cache=True)}
    arms_map = dict(PAPER_2H_ARMS_BY_ID)
    b8_map = {a.arm_id: a for a in BATCH8_STRATEGIES}
    arms_map["S60_SHORT_ATR2R"] = b8_map["S60_SHORT_ATR2R"]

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
            client=client,
            symbol=sym,
            start_ms=start_ms,
            end_ms=end_ms,
            timeframes=("2H",),
        )
        sp = split_dataset_chronologically(series["2H"], config=SPLIT_CONFIG_60_20_20)
        if not sp.holdout_is_untouched or sp.holdout_unlock_count != 0:
            raise RuntimeError(f"Holdout seal violated for {sym}")
        cb = sp.calibration_bars
        cut = cb[-1].close_timestamp_ms
        macro_4h = tuple(b for b in series["4H"] if b.close_timestamp_ms <= cut)
        assets_data[sym] = (contracts[sym], cb)
        atr_by_sym[sym] = atr(
            [b.high for b in cb], [b.low for b in cb], [b.close for b in cb], 14
        )
        pq = [0.0]
        for b in cb:
            pq.append(pq[-1] + max(0.0, b.volume * b.close))
            bars_by_ts_sym.setdefault(b.timestamp_ms, {})[sym] = b
            all_ts_set.add(b.timestamp_ms)
        prefix_qvol_by_sym[sym] = pq
        for aid in STUDY_ARMS:
            entries, _ = _generate_filtered_signals(arms_map[aid], cb, macro_4h)
            signals_by_arm_sym[aid][sym] = entries

    all_timestamps = sorted(all_ts_set)
    all_days = sorted({ts // _DAY_MS for ts in all_timestamps})

    # Sobreposição de sinais (mesmo candle+moeda)
    pair_sets: dict[str, set[tuple[int, str]]] = {}
    for aid in STUDY_ARMS:
        s: set[tuple[int, str]] = set()
        for sym, (_, cb) in assets_data.items():
            for sig in signals_by_arm_sym[aid][sym]:
                if sig.signal_bar_index + 1 < len(cb):
                    s.add((cb[sig.signal_bar_index + 1].timestamp_ms, sym))
        pair_sets[aid] = s

    overlap_rows: list[dict[str, Any]] = []
    for i, a in enumerate(STUDY_ARMS):
        for b in STUDY_ARMS[i + 1 :]:
            sa, sb = pair_sets[a], pair_sets[b]
            inter = len(sa & sb)
            union = len(sa | sb)
            overlap_rows.append(
                {
                    "arm_a": a,
                    "arm_b": b,
                    "signals_a": len(sa),
                    "signals_b": len(sb),
                    "shared_bar_symbol": inter,
                    "jaccard_pct": round(100.0 * inter / max(1, union), 2),
                    "overlap_of_smaller_pct": round(
                        100.0 * inter / max(1, min(len(sa), len(sb))), 2
                    ),
                }
            )

    prof_ref = load_lab_config().get_profile("reference_baseline")
    p20, p50 = _derive_batch3_profiles(prof_ref)

    fam_baseline = {
        "C43_SHORT_2R": "CANDLES",
        "C09_SHORT_2R": "CANDLES",
        "S43_SHORT_ATR2R": "OSCILLATOR",
    }
    fam_nc = {
        "C43_SHORT_2R": "CANDLES",
        "C09_SHORT_2R": "CANDLES",
        "S43_SHORT_ATR2R": "NON_CANDLE",
        "S60_SHORT_ATR2R": "NON_CANDLE",
    }
    fam_s60 = {
        "C43_SHORT_2R": "CANDLES",
        "C09_SHORT_2R": "CANDLES",
        "S60_SHORT_ATR2R": "ICHIMOKU",
    }

    modes = (
        (
            "baseline_1C_1O",
            ("C43_SHORT_2R", "C09_SHORT_2R", "S43_SHORT_ATR2R"),
            {"C43_SHORT_2R": 0, "C09_SHORT_2R": 1, "S43_SHORT_ATR2R": 2},
            fam_baseline,
            {"CANDLES": 1, "OSCILLATOR": 1},
        ),
        (
            "1C_1NC_prio_S60",
            STUDY_ARMS,
            {"C43_SHORT_2R": 0, "C09_SHORT_2R": 1, "S60_SHORT_ATR2R": 2, "S43_SHORT_ATR2R": 3},
            fam_nc,
            {"CANDLES": 1, "NON_CANDLE": 1},
        ),
        (
            "1C_1NC_prio_S43",
            STUDY_ARMS,
            {"C43_SHORT_2R": 0, "C09_SHORT_2R": 1, "S43_SHORT_ATR2R": 2, "S60_SHORT_ATR2R": 3},
            fam_nc,
            {"CANDLES": 1, "NON_CANDLE": 1},
        ),
        (
            "1C_1S60_replace_S43",
            ("C43_SHORT_2R", "C09_SHORT_2R", "S60_SHORT_ATR2R"),
            {"C43_SHORT_2R": 0, "C09_SHORT_2R": 1, "S60_SHORT_ATR2R": 2},
            fam_s60,
            {"CANDLES": 1, "ICHIMOKU": 1},
        ),
        (
            "isolated_S60",
            ("S60_SHORT_ATR2R",),
            {"S60_SHORT_ATR2R": 0},
            {"S60_SHORT_ATR2R": "ICHIMOKU"},
            None,
        ),
        (
            "isolated_S43",
            ("S43_SHORT_ATR2R",),
            {"S43_SHORT_ATR2R": 0},
            {"S43_SHORT_ATR2R": "OSCILLATOR"},
            None,
        ),
        (
            "isolated_C43",
            ("C43_SHORT_2R",),
            {"C43_SHORT_2R": 0},
            {"C43_SHORT_2R": "CANDLES"},
            None,
        ),
        (
            "isolated_C09",
            ("C09_SHORT_2R",),
            {"C09_SHORT_2R": 0},
            {"C09_SHORT_2R": "CANDLES"},
            None,
        ),
    )

    summary_rows: list[dict[str, Any]] = []
    corr_rows: list[dict[str, Any]] = []

    for prof in (p20, p50):
        iso_daily: dict[str, dict[int, float]] = {}
        for label, active, prio, fmap, fcaps in modes:
            row, dpnl = _simulate_mode(
                label=label,
                profile=prof,
                active_arms=active,
                arm_priority=prio,
                arm_family=fmap,
                family_caps=fcaps,
                assets_data=assets_data,
                arms_map=arms_map,
                signals_by_arm_sym=signals_by_arm_sym,
                atr_by_sym=atr_by_sym,
                prefix_qvol_by_sym=prefix_qvol_by_sym,
                bars_by_ts_sym=bars_by_ts_sym,
                all_timestamps=all_timestamps,
            )
            summary_rows.append(row)
            if label.startswith("isolated_"):
                iso_daily[label.removeprefix("isolated_")] = dpnl

        for i, a in enumerate(("S60", "C43", "C09", "S43")):
            for b in ("S60", "C43", "C09", "S43")[i + 1 :]:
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
