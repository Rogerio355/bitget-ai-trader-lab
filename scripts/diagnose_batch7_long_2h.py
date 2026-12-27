"""Diagnóstico rápido na calibração (80%, holdout SELADO) dos 3 braços LONG 2H do Lote 7.

Reaproveita o cache de candles/contratos do Lote 7 (Run 52090848995) sem chamar a API da Bitget
e SEM desbloquear o holdout final (holdout_is_untouched == True, holdout_unlock_count == 0).

Compara sobre os mesmos sinais (C20_LONG_2R, S29_LONG_ATR2R, C40_LONG_2R em 2H):
- Desempate causal na carteira de 2 slots: `volume_24h` vs `low_atr_pct` (menor ATR/close)
  (mais `atr_pct` como referência simétrica).
- Execução: `taker_taker` (0,06%/0,06%, 3 bps/perna) vs `maker_taker` (0,02% entrada 0 bps /
  0,06% saída 3 bps), nos perfis `reference_20_5x` e `reference_50_5x`.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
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
from bitget_lab.indicators import atr
from bitget_lab.metrics import split_dataset_chronologically
from bitget_lab.research.batch3_altcoins import _collect_symbol_series, _derive_batch3_profiles
from bitget_lab.research.batch4_market_wide import (
    FixedStrategyArm,
    _generate_filtered_signals,
    load_universe_symbols,
)
from bitget_lab.research.batch6_new_templates import SPLIT_CONFIG_60_20_20
from bitget_lab.research.batch7_long_templates import BATCH7_STRATEGIES
from bitget_lab.research.robustness_batch1 import EIGHT_HOURS_MS
from bitget_lab.risk import (
    ContractSpec,
    CostModelConfig,
    compute_initial_stop_price,
    compute_r_target_price,
    size_position,
)

DiagTieBreaker = Literal["volume_24h", "low_atr_pct", "high_atr_pct"]
DiagExecMode = Literal["taker_taker", "maker_taker"]
TARGET_ARMS: tuple[str, ...] = ("C20_LONG_2R", "S29_LONG_ATR2R", "C40_LONG_2R")
_BARS_PER_24H_2H = 12


@dataclass
class _OpenPos:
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
    w = sum(x for x in vals if x > 0)
    lo = abs(sum(x for x in vals if x < 0))
    return round(w / lo, 4) if lo > 0 else None


def _simulate_diag_portfolio(
    *,
    arm: FixedStrategyArm,
    profile: AccountProfile,
    assets_data: dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...], tuple[OHLCVBar, ...]]],
    tie_breaker: DiagTieBreaker,
    exec_mode: DiagExecMode,
    precomputed_signals: dict[str, list[EntrySignal]],
    precomputed_atr14: dict[str, list[float]],
) -> dict[str, Any]:
    is_maker_entry = exec_mode == "maker_taker"
    base_costs = CostModelConfig()
    default_slip = base_costs.slippage_bps + 0.5 * base_costs.spread_bps
    entry_slip_bps = 0.0 if is_maker_entry else default_slip
    exit_slip_bps = default_slip

    bars_by_ts_sym: dict[int, dict[str, OHLCVBar]] = {}
    signals_by_exec_ts: dict[int, list[tuple[str, EntrySignal, float, float]]] = {}
    contracts_map: dict[str, ContractSpec] = {}
    all_timestamps: set[int] = set()

    for sym in sorted(assets_data):
        contract, cal_bars, _macro_4h = assets_data[sym]
        contracts_map[sym] = contract
        entries = precomputed_signals[sym]
        atr14 = precomputed_atr14[sym]

        prefix_qvol = [0.0] * (len(cal_bars) + 1)
        for idx_b, b in enumerate(cal_bars):
            all_timestamps.add(b.timestamp_ms)
            bars_by_ts_sym.setdefault(b.timestamp_ms, {})[sym] = b
            prefix_qvol[idx_b + 1] = prefix_qvol[idx_b] + max(0.0, b.volume * b.close)

        for sig in entries:
            sig_i = sig.signal_bar_index
            exec_idx = sig_i + 1
            if exec_idx >= len(cal_bars):
                continue
            a_val = atr14[sig_i]
            if not math.isfinite(a_val) or a_val <= 0.0:
                continue
            close_i = cal_bars[sig_i].close
            atr_pct_val = (a_val / close_i) if close_i > 0.0 else 0.0
            if tie_breaker == "volume_24h":
                win_start = max(0, sig_i - _BARS_PER_24H_2H + 1)
                score = prefix_qvol[sig_i + 1] - prefix_qvol[win_start]
            elif tie_breaker == "low_atr_pct":
                # Menor ATR% vence -> inverte sinal para ordenar decrescente por score
                score = -atr_pct_val
            else:
                score = atr_pct_val
            exec_ts = cal_bars[exec_idx].timestamp_ms
            signals_by_exec_ts.setdefault(exec_ts, []).append((sym, sig, a_val, score))

    cash = profile.capital_usdt
    peak_eq = cash
    max_dd_pct = 0.0
    open_positions: list[_OpenPos] = []
    closed_pnls: list[float] = []
    closed_r: list[float] = []
    st01_pnls: list[float] = []
    st03_pnls: list[float] = []
    rej_counts: Counter[str] = Counter()
    sym_counts: Counter[str] = Counter()
    total_fees = 0.0
    total_slip = 0.0
    liquidations = 0
    orders_attempted = 0

    for ts in sorted(all_timestamps):
        bar_map = bars_by_ts_sym.get(ts, {})
        still_open: list[_OpenPos] = []
        for pos in open_positions:
            bar = bar_map.get(pos.symbol)
            if bar is None:
                still_open.append(pos)
                continue
            contract = contracts_map[pos.symbol]
            m_low = bar.mark_low if bar.mark_low is not None else bar.low
            hit_liq = m_low <= pos.liq_price
            hit_stop = bar.low <= pos.stop_price
            hit_tp = pos.target_price is not None and bar.high >= pos.target_price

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

            exit_px = exit_raw * (1.0 - exit_slip_bps / 10_000.0)
            gross = (exit_px - pos.entry_price) * pos.qty
            exit_fee = abs(exit_px * pos.qty) * contract.taker_fee_rate
            total_slip += abs(exit_raw - exit_px) * pos.qty
            total_fees += pos.entry_fee + exit_fee
            net_pnl = gross - pos.entry_fee - exit_fee

            cash += pos.margin_usdt + net_pnl
            closed_pnls.append(net_pnl)
            closed_r.append((net_pnl / pos.risk_usdt) if pos.risk_usdt > 0.0 else 0.0)
            sym_counts[pos.symbol] += 1

            ref_px = 0.5 * (pos.entry_price + exit_px)
            first_f = ((pos.entry_ts + EIGHT_HOURS_MS - 1) // EIGHT_HOURS_MS) * EIGHT_HOURS_MS
            ev_cnt = (1 + (ts - 1 - first_f) // EIGHT_HOURS_MS) if ts > first_f else 0
            st01_pnls.append(net_pnl - ev_cnt * pos.qty * ref_px * 0.0001)
            st03_pnls.append(net_pnl - ev_cnt * pos.qty * ref_px * 0.0003)

        open_positions = still_open
        open_syms = {p.symbol for p in open_positions}
        candidates = sorted(signals_by_exec_ts.get(ts, ()), key=lambda x: (-x[3], x[0]))

        for sym, sig, atr_val, _score in candidates:
            bar = bar_map.get(sym)
            if bar is None:
                continue
            orders_attempted += 1
            if len(open_positions) >= profile.max_simultaneous_positions:
                rej_counts["MAX_POSITIONS_REACHED"] += 1
                continue
            if sym in open_syms:
                rej_counts["ALREADY_OPEN_SYMBOL"] += 1
                continue

            contract = contracts_map[sym]
            raw_entry = bar.open
            if sig.order_type == "STOP" and sig.trigger_price is not None:
                if bar.high < sig.trigger_price:
                    continue
                raw_entry = max(bar.open, sig.trigger_price)

            entry_px = raw_entry * (1.0 + entry_slip_bps / 10_000.0)
            try:
                stop_px = compute_initial_stop_price(
                    side="LONG",
                    entry_price=entry_px,
                    tick_size=contract.tick_size,
                    stop_config=arm.stop_config,
                    atr_value=atr_val,
                )
                target_px = compute_r_target_price(
                    side="LONG",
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
            sizing_costs = (
                CostModelConfig(slippage_bps=0.0, spread_bps=0.0) if is_maker_entry else base_costs
            )
            sizing = size_position(
                side="LONG",
                entry_price=entry_px,
                stop_price=stop_px,
                equity_usdt=cur_eq,
                available_margin_usdt=cash,
                open_positions_count=len(open_positions),
                current_open_risk_usdt=open_risk,
                profile=profile,
                contract=contract,
                cost_config=sizing_costs,
                entry_is_maker=is_maker_entry,
            )
            if not sizing.approved:
                rej_counts[sizing.rejection_reason or "REJECTED"] += 1
                continue

            entry_fee_rate = contract.maker_fee_rate if is_maker_entry else contract.taker_fee_rate
            entry_fee = abs(entry_px * sizing.qty) * entry_fee_rate
            total_slip += abs(entry_px - raw_entry) * sizing.qty
            cash -= sizing.required_margin_usdt
            open_positions.append(
                _OpenPos(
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

        eq_now = cash + sum(p.margin_usdt for p in open_positions)
        if eq_now > peak_eq:
            peak_eq = eq_now
        elif peak_eq > 0.0:
            max_dd_pct = max(max_dd_pct, 100.0 * (peak_eq - eq_now) / peak_eq)

    n = len(closed_pnls)
    net_usdt = sum(closed_pnls)
    wr = (100.0 * sum(1 for x in closed_pnls if x > 0) / n) if n else 0.0
    exp_r = (sum(closed_r) / n) if n else 0.0
    top1 = sym_counts.most_common(1)[0] if sym_counts else ("", 0)
    return {
        "arm_id": arm.arm_id,
        "timeframe": "2H",
        "profile_id": profile.id,
        "tie_breaker": tie_breaker,
        "execution_mode": exec_mode,
        "trades_closed": n,
        "unique_symbols": len(sym_counts),
        "top1_symbol": top1[0],
        "top1_share_pct": round(100.0 * top1[1] / n, 2) if n else 0.0,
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
        "rej_minQ": rej_counts.get("BELOW_MIN_QTY", 0),
        "rej_minN": rej_counts.get("BELOW_MIN_NOTIONAL", 0),
        "rej_liqS": rej_counts.get("STOP_BEYOND_LIQUIDATION", 0),
    }


def _evaluate_mw_mode(
    *,
    arm: FixedStrategyArm,
    assets_data: dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...], tuple[OHLCVBar, ...]]],
    precomputed_signals: dict[str, list[EntrySignal]],
    precomputed_atr14: dict[str, list[float]],
    exec_mode: DiagExecMode,
    prof_unc: AccountProfile,
) -> dict[str, Any]:
    """Calcula impacto maker_taker vs taker_taker no agregado das 50 moedas (calibração 80%)."""
    is_maker_entry = exec_mode == "maker_taker"
    base_costs = CostModelConfig()
    default_slip = base_costs.slippage_bps + 0.5 * base_costs.spread_bps
    entry_slip_bps = 0.0 if is_maker_entry else default_slip
    exit_slip_bps = default_slip

    sym_rets: list[float] = []
    pos_syms = pos_s01 = pos_s03 = 0
    all_pnls: list[float] = []
    all_r: list[float] = []
    s01_tot = s03_tot = 0.0
    for sym, (contract, cal_bars, _) in sorted(assets_data.items()):
        atr14 = precomputed_atr14[sym]
        entries_by_exec: dict[int, EntrySignal] = {}
        for s in precomputed_signals[sym]:
            if s.signal_bar_index + 1 < len(cal_bars):
                entries_by_exec[s.signal_bar_index + 1] = s
        open_p: _OpenPos | None = None
        cash = prof_unc.capital_usdt
        sym_pnls: list[float] = []
        sym_s01 = sym_s03 = 0.0
        for idx, bar in enumerate(cal_bars):
            if open_p is not None:
                exit_raw: float | None = None
                if bar.low <= open_p.stop_price:
                    exit_raw = open_p.stop_price
                elif open_p.target_price is not None and bar.high >= open_p.target_price:
                    exit_raw = open_p.target_price
                if exit_raw is not None:
                    ex_px = exit_raw * (1.0 - exit_slip_bps / 10_000.0)
                    gross = (ex_px - open_p.entry_price) * open_p.qty
                    ex_fee = abs(ex_px * open_p.qty) * contract.taker_fee_rate
                    net = gross - open_p.entry_fee - ex_fee
                    cash += open_p.margin_usdt + net
                    sym_pnls.append(net)
                    all_pnls.append(net)
                    if open_p.risk_usdt > 0:
                        all_r.append(net / open_p.risk_usdt)
                    ref_px = 0.5 * (open_p.entry_price + ex_px)
                    first_f = (
                        (open_p.entry_ts + EIGHT_HOURS_MS - 1) // EIGHT_HOURS_MS
                    ) * EIGHT_HOURS_MS
                    ev_cnt = (
                        (1 + (bar.timestamp_ms - 1 - first_f) // EIGHT_HOURS_MS)
                        if bar.timestamp_ms > first_f
                        else 0
                    )
                    sym_s01 += net - ev_cnt * open_p.qty * ref_px * 0.0001
                    sym_s03 += net - ev_cnt * open_p.qty * ref_px * 0.0003
                    open_p = None
            if open_p is None and idx in entries_by_exec:
                sig = entries_by_exec[idx]
                a_val = atr14[sig.signal_bar_index]
                if not math.isfinite(a_val) or a_val <= 0:
                    continue
                raw_e = bar.open
                if sig.order_type == "STOP" and sig.trigger_price is not None:
                    if bar.high < sig.trigger_price:
                        continue
                    raw_e = max(bar.open, sig.trigger_price)
                e_px = raw_e * (1.0 + entry_slip_bps / 10_000.0)
                stop_px = compute_initial_stop_price(
                    side="LONG",
                    entry_price=e_px,
                    tick_size=contract.tick_size,
                    stop_config=arm.stop_config,
                    atr_value=a_val,
                )
                tp_px = compute_r_target_price(
                    side="LONG",
                    entry_price=e_px,
                    initial_stop_price=stop_px,
                    r_multiple=arm.exit_config.target_r_multiple,
                    tick_size=contract.tick_size,
                )
                sizing = size_position(
                    side="LONG",
                    entry_price=e_px,
                    stop_price=stop_px,
                    equity_usdt=cash,
                    available_margin_usdt=cash,
                    open_positions_count=0,
                    current_open_risk_usdt=0.0,
                    profile=prof_unc,
                    contract=contract,
                    cost_config=(
                        CostModelConfig(slippage_bps=0.0, spread_bps=0.0)
                        if is_maker_entry
                        else base_costs
                    ),
                    entry_is_maker=is_maker_entry,
                )
                if sizing.approved:
                    fee_r = contract.maker_fee_rate if is_maker_entry else contract.taker_fee_rate
                    open_p = _OpenPos(
                        symbol=sym,
                        entry_ts=bar.timestamp_ms,
                        entry_price=e_px,
                        qty=sizing.qty,
                        margin_usdt=sizing.required_margin_usdt,
                        stop_price=stop_px,
                        target_price=tp_px,
                        liq_price=sizing.liquidation_price,
                        entry_fee=abs(e_px * sizing.qty) * fee_r,
                        risk_usdt=sizing.estimated_risk_usdt,
                    )
                    cash -= sizing.required_margin_usdt
        tot_net = sum(sym_pnls)
        if sym_pnls:
            sym_rets.append(100.0 * tot_net / prof_unc.capital_usdt)
            if tot_net > 0:
                pos_syms += 1
            if sym_s01 > 0:
                pos_s01 += 1
            if sym_s03 > 0:
                pos_s03 += 1
        s01_tot += sym_s01
        s03_tot += sym_s03
    n_syms = max(1, len(sym_rets))
    return {
        "arm_id": arm.arm_id,
        "execution_mode": exec_mode,
        "symbols_with_trades": len(sym_rets),
        "pct_symbols_positive": round(100.0 * pos_syms / n_syms, 1),
        "pct_symbols_positive_st01": round(100.0 * pos_s01 / n_syms, 1),
        "pct_symbols_positive_st03": round(100.0 * pos_s03 / n_syms, 1),
        "total_trades": len(all_pnls),
        "mean_net_return_pct": round(statistics.mean(sym_rets) if sym_rets else 0.0, 2),
        "aggregate_profit_factor": _pf(all_pnls),
        "expectancy_r": round(statistics.mean(all_r) if all_r else 0.0, 4),
        "total_net_usdt_unc": round(sum(all_pnls), 2),
        "total_st01_usdt_unc": round(s01_tot, 2),
        "total_st03_usdt_unc": round(s03_tot, 2),
    }


def main() -> None:
    assert LIVE_TRADING_ENABLED is False, "LIVE_TRADING_ENABLED must remain False."
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache-dir", required=True)
    ap.add_argument("--output-dir", default="reports/lote_7_diagnostico_long_2h")
    ap.add_argument(
        "--universe-csv", default="reports/lote_empirico_4_probe/eligible_universe_18m.csv"
    )
    ap.add_argument("--start", default="2025-07-01")
    ap.add_argument("--end", default="2026-12-25")
    args = ap.parse_args()

    cache = MarketDataCache(args.cache_dir)
    # Fail fast if anything tries to hit the live network — cache-only diagnostic!
    def _no_network(url: str, _params: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError(f"Offline cache-only diagnostic attempted network call: {url}")

    api = BitgetPublicClient(http_get=_no_network, cache=cache, request_interval_seconds=0.0)
    symbols = load_universe_symbols(args.universe_csv)
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    cfg = load_lab_config()
    p_unc = cfg.get_profile("research_unconstrained")
    p20, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))

    start_ms, end_ms = _ms(args.start), _ms(args.end)
    assets_2h: dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...], tuple[OHLCVBar, ...]]] = {}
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
        assets_2h[sym] = (contracts[sym], cb, macro_4h)

    arms = [a for a in BATCH7_STRATEGIES if a.arm_id in TARGET_ARMS]
    mw_rows: list[dict[str, Any]] = []
    port_rows: list[dict[str, Any]] = []

    for arm in arms:
        sig_map: dict[str, list[EntrySignal]] = {}
        atr_map: dict[str, list[float]] = {}
        for sym, (_, cb, m4h) in assets_2h.items():
            entries, _ = _generate_filtered_signals(arm, cb, m4h)
            sig_map[sym] = entries
            atr_map[sym] = atr([b.high for b in cb], [b.low for b in cb], [b.close for b in cb], 14)

        for exec_mode in ("taker_taker", "maker_taker"):
            mw_rows.append(
                _evaluate_mw_mode(
                    arm=arm,
                    assets_data=assets_2h,
                    precomputed_signals=sig_map,
                    precomputed_atr14=atr_map,
                    exec_mode=exec_mode,  # type: ignore[arg-type]
                    prof_unc=p_unc,
                )
            )
            for tb in ("volume_24h", "low_atr_pct", "high_atr_pct"):
                for prof in (p20, p50):
                    port_rows.append(
                        _simulate_diag_portfolio(
                            arm=arm,
                            profile=prof,
                            assets_data=assets_2h,
                            tie_breaker=tb,  # type: ignore[arg-type]
                            exec_mode=exec_mode,  # type: ignore[arg-type]
                            precomputed_signals=sig_map,
                            precomputed_atr14=atr_map,
                        )
                    )

    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in (
        ("market_wide_execution_comparison", mw_rows),
        ("portfolio_tiebreaker_execution_comparison", port_rows),
    ):
        with (out / f"{name}.csv").open("w", encoding="utf-8", newline="") as fp:
            w = csv.DictWriter(fp, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        (out / f"{name}.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")

    manifest = {
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "holdout_final_unlocked": False,
        "holdout_unlock_count": 0,
        "calibration_window_utc": {
            "start": "2025-07-01T00:00:00Z",
            "end_approx": "2026-09-07T14:00:00Z",
        },
        "source_cache_run_id": 52090848995,
        "symbols_count": len(assets_2h),
        "arms": list(TARGET_ARMS),
        "timeframe": "2H",
        "tie_breakers_tested": ["volume_24h", "low_atr_pct", "high_atr_pct"],
        "execution_modes_tested": ["taker_taker", "maker_taker"],
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
    )
    print("DIAG_DONE", json.dumps(manifest))


if __name__ == "__main__":
    main()
