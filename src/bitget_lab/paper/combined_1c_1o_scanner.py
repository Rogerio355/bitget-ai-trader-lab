"""Scanner multi-ativo read-only para carteira combinada diversificada 1C + 1O (SHORT | 2H).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; zero API keys; zero envio de ordens reais.
- Usa apenas endpoints públicos read-only da Bitget (contratos, tickers, candles 1H/4H e funding).
- Reaproveita integralmente os helpers validados de `c43_scanner.py` sem alterá-lo.
- Regra de alocação: máx. 2 posições globais por perfil, sendo:
  * máx. 1 posição da família `CANDLES` (`C43_SHORT_2R` ou `C09_SHORT_2R`, prioridade `prio_C43`)
  * máx. 1 posição da família `OSCILLATOR` (`S43_SHORT_ATR2R`)
- Ordenação causal: `(-volume_24h_usdt, arm_priority, symbol)` com `4H_EMA200_CAUSAL`.
- Lookback 1H padrão = 600h (300 barras 2H fechadas) para convergência da EMA(200) 2H do S43.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import AccountProfile
from bitget_lab.data import BitgetPublicClient, aggregate_1h_to_2h
from bitget_lab.engine import FundingEvent, OHLCVBar
from bitget_lab.indicators import atr
from bitget_lab.paper.c43_scanner import (
    FOUR_HOURS_MS,
    ONE_HOUR_MS,
    PAPER_2H_ARMS_BY_ID,
    TWO_HOURS_MS,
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
from bitget_lab.research.batch4_market_wide import _generate_filtered_signals
from bitget_lab.research.batch4_universe_probe import _safe_float
from bitget_lab.risk import (
    CostModelConfig,
    compute_initial_stop_price,
    compute_r_target_price,
    size_position,
)

COMBINED_STRATEGY_ID = "COMBINED_1C_1O_SHORT_2R"
COMBINED_ARMS: tuple[str, ...] = ("C43_SHORT_2R", "C09_SHORT_2R", "S43_SHORT_ATR2R")
ARM_FAMILY: dict[str, str] = {
    "C43_SHORT_2R": "CANDLES",
    "C09_SHORT_2R": "CANDLES",
    "S43_SHORT_ATR2R": "OSCILLATOR",
}
ARM_PRIORITY_C43: dict[str, int] = {
    "C43_SHORT_2R": 0,
    "C09_SHORT_2R": 1,
    "S43_SHORT_ATR2R": 2,
}
FAMILY_CAPS: dict[str, int] = {"CANDLES": 1, "OSCILLATOR": 1}


@dataclass(frozen=True)
class PaperCombined1C1OSettings:
    """Configurações do 4º scanner independente (carteira combinada 1C + 1O, SHORT 2H)."""

    state_dir: Path = Path("state/paper_combined_1c_1o_2h")
    reports_dir: Path = Path("reports/paper_combined_1c_1o_2h")
    min_volume_24h_usdt: float = 1_000_000.0
    max_effective_min_notional_usdt: float = 5.0
    lookback_1h_hours: int = 600  # 300 barras 2H fechadas (EMA200 2H para S43)
    lookback_4h_days: int = 45  # ~270 barras 4H fechadas (EMA200 4H causal)
    request_interval_seconds: float = 0.08
    max_symbols_override: int | None = None

    def as_universe_settings(self) -> Paper2HScannerSettings:
        return Paper2HScannerSettings(
            state_dir=self.state_dir,
            reports_dir=self.reports_dir,
            arm_id="C43_SHORT_2R",
            min_volume_24h_usdt=self.min_volume_24h_usdt,
            max_effective_min_notional_usdt=self.max_effective_min_notional_usdt,
            lookback_1h_hours=self.lookback_1h_hours,
            lookback_4h_days=self.lookback_4h_days,
            request_interval_seconds=self.request_interval_seconds,
            max_symbols_override=self.max_symbols_override,
        )


def _write_combined_dashboard_markdown(
    *,
    path: Path,
    now_ms: int,
    last_closed_2h_close_ms: int,
    funnel: dict[str, int],
    state: dict[str, Any],
    latest_signals: Sequence[dict[str, Any]],
    profiles: Sequence[AccountProfile],
) -> None:
    lines: list[str] = [
        f"# Paper Trading Scanner — `{COMBINED_STRATEGY_ID} | 2H` (Read-Only)",
        "",
        f"- **Última atualização (UTC):** `{_iso(now_ms)}`",
        f"- **Último candle 2H fechado avaliado (UTC):** `{_iso(last_closed_2h_close_ms)}`",
        f"- **Ciclos concluídos:** `{state['cycles_completed']}`",
        (
            "- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` "
            "(somente leitura, zero ordens reais)"
        ),
        (
            "- **Regra de alocação:** máx. `2` posições globais — máx. `1` `CANDLES` "
            "(`C43_SHORT_2R` > `C09_SHORT_2R`) + máx. `1` `OSCILLATOR` (`S43_SHORT_ATR2R`)"
        ),
        "- **Filtro / Desempate:** `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h` (`prio_C43`)",
        (
            f"- **Universo dinâmico:** `{funnel['eligible_dynamic_universe']}` moedas elegíveis "
            f"(de `{funnel['total_active_usdt_futures']}` contratos ativos; "
            f"`vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)"
        ),
        f"- **State SHA-256:** `{state['state_sha256'][:16]}...`",
        "",
        "## Evolução das 3 Bancas Virtuais (1C + 1O = Máx. 2 Posições)",
        "",
        (
            "| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades (`C43/C09/S43`) | "
            "Win Rate | Max DD | Slots (`C / O`) | Funding Real | Taxas + Slip | Liq. |"
        ),
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for p in profiles:
        ps = state["profiles"][p.id]
        open_margin = sum(float(op["margin_usdt"]) for op in ps["open_positions"])
        equity = float(ps["cash_usdt"]) + open_margin
        ret_pct = 100.0 * (equity - p.capital_usdt) / p.capital_usdt
        n_tr = int(ps["closed_trades_count"])
        wr = (100.0 * int(ps["winning_trades_count"]) / n_tr) if n_tr > 0 else 0.0
        costs_tot = float(ps["total_fees_usdt"]) + float(ps["total_slippage_usdt"])
        arm_cnt = ps.get("arm_trade_counts", {})
        c_open = sum(1 for op in ps["open_positions"] if op.get("family") == "CANDLES")
        o_open = sum(1 for op in ps["open_positions"] if op.get("family") == "OSCILLATOR")
        lines.append(
            f"| `{p.id}` | US\\$ {p.capital_usdt:.2f} | US\\$ {equity:.2f} | "
            f"{ret_pct:+.2f}% | {n_tr} (`{arm_cnt.get('C43_SHORT_2R', 0)}/"
            f"{arm_cnt.get('C09_SHORT_2R', 0)}/{arm_cnt.get('S43_SHORT_ATR2R', 0)}`) | "
            f"{wr:.1f}% | {float(ps['max_drawdown_pct']):.2f}% | {c_open}/1 + {o_open}/1 | "
            f"{float(ps['total_real_funding_usdt']):+.4f} | {costs_tot:.4f} | "
            f"{int(ps['liquidations_count'])} |"
        )

    lines.extend(["", "## Posições Abertas Atualmente", ""])
    any_open = False
    for p in profiles:
        ps = state["profiles"][p.id]
        for op in ps["open_positions"]:
            any_open = True
            lines.append(
                f"- **`{p.id}`** | `{op['symbol']}` **SHORT** "
                f"(`{op.get('arm_id', '?')}` / `{op.get('family', '?')}`) | "
                f"entrada `{op['entry_price']:.6g}` em `{_iso(op['entry_ts'])}` | "
                f"qty `{op['qty']}` | stop `{op['stop_price']:.6g}` | "
                f"alvo `{op['target_price']:.6g}` | liq `{op['liq_price']:.6g}`"
            )
    if not any_open:
        lines.append("- Nenhuma posição aberta neste fechamento 2H.")

    lines.extend(
        ["", "## Sinais Detectados Neste Candle 2H (Top 15 por `volume_24h`, `prio_C43`)", ""]
    )
    if latest_signals:
        lines.append(
            "| Rank | Braço | Família | Símbolo | Volume 24h (US\\$) | Close 2H | ATR(14) |"
        )
        lines.append("|---:|---|---|---|---:|---:|---:|")
        for idx, s in enumerate(latest_signals[:15], start=1):
            lines.append(
                f"| {idx} | `{s['arm_id']}` | `{s['family']}` | `{s['symbol']}` | "
                f"{s['volume_24h_usdt']:,.0f} | {s['bar_close']:.6g} | {s['atr14']:.6g} |"
            )
    else:
        lines.append("- Nenhum sinal (`C43`/`C09`/`S43` + `4H_EMA200_CAUSAL`) neste candle 2H.")

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_paper_combined_1c_1o_cycle(
    *,
    settings: PaperCombined1C1OSettings,
    now_utc_ms: int | None = None,
    client: BitgetPublicClient | None = None,
    cost_model: CostModelConfig | None = None,
) -> dict[str, Any]:
    """Executa um ciclo barra-a-barra da carteira combinada 1C + 1O em paper trading."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False (paper trading read-only).")

    now_ms = now_utc_ms or int(datetime.now(tz=UTC).timestamp() * 1000)
    last_closed_2h_close_ms = (now_ms // TWO_HOURS_MS) * TWO_HOURS_MS
    profiles = build_paper_observation_profiles()
    costs = cost_model or CostModelConfig()
    slip_bps = costs.slippage_bps + 0.5 * costs.spread_bps

    state = load_or_init_scanner_state(
        settings.state_dir, profiles, strategy_id=COMBINED_STRATEGY_ID
    )
    for p in profiles:
        state["profiles"][p.id].setdefault("arm_trade_counts", {})

    api = client or BitgetPublicClient(request_interval_seconds=settings.request_interval_seconds)
    contracts_map, tickers_by_sym, funnel = discover_eligible_universe(
        api, settings.as_universe_settings()
    )

    open_syms_needed: set[str] = {
        str(op["symbol"]).upper()
        for p in profiles
        for op in state["profiles"][p.id]["open_positions"]
    }
    all_symbols_to_scan = sorted(set(contracts_map.keys()) | open_syms_needed)

    start_1h_ms = last_closed_2h_close_ms - settings.lookback_1h_hours * ONE_HOUR_MS
    start_4h_ms = last_closed_2h_close_ms - settings.lookback_4h_days * 24 * ONE_HOUR_MS

    latest_2h_bar_by_sym: dict[str, OHLCVBar] = {}
    triggered_candidates: list[dict[str, Any]] = []
    skipped_forming_bars_total = 0

    for sym in all_symbols_to_scan:
        if sym not in contracts_map:
            continue
        try:
            raw_1h_mkt, _ = api.fetch_candles(
                symbol=sym,
                timeframe="1H",
                start_ms=start_1h_ms,
                end_ms=last_closed_2h_close_ms + ONE_HOUR_MS,
                is_mark_price=False,
                use_cache=False,
            )
            raw_1h_mark, _ = api.fetch_candles(
                symbol=sym,
                timeframe="1H",
                start_ms=start_1h_ms,
                end_ms=last_closed_2h_close_ms + ONE_HOUR_MS,
                is_mark_price=True,
                use_cache=False,
            )
            raw_4h_mkt, _ = api.fetch_candles(
                symbol=sym,
                timeframe="4H",
                start_ms=start_4h_ms,
                end_ms=last_closed_2h_close_ms + FOUR_HOURS_MS,
                is_mark_price=False,
                use_cache=False,
            )
        except Exception:
            continue

        closed_1h_mkt = _filter_strictly_closed(raw_1h_mkt, last_closed_2h_close_ms)
        closed_1h_mark = _filter_strictly_closed(raw_1h_mark, last_closed_2h_close_ms)
        closed_4h_mkt = _filter_strictly_closed(raw_4h_mkt, last_closed_2h_close_ms)
        skipped_forming_bars_total += (
            (len(raw_1h_mkt) - len(closed_1h_mkt))
            + (len(raw_1h_mark) - len(closed_1h_mark))
            + (len(raw_4h_mkt) - len(closed_4h_mkt))
        )

        mkt_2h, _ = aggregate_1h_to_2h(closed_1h_mkt)
        mark_2h, _ = aggregate_1h_to_2h(closed_1h_mark)
        bars_2h = _merge_mark_into_2h(mkt_2h, mark_2h)
        if len(bars_2h) < 16:
            continue

        last_bar = bars_2h[-1]
        if last_bar.close_timestamp_ms != last_closed_2h_close_ms:
            continue
        latest_2h_bar_by_sym[sym] = last_bar

        atr14_vals = atr(
            [b.high for b in bars_2h],
            [b.low for b in bars_2h],
            [b.close for b in bars_2h],
            14,
        )
        last_idx = len(bars_2h) - 1
        atr_val = atr14_vals[last_idx]
        if not math.isfinite(atr_val) or atr_val <= 0.0:
            continue
        vol_24h = sum(max(0.0, b.volume * b.close) for b in bars_2h[-12:])
        tk = tickers_by_sym.get(sym, {})

        for arm_id in COMBINED_ARMS:
            min_bars = 201 if arm_id == "S43_SHORT_ATR2R" else 16
            if len(bars_2h) < min_bars:
                continue
            entries, _ = _generate_filtered_signals(
                PAPER_2H_ARMS_BY_ID[arm_id], bars_2h, closed_4h_mkt
            )
            if not any(e.signal_bar_index == last_idx for e in entries):
                continue
            triggered_candidates.append(
                {
                    "cycle_2h_close_utc": _iso(last_closed_2h_close_ms),
                    "arm_id": arm_id,
                    "family": ARM_FAMILY[arm_id],
                    "arm_priority": ARM_PRIORITY_C43[arm_id],
                    "symbol": sym,
                    "volume_24h_usdt": round(vol_24h, 2),
                    "bar_close": last_bar.close,
                    "bar_mark_close": last_bar.mark_close or last_bar.close,
                    "atr14": round(atr_val, 8),
                    "observed_last_px": _safe_float(tk.get("lastPr"), last_bar.close),
                    "observed_mark_px": _safe_float(
                        tk.get("markPrice"), last_bar.mark_close or last_bar.close
                    ),
                }
            )

    # Ordenação causal: (-volume_24h_usdt, prio_C43, symbol)
    triggered_candidates.sort(
        key=lambda x: (-float(x["volume_24h_usdt"]), int(x["arm_priority"]), str(x["symbol"]))
    )

    prev_processed = state.get("last_processed_2h_close_ms")
    already_processed = (
        prev_processed is not None and int(prev_processed) >= last_closed_2h_close_ms
    )

    real_funding_by_sym: dict[str, tuple[FundingEvent, ...]] = {}
    if not already_processed:
        for sym in sorted(open_syms_needed):
            try:
                real_funding_by_sym[sym] = api.fetch_funding_history(
                    symbol=sym,
                    start_ms=last_closed_2h_close_ms - 24 * ONE_HOUR_MS,
                    end_ms=last_closed_2h_close_ms + 1,
                    use_cache=False,
                )
            except Exception:
                real_funding_by_sym[sym] = ()

    new_closed_trade_rows: list[dict[str, Any]] = []
    reconciliation_rows: list[dict[str, Any]] = []

    if not already_processed:
        for p in profiles:
            ps = state["profiles"][p.id]
            still_open: list[dict[str, Any]] = []

            # 1. Atualiza posições abertas (funding real + liquidação/stop/alvo conservador)
            for op in ps["open_positions"]:
                sym = str(op["symbol"])
                bar = latest_2h_bar_by_sym.get(sym)
                contract = contracts_map.get(sym)
                if bar is None or contract is None:
                    still_open.append(op)
                    continue

                last_f_ts = int(op.get("last_funding_ts_applied", op["entry_ts"]))
                f_delta = 0.0
                f_events_cnt = 0
                ref_px = bar.mark_close or bar.close
                for fev in real_funding_by_sym.get(sym, ()):
                    if last_f_ts < fev.timestamp_ms <= bar.close_timestamp_ms:
                        f_delta += float(op["qty"]) * ref_px * fev.rate
                        f_events_cnt += 1
                        last_f_ts = max(last_f_ts, fev.timestamp_ms)
                op["last_funding_ts_applied"] = last_f_ts
                op["accrued_funding_usdt"] = float(op.get("accrued_funding_usdt", 0.0)) + f_delta
                ps["total_real_funding_usdt"] = round(
                    float(ps["total_real_funding_usdt"]) + f_delta, 6
                )
                ps["real_funding_events_applied"] = (
                    int(ps["real_funding_events_applied"]) + f_events_cnt
                )

                m_high = bar.mark_high if bar.mark_high is not None else bar.high
                hit_liq = m_high >= float(op["liq_price"])
                hit_stop = bar.high >= float(op["stop_price"])
                hit_tp = bar.low <= float(op["target_price"])
                ambiguous = hit_stop and hit_tp

                exit_raw: float | None = None
                exit_reason = ""
                if hit_liq:
                    exit_raw = float(op["liq_price"])
                    exit_reason = "LIQUIDATION"
                elif hit_stop:
                    exit_raw = float(op["stop_price"])
                    exit_reason = "STOP_LOSS_AMBIGUOUS" if ambiguous else "STOP_LOSS"
                elif hit_tp:
                    exit_raw = float(op["target_price"])
                    exit_reason = "TAKE_PROFIT"

                tk = tickers_by_sym.get(sym, {})
                obs_last = _safe_float(tk.get("lastPr"), bar.close)
                obs_mark = _safe_float(tk.get("markPrice"), bar.mark_close or bar.close)
                div_bps = 10_000.0 * abs(bar.close - obs_last) / obs_last if obs_last > 0.0 else 0.0
                reconciliation_rows.append(
                    {
                        "cycle_2h_close_utc": _iso(last_closed_2h_close_ms),
                        "profile_id": p.id,
                        "arm_id": str(op.get("arm_id", "")),
                        "family": str(op.get("family", "")),
                        "symbol": sym,
                        "event": exit_reason or "MARK_TO_MARKET",
                        "sim_ref_px": round(exit_raw if exit_raw is not None else bar.close, 8),
                        "observed_last_px": obs_last,
                        "observed_mark_px": obs_mark,
                        "price_divergence_bps": round(div_bps, 2),
                        "real_funding_applied_usdt": round(f_delta, 6),
                        "real_funding_events": f_events_cnt,
                        "ambiguous_bar": ambiguous,
                    }
                )

                if exit_raw is None:
                    still_open.append(op)
                    continue

                if exit_reason == "LIQUIDATION":
                    ps["liquidations_count"] = int(ps["liquidations_count"]) + 1
                exit_px = exit_raw * (1.0 + slip_bps / 10_000.0)
                qty = float(op["qty"])
                gross = (float(op["entry_price"]) - exit_px) * qty
                exit_fee = abs(exit_px * qty) * contract.taker_fee_rate
                slip_est = abs(exit_raw - exit_px) * qty
                accrued_f = float(op.get("accrued_funding_usdt", 0.0))
                net_pnl = gross - float(op["entry_fee"]) - exit_fee + accrued_f

                ps["cash_usdt"] = round(
                    float(ps["cash_usdt"]) + float(op["margin_usdt"]) + net_pnl, 6
                )
                ps["closed_trades_count"] = int(ps["closed_trades_count"]) + 1
                arm_id_op = str(op.get("arm_id", ""))
                ps["arm_trade_counts"][arm_id_op] = (
                    int(ps["arm_trade_counts"].get(arm_id_op, 0)) + 1
                )
                if net_pnl > 0.0:
                    ps["winning_trades_count"] = int(ps["winning_trades_count"]) + 1
                ps["net_realized_pnl_usdt"] = round(float(ps["net_realized_pnl_usdt"]) + net_pnl, 6)
                ps["total_fees_usdt"] = round(
                    float(ps["total_fees_usdt"]) + float(op["entry_fee"]) + exit_fee, 6
                )
                ps["total_slippage_usdt"] = round(float(ps["total_slippage_usdt"]) + slip_est, 6)

                trade_row = {
                    "closed_utc": _iso(bar.close_timestamp_ms),
                    "profile_id": p.id,
                    "arm_id": arm_id_op,
                    "family": str(op.get("family", "")),
                    "symbol": sym,
                    "side": "SHORT",
                    "entry_utc": _iso(int(op["entry_ts"])),
                    "entry_price": round(float(op["entry_price"]), 8),
                    "exit_price": round(exit_px, 8),
                    "qty": qty,
                    "exit_reason": exit_reason,
                    "net_pnl_usdt": round(net_pnl, 6),
                    "r_multiple": round(
                        net_pnl / float(op["risk_usdt"]) if float(op["risk_usdt"]) > 0 else 0.0, 4
                    ),
                    "real_funding_usdt": round(accrued_f, 6),
                    "fees_usdt": round(float(op["entry_fee"]) + exit_fee, 6),
                }
                new_closed_trade_rows.append(trade_row)
                ps["recent_closed_trades"] = (ps["recent_closed_trades"] + [trade_row])[-20:]

            ps["open_positions"] = still_open

            # 2. Avalia novos sinais SHORT com cap 1 CANDLES + 1 OSCILLATOR (máx. 2 globais)
            open_syms = {str(op["symbol"]) for op in ps["open_positions"]}
            fam_open: Counter[str] = Counter(
                str(op.get("family", "")) for op in ps["open_positions"]
            )
            for cand in triggered_candidates:
                sym = str(cand["symbol"])
                arm_id = str(cand["arm_id"])
                fam = str(cand["family"])
                if len(ps["open_positions"]) >= p.max_simultaneous_positions:
                    ps["rejections"]["MAX_POSITIONS_REACHED"] = (
                        int(ps["rejections"].get("MAX_POSITIONS_REACHED", 0)) + 1
                    )
                    continue
                if fam_open[fam] >= FAMILY_CAPS.get(fam, 1):
                    ps["rejections"]["FAMILY_CAP_REACHED"] = (
                        int(ps["rejections"].get("FAMILY_CAP_REACHED", 0)) + 1
                    )
                    continue
                if sym in open_syms:
                    ps["rejections"]["ALREADY_OPEN_SYMBOL"] = (
                        int(ps["rejections"].get("ALREADY_OPEN_SYMBOL", 0)) + 1
                    )
                    continue

                arm = PAPER_2H_ARMS_BY_ID[arm_id]
                contract = contracts_map[sym]
                raw_entry = float(cand["bar_close"])
                entry_px = raw_entry * (1.0 - slip_bps / 10_000.0)
                try:
                    stop_px = compute_initial_stop_price(
                        side="SHORT",
                        entry_price=entry_px,
                        tick_size=contract.tick_size,
                        stop_config=arm.stop_config,
                        atr_value=float(cand["atr14"]),
                    )
                    target_px = compute_r_target_price(
                        side="SHORT",
                        entry_price=entry_px,
                        initial_stop_price=stop_px,
                        r_multiple=arm.target_r_multiple,
                        tick_size=contract.tick_size,
                    )
                except ValueError:
                    ps["rejections"]["INVALID_STOP_LEVEL"] = (
                        int(ps["rejections"].get("INVALID_STOP_LEVEL", 0)) + 1
                    )
                    continue

                cur_equity = float(ps["cash_usdt"]) + sum(
                    float(op["margin_usdt"]) for op in ps["open_positions"]
                )
                open_risk = sum(float(op["risk_usdt"]) for op in ps["open_positions"])
                sizing = size_position(
                    side="SHORT",
                    entry_price=entry_px,
                    stop_price=stop_px,
                    equity_usdt=cur_equity,
                    available_margin_usdt=float(ps["cash_usdt"]),
                    open_positions_count=len(ps["open_positions"]),
                    current_open_risk_usdt=open_risk,
                    profile=p,
                    contract=contract,
                    cost_config=costs,
                    entry_is_maker=False,
                )
                if not sizing.approved:
                    reason = sizing.rejection_reason or "REJECTED"
                    ps["rejections"][reason] = int(ps["rejections"].get(reason, 0)) + 1
                    continue

                entry_fee = abs(entry_px * sizing.qty) * contract.taker_fee_rate
                ps["cash_usdt"] = round(float(ps["cash_usdt"]) - sizing.required_margin_usdt, 6)
                ps["total_slippage_usdt"] = round(
                    float(ps["total_slippage_usdt"]) + abs(entry_px - raw_entry) * sizing.qty, 6
                )
                ps["open_positions"].append(
                    {
                        "arm_id": arm_id,
                        "family": fam,
                        "symbol": sym,
                        "side": "SHORT",
                        "entry_ts": last_closed_2h_close_ms,
                        "last_funding_ts_applied": last_closed_2h_close_ms,
                        "entry_price": round(entry_px, 8),
                        "qty": sizing.qty,
                        "margin_usdt": round(sizing.required_margin_usdt, 6),
                        "stop_price": round(stop_px, 8),
                        "target_price": round(target_px, 8),
                        "liq_price": round(sizing.liquidation_price, 8),
                        "entry_fee": round(entry_fee, 6),
                        "risk_usdt": round(sizing.estimated_risk_usdt, 6),
                        "accrued_funding_usdt": 0.0,
                        "signal_volume_24h_usdt": cand["volume_24h_usdt"],
                    }
                )
                open_syms.add(sym)
                fam_open[fam] += 1

                obs_last = float(cand["observed_last_px"])
                div_bps = 10_000.0 * abs(raw_entry - obs_last) / obs_last if obs_last > 0.0 else 0.0
                reconciliation_rows.append(
                    {
                        "cycle_2h_close_utc": _iso(last_closed_2h_close_ms),
                        "profile_id": p.id,
                        "arm_id": arm_id,
                        "family": fam,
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
        "strategy": COMBINED_STRATEGY_ID,
        "arms": list(COMBINED_ARMS),
        "arm_priority": ARM_PRIORITY_C43,
        "family_caps": FAMILY_CAPS,
        "timeframe": "2H",
        "macro_filter": "4H_EMA200_CAUSAL",
        "tie_breaker": "volume_24h",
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
                "arm_trade_counts": state["profiles"][p.id]["arm_trade_counts"],
                "net_realized_pnl_usdt": state["profiles"][p.id]["net_realized_pnl_usdt"],
                "max_drawdown_pct": state["profiles"][p.id]["max_drawdown_pct"],
                "total_real_funding_usdt": state["profiles"][p.id]["total_real_funding_usdt"],
                "rejections": state["profiles"][p.id]["rejections"],
            }
            for p in profiles
        },
    }
    (settings.reports_dir / "latest_status.json").write_text(
        json.dumps(latest_status, indent=2, sort_keys=True), encoding="utf-8"
    )
    _write_combined_dashboard_markdown(
        path=settings.reports_dir / "DASHBOARD.md",
        now_ms=now_ms,
        last_closed_2h_close_ms=last_closed_2h_close_ms,
        funnel=funnel,
        state=state,
        latest_signals=triggered_candidates,
        profiles=profiles,
    )
    return latest_status
