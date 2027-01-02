"""Scanners shadow independentes read-only em TF 8H — C01_LONG_8H e S54_LONG_8H.

18º e 19º scanners multi-ativo em Paper Trading SOMENTE LEITURA (LIVE_TRADING_ENABLED = False).
Totalmente isolados dos 17 workflows de scanner ativos, do coletor funding/OI e das branches
`paper-state/*` / `data-state/*` existentes:
- `C01_LONG_8H`: Hammer (C01), lado LONG, `fixed_2_0r`, stop nativo, `4H_EMA200_CAUSAL`,
  `CAP_MARGIN_50PCT`, cron `"11 */8 * * *"`, branch `paper-state/c01-long-8h`.
- `S54_LONG_8H`: Keltner Breakout (S54), lado LONG, `fixed_2_0r`, stop nativo, `4H_EMA200_CAUSAL`,
  `CAP_MARGIN_50PCT`, cron `"23 */8 * * *"`, branch `paper-state/s54-long-8h`.

Padrão corrigido (PR #52):
- Buffer +1 barra em `end_ms` (1H e 4H) + cutoff estrito `close_timestamp_ms <= last_close_ms`.
- Offset `+hours_per_bar` em `start_ms` evitando borda de chunking de 200 barras.
- Contador de moedas (`symbols_scanned_with_closed_bar`) atualizado somente após confirmar
  `latest_bar.close_timestamp_ms == last_close_ms`.
- Saída (`latest_status.json`, `scanner_state.json`, `scanner_state.sha256`, CSVs e `DASHBOARD.md`)
  100% compatível com `build_unified_snapshot`.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.data import BitgetPublicClient
from bitget_lab.engine import OHLCVBar
from bitget_lab.indicators import atr
from bitget_lab.paper.c43_scanner import (
    FOUR_HOURS_MS,
    ONE_HOUR_MS,
    Paper2HScannerSettings,
    _append_csv,
    _filter_strictly_closed,
    _iso,
    _merge_mark_into_2h,
    build_paper_observation_profiles,
    discover_eligible_universe,
    load_or_init_scanner_state,
    save_scanner_state,
)
from bitget_lab.paper.lote13_scanner import _FIXED_2R
from bitget_lab.paper.s60_scanner import _fetch_funding_between
from bitget_lab.research.batch11_exits import ExitModeSpec
from bitget_lab.research.batch13_bidirectional import FilterMode, apply_causal_filter
from bitget_lab.research.batch15_htf import aggregate_1h_to_htf
from bitget_lab.risk import (
    CostModelConfig,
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

CAP_MARGIN_RULE_ID = "CAP_MARGIN_50PCT"
CAP_MARGIN_FRACTION = 0.50


@dataclass(frozen=True)
class Htf8HShadowScannerSpec:
    """Especificação congelada de um scanner shadow read-only em TF 8H."""

    scanner_id: str
    strategy_id: str
    timeframe: Literal["8H"]
    hours_per_bar: int
    side_mode: SideMode
    exit_mode: ExitModeSpec
    filter_mode: FilterMode
    margin_cap_rule: str
    max_margin_fraction_of_cash: float
    cron_utc: str
    branch: str
    state_dir: str
    reports_dir: str
    min_bars: int
    lookback_1h_hours: int
    macro_4h_bars: int
    family: str


HTF_8H_SHADOW_SPECS: dict[str, Htf8HShadowScannerSpec] = {
    "C01_LONG_8H": Htf8HShadowScannerSpec(
        scanner_id="C01_LONG_8H",
        strategy_id="C01",
        timeframe="8H",
        hours_per_bar=8,
        side_mode="LONG",
        exit_mode=_FIXED_2R,
        filter_mode="4H_EMA200_CAUSAL",
        margin_cap_rule=CAP_MARGIN_RULE_ID,
        max_margin_fraction_of_cash=CAP_MARGIN_FRACTION,
        cron_utc="11 */8 * * *",
        branch="paper-state/c01-long-8h",
        state_dir="state/paper_c01_long_8h",
        reports_dir="reports/paper_c01_long_8h",
        min_bars=40,
        lookback_1h_hours=720,  # 90 barras 8H fechadas (30d); +8h evita borda de 200 barras
        macro_4h_bars=300,  # 300 barras 4H fechadas (50d -> EMA200 4H convergida)
        family="CANDLES_LONG_8H_SHADOW",
    ),
    "S54_LONG_8H": Htf8HShadowScannerSpec(
        scanner_id="S54_LONG_8H",
        strategy_id="S54",
        timeframe="8H",
        hours_per_bar=8,
        side_mode="LONG",
        exit_mode=_FIXED_2R,
        filter_mode="4H_EMA200_CAUSAL",
        margin_cap_rule=CAP_MARGIN_RULE_ID,
        max_margin_fraction_of_cash=CAP_MARGIN_FRACTION,
        cron_utc="23 */8 * * *",
        branch="paper-state/s54-long-8h",
        state_dir="state/paper_s54_long_8h",
        reports_dir="reports/paper_s54_long_8h",
        min_bars=40,
        lookback_1h_hours=720,  # 90 barras 8H fechadas (30d); +8h evita borda de 200 barras
        macro_4h_bars=300,  # 300 barras 4H fechadas (50d -> EMA200 4H convergida)
        family="VOLATILITY_LONG_8H_SHADOW",
    ),
}


def _write_8h_shadow_dashboard(
    *,
    path: Path,
    spec: Htf8HShadowScannerSpec,
    now_ms: int,
    last_close_ms: int,
    funnel: dict[str, Any],
    state: dict[str, Any],
    latest_signals: list[dict[str, Any]],
    profiles: list[Any],
    incomplete_windows: int,
    misaligned_1h: int,
    cap_margin_applied_total: int,
) -> None:
    lines = [
        f"# Paper Trading Shadow Scanner — `{spec.scanner_id}` `{spec.timeframe}` (Read-Only)",
        "",
        f"- **Atualizado em (UTC):** `{_iso(now_ms)}`",
        f"- **Último candle `{spec.timeframe}` fechado (UTC):** `{_iso(last_close_ms)}`",
        f"- **Estratégia / Lado:** `{spec.strategy_id}` (`{spec.side_mode}`)",
        (
            f"- **Blindagem de margem:** `{spec.margin_cap_rule}` "
            f"(máx. `{spec.max_margin_fraction_of_cash * 100:.0f}%` do caixa livre por slot, "
            f"sem alterar stop; aplicada no ciclo: `{cap_margin_applied_total}`)"
        ),
        f"- **Saída:** `{spec.exit_mode.mode_id}` ({spec.exit_mode.label})",
        f"- **Filtro causal:** `{spec.filter_mode}` | **Desempate:** `volume_24h`",
        (
            f"- **Agregação:** `aggregate_1h_to_htf(hours={spec.hours_per_bar})` "
            f"(lookback `{spec.lookback_1h_hours}h`, incompletas desc.: `{incomplete_windows}`, "
            f"1H desalinhadas: `{misaligned_1h}`)"
        ),
        f"- **Cron UTC:** `{spec.cron_utc}` | **Branch:** `{spec.branch}`",
        "- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)",
        f"- **Ciclos concluídos:** `{state.get('cycles_completed', 0)}`",
        f"- **SHA-256 estado:** `{state.get('state_sha256', '')}`",
        "",
        "## Funil de Universo Dinâmico",
        f"- Contratos USDT-FUTURES ativos: `{funnel.get('total_active_usdt_futures', 0)}`",
        f"- Perpétuos cripto limpos: `{funnel.get('clean_crypto_perpetuals', 0)}`",
        f"- Vol 24h >= US\\$ 1M: `{funnel.get('vol_24h_ge_1m', 0)}`",
        (
            f"- Elegíveis (vol 24h >= US\\$ 1M e min_notional <= US\\$ 5,00): "
            f"`{funnel.get('eligible_dynamic_universe', 0)}`"
        ),
        "",
        "## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)",
        "",
        (
            "| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | "
            "Funding | Max DD | Liq. |"
        ),
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for p in profiles:
        ps = state["profiles"][p.id]
        op_margin = sum(float(op["margin_usdt"]) for op in ps["open_positions"])
        eq = float(ps["cash_usdt"]) + op_margin
        ret = 100.0 * (eq - p.capital_usdt) / p.capital_usdt
        lines.append(
            f"| `{p.id}` | US\\$ {p.capital_usdt:.2f} | US\\$ {eq:.2f} | {ret:+.2f}% | "
            f"{len(ps['open_positions'])}/{p.max_simultaneous_positions} | "
            f"{ps['closed_trades_count']} | {float(ps['total_real_funding_usdt']):+.4f} | "
            f"{float(ps['max_drawdown_pct']):.2f}% | {ps['liquidations_count']} |"
        )
    lines.extend(["", f"## Sinais no último candle `{spec.timeframe}` ({len(latest_signals)})", ""])
    if latest_signals:
        lines.append("| Moeda | Lado | Close | Stop Mode | ATR14 | Volume 24h (USDT) |")
        lines.append("|---|---|---:|---|---:|---:|")
        for s in latest_signals[:15]:
            lines.append(
                f"| `{s['symbol']}` | `{s['side']}` | {s['bar_close']} | `{s['stop_mode']}` | "
                f"{s['atr14']} | {s['volume_24h_usdt']:.0f} |"
            )
    else:
        lines.append("_Nenhum sinal acionado neste candle._")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_paper_8h_shadow_cycle(
    *,
    spec: Htf8HShadowScannerSpec,
    state_dir: Path | None = None,
    reports_dir: Path | None = None,
    now_utc_ms: int | None = None,
    client: BitgetPublicClient | None = None,
    cost_model: CostModelConfig | None = None,
    max_symbols_override: int | None = None,
    min_volume_24h_usdt: float = 1_000_000.0,
    max_effective_min_notional_usdt: float = 5.0,
    request_interval_seconds: float = 0.12,
) -> dict[str, Any]:
    """Executa um ciclo barra-a-barra de um scanner shadow 8H (read-only)."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False (paper trading read-only).")

    sdir = state_dir or Path(spec.state_dir)
    rdir = reports_dir or Path(spec.reports_dir)
    bar_ms = spec.hours_per_bar * ONE_HOUR_MS
    now_ms = now_utc_ms or int(datetime.now(tz=UTC).timestamp() * 1000)
    last_close_ms = (now_ms // bar_ms) * bar_ms
    exit_cfg = spec.exit_mode.to_exit_config(spec.timeframe)

    profiles = build_paper_observation_profiles()
    costs = cost_model or CostModelConfig()
    slip_rate = (costs.slippage_bps + 0.5 * costs.spread_bps) / 10_000.0

    state = load_or_init_scanner_state(sdir, profiles, strategy_id=spec.scanner_id)
    state["timeframe"] = spec.timeframe
    state["margin_cap_rule"] = spec.margin_cap_rule
    state["max_margin_fraction_of_cash"] = spec.max_margin_fraction_of_cash
    api = client or BitgetPublicClient(request_interval_seconds=request_interval_seconds)

    base_settings = Paper2HScannerSettings(
        state_dir=sdir,
        reports_dir=rdir,
        arm_id=spec.scanner_id,
        lookback_1h_hours=spec.lookback_1h_hours,
        min_volume_24h_usdt=min_volume_24h_usdt,
        max_effective_min_notional_usdt=max_effective_min_notional_usdt,
        request_interval_seconds=request_interval_seconds,
        max_symbols_override=max_symbols_override,
    )
    contracts_map, tickers_by_sym, funnel = discover_eligible_universe(api, base_settings)

    open_syms: set[str] = set()
    for p in profiles:
        for op in state["profiles"][p.id]["open_positions"]:
            open_syms.add(str(op["symbol"]).upper())
    scan_syms = sorted(set(contracts_map.keys()) | open_syms)

    # +hours_per_bar evita borda de chunking de 200 barras no BitgetPublicClient.
    start_ms = last_close_ms - (spec.lookback_1h_hours + spec.hours_per_bar) * ONE_HOUR_MS
    start_4h_ms = last_close_ms - spec.macro_4h_bars * FOUR_HOURS_MS

    latest_bar_by_sym: dict[str, OHLCVBar] = {}
    atr_by_sym: dict[str, float] = {}
    triggered_candidates: list[dict[str, Any]] = []
    skipped_forming = 0
    incomplete_windows = 0
    misaligned_1h = 0

    for sym in scan_syms:
        if sym not in contracts_map:
            continue
        try:
            # Buffer +1 barra em end_ms (PR #52) + cutoff estrito <= last_close_ms abaixo.
            raw_mkt, _ = api.fetch_candles(
                symbol=sym,
                timeframe="1H",
                start_ms=start_ms,
                end_ms=last_close_ms + ONE_HOUR_MS,
                use_cache=False,
            )
            raw_mark, _ = api.fetch_candles(
                symbol=sym,
                timeframe="1H",
                start_ms=start_ms,
                end_ms=last_close_ms + ONE_HOUR_MS,
                is_mark_price=True,
                use_cache=False,
            )
            cl_mkt = _filter_strictly_closed(raw_mkt, last_close_ms)
            cl_mark = _filter_strictly_closed(raw_mark, last_close_ms)
            skipped_forming += (len(raw_mkt) - len(cl_mkt)) + (len(raw_mark) - len(cl_mark))

            bars_mkt, rep_mkt = aggregate_1h_to_htf(cl_mkt, hours=spec.hours_per_bar)
            bars_mark, _ = aggregate_1h_to_htf(cl_mark, hours=spec.hours_per_bar)
            incomplete_windows += rep_mkt.discarded_incomplete_windows
            misaligned_1h += rep_mkt.discarded_misaligned_bars
            bars = _merge_mark_into_2h(bars_mkt, bars_mark)

            raw_4h, _ = api.fetch_candles(
                symbol=sym,
                timeframe="4H",
                start_ms=start_4h_ms,
                end_ms=last_close_ms + FOUR_HOURS_MS,
                use_cache=False,
            )
            cl_4h = tuple(_filter_strictly_closed(raw_4h, last_close_ms))
            skipped_forming += len(raw_4h) - len(cl_4h)
        except Exception:
            continue

        if len(bars) < spec.min_bars:
            continue
        latest_bar = bars[-1]
        # Contador de moedas atualizado apenas após confirmar fechamento em last_close_ms.
        if latest_bar.close_timestamp_ms != last_close_ms:
            continue
        latest_bar_by_sym[sym] = latest_bar

        atr_vals = atr(
            [b.high for b in bars], [b.low for b in bars], [b.close for b in bars], 14
        )
        last_atr = atr_vals[-1]
        if not math.isfinite(last_atr) or last_atr <= 0.0:
            continue
        atr_by_sym[sym] = last_atr

        raw_entries, _ = generate_strategy_signals(
            strategy_id=spec.strategy_id,
            bars=bars,
            side_mode=spec.side_mode,
            stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
            exit_config=ExitManagementConfig(target_r_multiple=2.0, allow_signal_exit=False),
        )
        filt_entries = apply_causal_filter(raw_entries, bars, cl_4h, spec.filter_mode)
        last_idx = len(bars) - 1
        fired = [e for e in filt_entries if e.signal_bar_index == last_idx]
        if not fired:
            continue

        tkr = tickers_by_sym.get(sym, {})
        vol_24h = float(tkr.get("usdtVolume", 0.0) or 0.0)
        obs_last = float(tkr.get("lastPr", latest_bar.close) or latest_bar.close)
        obs_mark = float(
            tkr.get("markPrice", latest_bar.mark_close or latest_bar.close)
            or (latest_bar.mark_close or latest_bar.close)
        )
        sig = fired[-1]
        triggered_candidates.append(
            {
                "cycle_close_utc": _iso(last_close_ms),
                "symbol": sym,
                "strategy": spec.scanner_id,
                "side": sig.side,
                "stop_mode": sig.stop_config.mode,
                "explicit_stop_price": sig.explicit_stop_price,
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
    already_processed = prev_processed == last_close_ms
    new_closed_rows: list[dict[str, Any]] = []
    recon_rows: list[dict[str, Any]] = []
    cap_margin_applied_total = 0

    if not already_processed:
        for p in profiles:
            ps = state["profiles"][p.id]
            still_open: list[dict[str, Any]] = []
            for op in ps["open_positions"]:
                sym = str(op["symbol"])
                side: Literal["LONG", "SHORT"] = str(op.get("side", "LONG"))  # type: ignore[assignment]
                bar = latest_bar_by_sym.get(sym)
                contract = contracts_map.get(sym)
                if bar is None or contract is None:
                    still_open.append(op)
                    continue

                entry_ts = int(op["entry_ts"])
                qty = float(op["qty"])
                f_events = _fetch_funding_between(api, sym, entry_ts, last_close_ms)
                applied_ts = set(int(x) for x in op.get("applied_funding_ts", []))
                new_fund = 0.0
                for fe in f_events:
                    if fe.timestamp_ms in applied_ts:
                        continue
                    mark_ref = bar.mark_close if bar.mark_close is not None else bar.close
                    signed = -float(fe.rate) if side == "LONG" else float(fe.rate)
                    new_fund += qty * mark_ref * signed
                    applied_ts.add(fe.timestamp_ms)
                if new_fund != 0.0:
                    ps["cash_usdt"] = round(float(ps["cash_usdt"]) + new_fund, 6)
                    ps["total_real_funding_usdt"] = round(
                        float(ps["total_real_funding_usdt"]) + new_fund, 6
                    )
                    op["funding_accum_usdt"] = round(
                        float(op.get("funding_accum_usdt", 0.0)) + new_fund, 6
                    )
                op["applied_funding_ts"] = sorted(applied_ts)

                m_low = bar.mark_low if bar.mark_low is not None else bar.low
                m_high = bar.mark_high if bar.mark_high is not None else bar.high
                if side == "LONG":
                    hit_liq = m_low <= float(op["liq_price"])
                    hit_stop = bar.low <= float(op["stop_price"])
                    tp_raw = op.get("target_price")
                    hit_tp = tp_raw is not None and bar.high >= float(tp_raw)
                    part_raw = op.get("partial_target_price")
                    hit_part = (
                        not op.get("partial_executed", False)
                        and part_raw is not None
                        and bar.high >= float(part_raw)
                    )
                else:
                    hit_liq = m_high >= float(op["liq_price"])
                    hit_stop = bar.high >= float(op["stop_price"])
                    tp_raw = op.get("target_price")
                    hit_tp = tp_raw is not None and bar.low <= float(tp_raw)
                    part_raw = op.get("partial_target_price")
                    hit_part = (
                        not op.get("partial_executed", False)
                        and part_raw is not None
                        and bar.low <= float(part_raw)
                    )

                exit_reason: str | None = None
                exit_raw: float | None = None
                if hit_liq:
                    exit_reason = "LIQUIDATION"
                    exit_raw = float(op["liq_price"])
                    ps["liquidations_count"] = int(ps["liquidations_count"]) + 1
                elif hit_stop:
                    exit_reason = (
                        "TRAILING_STOP" if op.get("trailing_activated") else "STOP_LOSS"
                    )
                    exit_raw = float(op["stop_price"])
                elif hit_part and part_raw is not None:
                    pqty = floor_qty_to_lot(qty * exit_cfg.partial_exit_fraction, contract.lot_size)
                    rqty = round(qty - pqty, 12)
                    if pqty >= contract.min_qty and rqty >= contract.min_qty:
                        p_px = (
                            float(part_raw) * (1.0 - slip_rate)
                            if side == "LONG"
                            else float(part_raw) * (1.0 + slip_rate)
                        )
                        gross_p = (
                            (p_px - float(op["entry_price"])) * pqty
                            if side == "LONG"
                            else (float(op["entry_price"]) - p_px) * pqty
                        )
                        ef_p = abs(p_px * pqty) * contract.taker_fee_rate
                        m_share = float(op["margin_usdt"]) * (pqty / qty)
                        net_p = max(-m_share, gross_p - ef_p)
                        ps["cash_usdt"] = round(float(ps["cash_usdt"]) + m_share + net_p, 6)
                        ps["net_realized_pnl_usdt"] = round(
                            float(ps["net_realized_pnl_usdt"]) + net_p, 6
                        )
                        ps["total_fees_usdt"] = round(float(ps["total_fees_usdt"]) + ef_p, 6)
                        op["qty"] = rqty
                        op["margin_usdt"] = round(float(op["margin_usdt"]) - m_share, 6)
                        op["partial_executed"] = True
                        if exit_cfg.move_stop_to_breakeven_on_partial:
                            mr = "up" if side == "LONG" else "down"
                            be = round_price_to_tick(
                                float(op["entry_price"]), contract.tick_size, mode=mr
                            )
                            op["stop_price"] = round(
                                max(float(op["stop_price"]), be)
                                if side == "LONG"
                                else min(float(op["stop_price"]), be),
                                8,
                            )
                        op["risk_usdt"] = round(
                            abs(float(op["entry_price"]) - float(op["stop_price"])) * rqty, 6
                        )
                        qty = rqty
                elif hit_tp and tp_raw is not None:
                    exit_reason = "TAKE_PROFIT"
                    exit_raw = float(tp_raw)

                if exit_reason is None or exit_raw is None:
                    if exit_cfg.trailing_atr_multiplier is not None and sym in atr_by_sym:
                        upd = update_trailing_stop_price(
                            side=side,
                            current_stop_price=float(op["stop_price"]),
                            reference_close=bar.close,
                            atr_value=atr_by_sym[sym],
                            trailing_atr_multiplier=exit_cfg.trailing_atr_multiplier,
                            tick_size=contract.tick_size,
                        )
                        if (side == "LONG" and upd > float(op["stop_price"])) or (
                            side == "SHORT" and upd < float(op["stop_price"])
                        ):
                            op["stop_price"] = round(upd, 8)
                            op["trailing_activated"] = True
                    still_open.append(op)
                    continue

                if exit_reason == "LIQUIDATION":
                    exit_px = exit_raw
                    exit_fee = abs(exit_px * qty) * contract.taker_fee_rate
                    net_pnl = -float(op["margin_usdt"])
                    slip_exit = 0.0
                else:
                    exit_px = (
                        exit_raw * (1.0 - slip_rate)
                        if side == "LONG"
                        else exit_raw * (1.0 + slip_rate)
                    )
                    gross = (
                        (exit_px - float(op["entry_price"])) * qty
                        if side == "LONG"
                        else (float(op["entry_price"]) - exit_px) * qty
                    )
                    exit_fee = abs(exit_px * qty) * contract.taker_fee_rate
                    slip_exit = abs(exit_raw - exit_px) * qty
                    net_pnl = max(-float(op["margin_usdt"]), gross - exit_fee)

                risk_u = float(op.get("initial_risk_usdt", op.get("risk_usdt", 0.0)) or 0.0)
                ps["cash_usdt"] = round(
                    float(ps["cash_usdt"]) + float(op["margin_usdt"]) + net_pnl, 6
                )
                ps["net_realized_pnl_usdt"] = round(
                    float(ps["net_realized_pnl_usdt"]) + net_pnl, 6
                )
                ps["closed_trades_count"] = int(ps["closed_trades_count"]) + 1
                if net_pnl > 0.0:
                    ps["winning_trades_count"] = int(ps["winning_trades_count"]) + 1
                ps["total_fees_usdt"] = round(float(ps["total_fees_usdt"]) + exit_fee, 6)
                ps["total_slippage_usdt"] = round(float(ps["total_slippage_usdt"]) + slip_exit, 6)
                new_closed_rows.append(
                    {
                        "closed_utc": _iso(last_close_ms),
                        "profile_id": p.id,
                        "strategy": spec.scanner_id,
                        "side": side,
                        "symbol": sym,
                        "entry_ts_utc": _iso(entry_ts),
                        "entry_price": op["entry_price"],
                        "exit_price": round(exit_px, 8),
                        "qty": qty,
                        "exit_reason": exit_reason,
                        "net_pnl_usdt": round(net_pnl, 6),
                        "risk_usdt": round(risk_u, 6),
                        "r_multiple": round((net_pnl / risk_u) if risk_u > 0 else 0.0, 4),
                        "funding_usdt": op.get("funding_accum_usdt", 0.0),
                        "margin_cap_rule": spec.margin_cap_rule,
                    }
                )
                recon_rows.append(
                    {
                        "cycle_close_utc": _iso(last_close_ms),
                        "profile_id": p.id,
                        "symbol": sym,
                        "side": side,
                        "event": f"CLOSE_{exit_reason}",
                        "sim_ref_px": round(exit_px, 8),
                        "real_funding_applied_usdt": op.get("funding_accum_usdt", 0.0),
                        "real_funding_events": len(op.get("applied_funding_ts", [])),
                    }
                )

            ps["open_positions"] = still_open

            cur_open_syms = {str(op["symbol"]) for op in ps["open_positions"]}
            for cand in triggered_candidates:
                sym = str(cand["symbol"])
                side = str(cand["side"])  # type: ignore[assignment]
                if len(ps["open_positions"]) >= p.max_simultaneous_positions:
                    break
                if sym in cur_open_syms:
                    continue
                contract = contracts_map.get(sym)
                if contract is None:
                    continue
                raw_entry = float(cand["bar_close"])
                entry_px = (
                    raw_entry * (1.0 + slip_rate)
                    if side == "LONG"
                    else raw_entry * (1.0 - slip_rate)
                )
                try:
                    exp_stop = cand.get("explicit_stop_price")
                    scfg = (
                        StopModelConfig(mode="explicit")
                        if cand.get("stop_mode") == "explicit" and exp_stop is not None
                        else StopModelConfig(mode="atr", atr_multiplier=2.0)
                    )
                    stop_px = compute_initial_stop_price(
                        side=side,
                        entry_price=entry_px,
                        tick_size=contract.tick_size,
                        stop_config=scfg,
                        atr_value=float(cand["atr14"]),
                        explicit_stop_price=exp_stop,
                    )
                    tp_px = (
                        compute_r_target_price(
                            side=side,
                            entry_price=entry_px,
                            initial_stop_price=stop_px,
                            r_multiple=exit_cfg.target_r_multiple,
                            tick_size=contract.tick_size,
                        )
                        if exit_cfg.target_r_multiple is not None
                        else None
                    )
                    part_px = (
                        compute_r_target_price(
                            side=side,
                            entry_price=entry_px,
                            initial_stop_price=stop_px,
                            r_multiple=exit_cfg.partial_exit_r_multiple,
                            tick_size=contract.tick_size,
                        )
                        if exit_cfg.partial_exit_r_multiple is not None
                        else None
                    )
                except ValueError:
                    continue

                free_cash = max(0.0, float(ps["cash_usdt"]))
                eq_now = free_cash + sum(
                    float(op["margin_usdt"]) for op in ps["open_positions"]
                )
                open_risk = sum(float(op["risk_usdt"]) for op in ps["open_positions"])

                uncapped = size_position(
                    side=side,
                    entry_price=entry_px,
                    stop_price=stop_px,
                    equity_usdt=eq_now,
                    available_margin_usdt=free_cash,
                    open_positions_count=len(ps["open_positions"]),
                    current_open_risk_usdt=open_risk,
                    profile=p,
                    contract=contract,
                    cost_config=costs,
                    entry_is_maker=False,
                )
                sizing = size_position(
                    side=side,
                    entry_price=entry_px,
                    stop_price=stop_px,
                    equity_usdt=eq_now,
                    available_margin_usdt=free_cash * spec.max_margin_fraction_of_cash,
                    open_positions_count=len(ps["open_positions"]),
                    current_open_risk_usdt=open_risk,
                    profile=p,
                    contract=contract,
                    cost_config=costs,
                    entry_is_maker=False,
                )
                if not sizing.approved:
                    continue
                was_capped = uncapped.approved and sizing.qty < uncapped.qty
                if was_capped:
                    cap_margin_applied_total += 1

                efee = abs(entry_px * sizing.qty) * contract.taker_fee_rate
                if float(ps["cash_usdt"]) < sizing.required_margin_usdt + efee:
                    continue
                ps["cash_usdt"] = round(
                    float(ps["cash_usdt"]) - sizing.required_margin_usdt - efee, 6
                )
                ps["total_fees_usdt"] = round(float(ps["total_fees_usdt"]) + efee, 6)
                ps["total_slippage_usdt"] = round(
                    float(ps["total_slippage_usdt"]) + abs(entry_px - raw_entry) * sizing.qty, 6
                )
                ps["open_positions"].append(
                    {
                        "symbol": sym,
                        "side": side,
                        "margin_cap_rule": spec.margin_cap_rule,
                        "margin_cap_applied": was_capped,
                        "entry_ts": last_close_ms,
                        "entry_price": round(entry_px, 8),
                        "qty": sizing.qty,
                        "margin_usdt": round(sizing.required_margin_usdt, 6),
                        "stop_price": round(stop_px, 8),
                        "partial_target_price": round(part_px, 8) if part_px is not None else None,
                        "target_price": round(tp_px, 8) if tp_px is not None else None,
                        "liq_price": round(sizing.liquidation_price, 8),
                        "entry_fee": round(efee, 6),
                        "initial_risk_usdt": round(sizing.estimated_risk_usdt, 6),
                        "risk_usdt": round(sizing.estimated_risk_usdt, 6),
                        "partial_executed": False,
                        "trailing_activated": False,
                        "funding_accum_usdt": 0.0,
                        "applied_funding_ts": [],
                    }
                )
                cur_open_syms.add(sym)
                recon_rows.append(
                    {
                        "cycle_close_utc": _iso(last_close_ms),
                        "profile_id": p.id,
                        "symbol": sym,
                        "side": side,
                        "event": f"OPEN_{side}_SIMULATED",
                        "sim_ref_px": round(entry_px, 8),
                        "real_funding_applied_usdt": 0.0,
                        "real_funding_events": 0,
                    }
                )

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

        state["last_processed_2h_close_ms"] = last_close_ms
        state["cycles_completed"] = int(state.get("cycles_completed", 0)) + 1

    digest = save_scanner_state(sdir, state)
    rdir.mkdir(parents=True, exist_ok=True)
    if not already_processed:
        _append_csv(rdir / "signals_log.csv", triggered_candidates)
        _append_csv(rdir / "trades_history.csv", new_closed_rows)
        _append_csv(rdir / "reconciliation_log.csv", recon_rows)

    latest_status = {
        "updated_utc": _iso(now_ms),
        "last_closed_bar_close_utc": _iso(last_close_ms),
        "last_closed_2h_close_utc": _iso(last_close_ms),
        "already_processed_bar": already_processed,
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "strategy": spec.scanner_id,
        "strategy_id": spec.strategy_id,
        "side_mode": spec.side_mode,
        "exit_mode": spec.exit_mode.mode_id,
        "margin_cap_rule": spec.margin_cap_rule,
        "max_margin_fraction_of_cash": spec.max_margin_fraction_of_cash,
        "cap_margin_applied_count": cap_margin_applied_total,
        "timeframe": spec.timeframe,
        "macro_filter": spec.filter_mode,
        "tie_breaker": "volume_24h",
        "universe_funnel": funnel,
        "symbols_scanned_with_closed_2h": len(latest_bar_by_sym),
        "symbols_scanned_with_closed_bar": len(latest_bar_by_sym),
        "forming_bars_discarded": skipped_forming,
        "incomplete_htf_windows_discarded": incomplete_windows,
        "misaligned_1h_bars_discarded": misaligned_1h,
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
    (rdir / "latest_status.json").write_text(
        json.dumps(latest_status, indent=2, sort_keys=True), encoding="utf-8"
    )
    _write_8h_shadow_dashboard(
        path=rdir / "DASHBOARD.md",
        spec=spec,
        now_ms=now_ms,
        last_close_ms=last_close_ms,
        funnel=funnel,
        state=state,
        latest_signals=triggered_candidates,
        profiles=profiles,
        incomplete_windows=incomplete_windows,
        misaligned_1h=misaligned_1h,
        cap_margin_applied_total=cap_margin_applied_total,
    )
    return latest_status
