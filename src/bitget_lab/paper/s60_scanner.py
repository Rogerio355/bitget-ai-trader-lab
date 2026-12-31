"""Scanner multi-ativo em Paper Trading (read-only) para S60_SHORT_ATR2R | 2H (Ichimoku).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; zero API keys; zero envio de ordens reais.
- Usa apenas endpoints públicos read-only da Bitget (contratos, tickers, candles 1H/4H e funding).
- Isolado dos 4 scanners já ativos (C43 min 05, C09 min 10, S43 min 15, COMBINED 1C+1O min 20).
- Lookback padrão 1H = 600h (300 barras 2H fechadas, mínimo 120) garantindo convergência completa
  do Ichimoku 9/26/52/26 (warmup mínimo 78 barras 2H) sem qualquer NaN.
- Filtro macro causal 4H_EMA200_CAUSAL e desempate causal tie_breaker = "volume_24h".
- 3 perfis independentes de observação (máx. 2 posições simultâneas):
  reference_50_5x (2%), reference_20_5x (2%), reference_50_5x_1pct (1%).
- Persistência determinística de estado em JSON com verificação SHA-256.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.data import BitgetPublicClient, aggregate_1h_to_2h
from bitget_lab.engine import FundingEvent, OHLCVBar
from bitget_lab.indicators import atr
from bitget_lab.paper.c43_scanner import (
    FOUR_HOURS_MS,
    ONE_HOUR_MS,
    TWO_HOURS_MS,
    Paper2HScannerSettings,
    _append_csv,
    _filter_strictly_closed,
    _iso,
    _merge_mark_into_2h,
    _write_dashboard_markdown,
    build_paper_observation_profiles,
    discover_eligible_universe,
    load_or_init_scanner_state,
    save_scanner_state,
)
from bitget_lab.research.batch4_market_wide import FixedStrategyArm, _generate_filtered_signals
from bitget_lab.research.batch8_short_2h import BATCH8_STRATEGIES
from bitget_lab.risk import (
    CostModelConfig,
    compute_initial_stop_price,
    compute_r_target_price,
    size_position,
)

S60_STRATEGY_ID = "S60_SHORT_ATR2R"
S60_ARM: FixedStrategyArm = next(a for a in BATCH8_STRATEGIES if a.arm_id == S60_STRATEGY_ID)
S60_MIN_2H_BARS = 120  # Ichimoku 9/26/52/26 precisa >= 78 barras 2H fechadas; margem ~1.5x+
S60_DEFAULT_LOOKBACK_1H_HOURS = 600  # 300 barras 2H fechadas


@dataclass(frozen=True)
class PaperS60ScannerSettings:
    """Configuração reprodutível do 5º scanner independente S60_SHORT_ATR2R | 2H."""

    state_dir: Path = Path("state/paper_s60_short_2h")
    reports_dir: Path = Path("reports/paper_s60_short_2h")
    arm_id: str = S60_STRATEGY_ID
    lookback_1h_hours: int = S60_DEFAULT_LOOKBACK_1H_HOURS
    min_volume_24h_usdt: float = 1_000_000.0
    max_effective_min_notional_usdt: float = 5.0
    request_interval_seconds: float = 0.12
    max_symbols_override: int | None = None

    def as_base_settings(self) -> Paper2HScannerSettings:
        return Paper2HScannerSettings(
            state_dir=self.state_dir,
            reports_dir=self.reports_dir,
            arm_id=self.arm_id,
            lookback_1h_hours=self.lookback_1h_hours,
            min_volume_24h_usdt=self.min_volume_24h_usdt,
            max_effective_min_notional_usdt=self.max_effective_min_notional_usdt,
            request_interval_seconds=self.request_interval_seconds,
            max_symbols_override=self.max_symbols_override,
        )


def _fetch_funding_between(
    api: BitgetPublicClient, symbol: str, start_ms: int, end_ms: int
) -> tuple[FundingEvent, ...]:
    try:
        events = api.fetch_funding_history(
            symbol=symbol, start_ms=start_ms, end_ms=end_ms, use_cache=False
        )
    except Exception:
        return ()
    return tuple(e for e in events if start_ms <= e.timestamp_ms <= end_ms)


def run_paper_s60_scanner_cycle(
    *,
    settings: PaperS60ScannerSettings,
    now_utc_ms: int | None = None,
    client: BitgetPublicClient | None = None,
    cost_model: CostModelConfig | None = None,
) -> dict[str, Any]:
    """Executa um ciclo barra-a-barra do scanner isolado S60_SHORT_ATR2R | 2H (read-only)."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False (paper trading read-only).")
    if settings.arm_id != S60_STRATEGY_ID:
        raise ValueError(f"Expected arm_id={S60_STRATEGY_ID!r}, got {settings.arm_id!r}.")
    if settings.lookback_1h_hours < S60_MIN_2H_BARS * 2:
        raise ValueError(
            f"lookback_1h_hours={settings.lookback_1h_hours} too small for Ichimoku 9/26/52/26 2H "
            f"(minimum {S60_MIN_2H_BARS * 2}h)."
        )

    now_ms = now_utc_ms or int(datetime.now(tz=UTC).timestamp() * 1000)
    last_closed_2h_close_ms = (now_ms // TWO_HOURS_MS) * TWO_HOURS_MS
    profiles = build_paper_observation_profiles()
    costs = cost_model or CostModelConfig()
    slip_bps = costs.slippage_bps + 0.5 * costs.spread_bps

    state = load_or_init_scanner_state(settings.state_dir, profiles, strategy_id=S60_STRATEGY_ID)
    api = client or BitgetPublicClient(request_interval_seconds=settings.request_interval_seconds)

    contracts_map, tickers_by_sym, funnel = discover_eligible_universe(
        api, settings.as_base_settings()
    )

    open_syms_needed: set[str] = set()
    for p in profiles:
        for op in state["profiles"][p.id]["open_positions"]:
            open_syms_needed.add(str(op["symbol"]).upper())

    scan_syms = sorted(set(contracts_map.keys()) | open_syms_needed)
    start_1h_ms = last_closed_2h_close_ms - settings.lookback_1h_hours * ONE_HOUR_MS
    start_4h_ms = last_closed_2h_close_ms - 260 * FOUR_HOURS_MS

    latest_2h_bar_by_sym: dict[str, OHLCVBar] = {}
    triggered_candidates: list[dict[str, Any]] = []
    skipped_forming_bars_total = 0

    for sym in scan_syms:
        if sym not in contracts_map:
            continue
        try:
            raw_1h, _ = api.fetch_candles(
                symbol=sym,
                timeframe="1H",
                start_ms=start_1h_ms,
                end_ms=last_closed_2h_close_ms + ONE_HOUR_MS,
                use_cache=False,
            )
            raw_1h_m, _ = api.fetch_candles(
                symbol=sym,
                timeframe="1H",
                start_ms=start_1h_ms,
                end_ms=last_closed_2h_close_ms + ONE_HOUR_MS,
                is_mark_price=True,
                use_cache=False,
            )
            raw_4h, _ = api.fetch_candles(
                symbol=sym,
                timeframe="4H",
                start_ms=start_4h_ms,
                end_ms=last_closed_2h_close_ms + FOUR_HOURS_MS,
                use_cache=False,
            )
        except Exception:
            continue

        closed_1h = _filter_strictly_closed(raw_1h, last_closed_2h_close_ms)
        closed_1h_m = _filter_strictly_closed(raw_1h_m, last_closed_2h_close_ms)
        closed_4h = _filter_strictly_closed(raw_4h, last_closed_2h_close_ms)
        skipped_forming_bars_total += (
            (len(raw_1h) - len(closed_1h))
            + (len(raw_1h_m) - len(closed_1h_m))
            + (len(raw_4h) - len(closed_4h))
        )

        bars_2h_mkt, _ = aggregate_1h_to_2h(closed_1h)
        bars_2h_mark, _ = aggregate_1h_to_2h(closed_1h_m)
        bars_2h = _merge_mark_into_2h(bars_2h_mkt, bars_2h_mark)
        if len(bars_2h) < S60_MIN_2H_BARS:
            continue

        latest_bar = bars_2h[-1]
        if latest_bar.close_timestamp_ms != last_closed_2h_close_ms:
            continue
        latest_2h_bar_by_sym[sym] = latest_bar

        atr_vals = atr(
            [b.high for b in bars_2h],
            [b.low for b in bars_2h],
            [b.close for b in bars_2h],
            14,
        )
        last_atr = atr_vals[-1]
        if not math.isfinite(last_atr) or last_atr <= 0.0:
            continue

        entries, _ = _generate_filtered_signals(S60_ARM, bars_2h, closed_4h)
        last_idx = len(bars_2h) - 1
        fired = [e for e in entries if e.signal_bar_index == last_idx]
        if not fired:
            continue

        tkr = tickers_by_sym.get(sym, {})
        vol_24h = float(tkr.get("usdtVolume", 0.0) or 0.0)
        obs_last = float(tkr.get("lastPr", latest_bar.close) or latest_bar.close)
        obs_mark = float(
            tkr.get("markPrice", latest_bar.mark_close or latest_bar.close)
            or (latest_bar.mark_close or latest_bar.close)
        )
        triggered_candidates.append(
            {
                "cycle_2h_close_utc": _iso(last_closed_2h_close_ms),
                "symbol": sym,
                "strategy": S60_STRATEGY_ID,
                "volume_24h_usdt": round(vol_24h, 2),
                "bar_open_utc": _iso(latest_bar.timestamp_ms),
                "bar_close": latest_bar.close,
                "atr14": round(last_atr, 8),
                "observed_last_px": obs_last,
                "observed_mark_px": obs_mark,
            }
        )

    triggered_candidates.sort(key=lambda r: (-float(r["volume_24h_usdt"]), str(r["symbol"])))

    prev_processed = int(state.get("last_processed_2h_close_ms") or 0)
    already_processed = prev_processed == last_closed_2h_close_ms
    new_closed_trade_rows: list[dict[str, Any]] = []
    reconciliation_rows: list[dict[str, Any]] = []

    if not already_processed:
        for p in profiles:
            ps = state["profiles"][p.id]

            # 1. Atualiza / encerra posições abertas (liquidação -> stop -> alvo, stop primeiro)
            still_open: list[dict[str, Any]] = []
            for op in ps["open_positions"]:
                sym = str(op["symbol"])
                bar = latest_2h_bar_by_sym.get(sym)
                contract = contracts_map.get(sym)
                if bar is None or contract is None:
                    still_open.append(op)
                    continue

                entry_ts = int(op["entry_ts"])
                f_events = _fetch_funding_between(
                    api, sym, entry_ts, last_closed_2h_close_ms
                )
                funding_applied_ts = set(int(x) for x in op.get("applied_funding_ts", []))
                new_funding_usdt = 0.0
                for fe in f_events:
                    if fe.timestamp_ms in funding_applied_ts:
                        continue
                    mark_ref = bar.mark_close if bar.mark_close is not None else bar.close
                    cashflow = float(op["qty"]) * mark_ref * float(fe.rate)
                    new_funding_usdt += cashflow
                    funding_applied_ts.add(fe.timestamp_ms)
                if new_funding_usdt != 0.0:
                    ps["cash_usdt"] = round(float(ps["cash_usdt"]) + new_funding_usdt, 6)
                    ps["total_real_funding_usdt"] = round(
                        float(ps["total_real_funding_usdt"]) + new_funding_usdt, 6
                    )
                    op["funding_accum_usdt"] = round(
                        float(op.get("funding_accum_usdt", 0.0)) + new_funding_usdt, 6
                    )
                op["applied_funding_ts"] = sorted(funding_applied_ts)

                m_high = bar.mark_high if bar.mark_high is not None else bar.high
                hit_liq = m_high >= float(op["liq_price"])
                hit_stop = bar.high >= float(op["stop_price"])
                hit_tp = bar.low <= float(op["target_price"])

                exit_reason: str | None = None
                exit_raw: float | None = None
                if hit_liq:
                    exit_reason = "LIQUIDATION"
                    exit_raw = float(op["liq_price"])
                    ps["liquidations_count"] = int(ps["liquidations_count"]) + 1
                elif hit_stop:
                    exit_reason = "STOP_LOSS"
                    exit_raw = float(op["stop_price"])
                elif hit_tp:
                    exit_reason = "TAKE_PROFIT"
                    exit_raw = float(op["target_price"])

                if exit_reason is None or exit_raw is None:
                    still_open.append(op)
                    continue

                exit_px = exit_raw * (1.0 + slip_bps / 10_000.0)
                qty = float(op["qty"])
                gross = (float(op["entry_price"]) - exit_px) * qty
                exit_fee = abs(exit_px * qty) * contract.taker_fee_rate
                slip_exit = abs(exit_raw - exit_px) * qty
                net_pnl = gross - float(op["entry_fee"]) - exit_fee

                ps["cash_usdt"] = round(
                    float(ps["cash_usdt"]) + float(op["margin_usdt"]) + net_pnl, 6
                )
                ps["net_realized_pnl_usdt"] = round(
                    float(ps["net_realized_pnl_usdt"]) + net_pnl, 6
                )
                ps["closed_trades_count"] = int(ps["closed_trades_count"]) + 1
                if net_pnl > 0.0:
                    ps["winning_trades_count"] = int(ps["winning_trades_count"]) + 1
                ps["total_fees_usdt"] = round(
                    float(ps["total_fees_usdt"]) + float(op["entry_fee"]) + exit_fee, 6
                )
                ps["total_slippage_usdt"] = round(float(ps["total_slippage_usdt"]) + slip_exit, 6)

                new_closed_trade_rows.append(
                    {
                        "closed_2h_utc": _iso(last_closed_2h_close_ms),
                        "profile_id": p.id,
                        "strategy": S60_STRATEGY_ID,
                        "symbol": sym,
                        "entry_ts_utc": _iso(entry_ts),
                        "entry_price": op["entry_price"],
                        "exit_price": round(exit_px, 8),
                        "qty": qty,
                        "exit_reason": exit_reason,
                        "net_pnl_usdt": round(net_pnl, 6),
                        "funding_usdt": op.get("funding_accum_usdt", 0.0),
                    }
                )
                tkr = tickers_by_sym.get(sym, {})
                obs_last = float(tkr.get("lastPr", bar.close) or bar.close)
                obs_mark = float(
                    tkr.get("markPrice", bar.mark_close or bar.close)
                    or (bar.mark_close or bar.close)
                )
                div_bps = 10_000.0 * abs(exit_raw - obs_last) / obs_last if obs_last > 0.0 else 0.0
                reconciliation_rows.append(
                    {
                        "cycle_2h_close_utc": _iso(last_closed_2h_close_ms),
                        "profile_id": p.id,
                        "symbol": sym,
                        "event": f"CLOSE_{exit_reason}",
                        "sim_ref_px": round(exit_px, 8),
                        "observed_last_px": obs_last,
                        "observed_mark_px": obs_mark,
                        "price_divergence_bps": round(div_bps, 2),
                        "real_funding_applied_usdt": op.get("funding_accum_usdt", 0.0),
                        "real_funding_events": len(op.get("applied_funding_ts", [])),
                        "ambiguous_bar": bool(hit_stop and hit_tp),
                    }
                )

            ps["open_positions"] = still_open

            # 2. Novas entradas ordenadas por (-volume_24h, symbol)
            open_syms = {str(op["symbol"]) for op in ps["open_positions"]}
            for cand in triggered_candidates:
                sym = str(cand["symbol"])
                if len(ps["open_positions"]) >= p.max_simultaneous_positions:
                    break
                if sym in open_syms:
                    continue
                bar = latest_2h_bar_by_sym.get(sym)
                contract = contracts_map.get(sym)
                if bar is None or contract is None:
                    continue
                raw_entry = float(cand["bar_close"])
                entry_px = raw_entry * (1.0 - slip_bps / 10_000.0)
                try:
                    stop_px = compute_initial_stop_price(
                        side="SHORT",
                        entry_price=entry_px,
                        tick_size=contract.tick_size,
                        stop_config=S60_ARM.stop_config,
                        atr_value=float(cand["atr14"]),
                    )
                    tp_px = compute_r_target_price(
                        side="SHORT",
                        entry_price=entry_px,
                        initial_stop_price=stop_px,
                        r_multiple=S60_ARM.exit_config.target_r_multiple,
                        tick_size=contract.tick_size,
                    )
                except ValueError:
                    continue

                eq_now = float(ps["cash_usdt"]) + sum(
                    float(op["margin_usdt"]) for op in ps["open_positions"]
                )
                open_risk = sum(float(op["risk_usdt"]) for op in ps["open_positions"])
                sizing = size_position(
                    side="SHORT",
                    entry_price=entry_px,
                    stop_price=stop_px,
                    equity_usdt=eq_now,
                    available_margin_usdt=float(ps["cash_usdt"]),
                    open_positions_count=len(ps["open_positions"]),
                    current_open_risk_usdt=open_risk,
                    profile=p,
                    contract=contract,
                    cost_config=costs,
                    entry_is_maker=False,
                )
                if not sizing.approved:
                    continue

                entry_fee = abs(entry_px * sizing.qty) * contract.taker_fee_rate
                slip_entry = abs(entry_px - raw_entry) * sizing.qty
                ps["cash_usdt"] = round(float(ps["cash_usdt"]) - sizing.required_margin_usdt, 6)
                ps["total_slippage_usdt"] = round(float(ps["total_slippage_usdt"]) + slip_entry, 6)
                ps["open_positions"].append(
                    {
                        "symbol": sym,
                        "entry_ts": last_closed_2h_close_ms,
                        "entry_price": round(entry_px, 8),
                        "qty": sizing.qty,
                        "margin_usdt": round(sizing.required_margin_usdt, 6),
                        "stop_price": round(stop_px, 8),
                        "target_price": round(tp_px, 8),
                        "liq_price": round(sizing.liquidation_price, 8),
                        "entry_fee": round(entry_fee, 6),
                        "risk_usdt": round(sizing.estimated_risk_usdt, 6),
                        "funding_accum_usdt": 0.0,
                        "applied_funding_ts": [],
                    }
                )
                open_syms.add(sym)
                obs_last = float(cand["observed_last_px"])
                div_bps = 10_000.0 * abs(raw_entry - obs_last) / obs_last if obs_last > 0.0 else 0.0
                reconciliation_rows.append(
                    {
                        "cycle_2h_close_utc": _iso(last_closed_2h_close_ms),
                        "profile_id": p.id,
                        "symbol": sym,
                        "event": "OPEN_SHORT_SIMULATED",
                        "sim_ref_px": round(entry_px, 8),
                        "observed_last_px": obs_last,
                        "observed_mark_px": float(cand["observed_mark_px"]),
                        "price_divergence_bps": round(div_bps, 2),
                        "real_funding_applied_usdt": 0.0,
                        "real_funding_events": 0,
                        "ambiguous_bar": False,
                    }
                )

            # 3. Atualiza peak equity e max DD
            eq_now = float(ps["cash_usdt"]) + sum(
                float(op["margin_usdt"]) for op in ps["open_positions"]
            )
            if eq_now > float(ps["peak_equity_usdt"]):
                ps["peak_equity_usdt"] = round(eq_now, 6)
            elif float(ps["peak_equity_usdt"]) > 0.0:
                dd_now = (
                    100.0 * (float(ps["peak_equity_usdt"]) - eq_now) / float(ps["peak_equity_usdt"])
                )
                ps["max_drawdown_pct"] = round(max(float(ps["max_drawdown_pct"]), dd_now), 2)

        state["last_processed_2h_close_ms"] = last_closed_2h_close_ms
        state["cycles_completed"] = int(state.get("cycles_completed", 0)) + 1

    digest = save_scanner_state(settings.state_dir, state)
    settings.reports_dir.mkdir(parents=True, exist_ok=True)
    if not already_processed:
        _append_csv(settings.reports_dir / "signals_log.csv", triggered_candidates)
        _append_csv(settings.reports_dir / "trades_history.csv", new_closed_trade_rows)
        _append_csv(settings.reports_dir / "reconciliation_log.csv", reconciliation_rows)

    latest_status = {
        "updated_utc": _iso(now_ms),
        "last_closed_2h_close_utc": _iso(last_closed_2h_close_ms),
        "already_processed_bar": already_processed,
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "strategy": S60_STRATEGY_ID,
        "timeframe": "2H",
        "macro_filter": "4H_EMA200_CAUSAL",
        "tie_breaker": "volume_24h",
        "lookback_1h_hours": settings.lookback_1h_hours,
        "universe_funnel": funnel,
        "symbols_scanned_with_closed_2h": len(latest_2h_bar_by_sym),
        "forming_bars_discarded": skipped_forming_bars_total,
        "signals_detected_count": len(triggered_candidates),
        "signals_top5": triggered_candidates[:5],
        "state_sha256": digest,
        "cycles_completed": state["cycles_completed"],
        "profiles_summary": {
            p.id: {
                "cash_usdt": state["profiles"][p.id]["cash_usdt"],
                "open_positions_count": len(state["profiles"][p.id]["open_positions"]),
                "closed_trades_count": state["profiles"][p.id]["closed_trades_count"],
                "net_realized_pnl_usdt": state["profiles"][p.id]["net_realized_pnl_usdt"],
                "max_drawdown_pct": state["profiles"][p.id]["max_drawdown_pct"],
                "total_real_funding_usdt": state["profiles"][p.id]["total_real_funding_usdt"],
            }
            for p in profiles
        },
    }
    (settings.reports_dir / "latest_status.json").write_text(
        json.dumps(latest_status, indent=2, sort_keys=True), encoding="utf-8"
    )
    _write_dashboard_markdown(
        path=settings.reports_dir / "DASHBOARD.md",
        now_ms=now_ms,
        last_closed_2h_close_ms=last_closed_2h_close_ms,
        funnel=funnel,
        state=state,
        latest_signals=triggered_candidates,
        profiles=profiles,
        strategy_id=S60_STRATEGY_ID,
    )
    return latest_status
