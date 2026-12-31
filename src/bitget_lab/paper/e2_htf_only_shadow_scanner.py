"""Scanner shadow independente read-only — E2_HTF_ONLY (Lote Empírico 20).

15º scanner multi-ativo em Paper Trading SOMENTE LEITURA (LIVE_TRADING_ENABLED = False).
Totalmente isolado dos 14 workflows já ativos e das branches paper-state/* existentes.

3 componentes disputando os mesmos 2 slots globais e a mesma banca (tie_breaker="volume_24h"):
1. C05_LONG_HYBRID | 4H (LONG,           hybrid_p50_2_0r_be_trail, 4H_EMA200_CAUSAL)
2. S32_LS_HYBRID   | 6H (LONG_AND_SHORT, hybrid_p50_2_0r_be_trail, 4H_EMA200_CAUSAL)
3. S14_LS_2R       | 6H (LONG_AND_SHORT, fixed_2_0r,               4H_EMA200_CAUSAL)

Perfis de observação (chaves canônicas compatíveis com `unified_dashboard.py`):
- reference_50_5x_1pct (US$ 50, risco 1.0%, 5x, max_total_open_risk_pct = 2.0%)
- reference_50_5x      [alias: reference_50_5x_2pct] (US$ 50, risco 2.0%, 5x, max=4.0%)
- reference_20_5x      [alias: reference_20_5x_2pct] (US$ 20, risco 2.0%, 5x, max=4.0%)

Cron UTC: "33 */2 * * *" (MDC de 4H e 6H é 2H -> captura os fechamentos 00/04/06/08/12/16/18/20Z
sem atrasar barras 6H nem colidir com os minutos 02/32, 05, 07/37, 10, 12/42, 15, 20, 22, 25, 30,
35, 40, 45, 50 e 55).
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
from bitget_lab.indicators import atr, ema, sma
from bitget_lab.paper.c43_scanner import (
    FOUR_HOURS_MS,
    ONE_HOUR_MS,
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
from bitget_lab.paper.s60_scanner import _fetch_funding_between
from bitget_lab.research.batch11_exits import ExitModeSpec
from bitget_lab.research.batch13_bidirectional import apply_causal_filter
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

E2_SCANNER_ID = "E2_HTF_ONLY_SHADOW"
E2_CRON_UTC = "33 */2 * * *"
E2_BRANCH = "paper-state/e2-htf-only-shadow"
E2_STATE_DIR = "state/paper_e2_htf_only_shadow"
E2_REPORTS_DIR = "reports/paper_e2_htf_only_shadow"
E2_LOOKBACK_1H_HOURS = 1800  # 900x 2H | 450x 4H | 300x 6H (75d -> SMA200/EMA200 sem NaN)

PROFILE_ALIASES: dict[str, str] = {
    "reference_50_5x_1pct": "reference_50_5x_1pct",
    "reference_50_5x": "reference_50_5x_2pct",
    "reference_20_5x": "reference_20_5x_2pct",
}

_FIXED_2R = ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0)
_HYB_2R = ExitModeSpec(
    "hybrid_p50_2_0r_be_trail",
    "4_hybrid",
    "Híbrido 50% 2.0R + BE + Trail 2.0x",
    target_r_multiple=None,
    partial_exit_r_multiple=2.0,
    partial_exit_fraction=0.5,
    move_stop_to_breakeven_on_partial=True,
    trailing_atr_multiplier=2.0,
)


@dataclass(frozen=True)
class EnsembleComponentSpec:
    component_id: str
    strategy_id: str
    timeframe: Literal["4H", "6H"]
    hours_per_bar: int
    side_mode: SideMode
    exit_mode: ExitModeSpec
    min_bars: int
    convergence_check: Literal["none", "sma200", "ema200"]


E2_COMPONENTS: tuple[EnsembleComponentSpec, ...] = (
    EnsembleComponentSpec(
        component_id="C05_LONG_HYBRID",
        strategy_id="C05",
        timeframe="4H",
        hours_per_bar=4,
        side_mode="LONG",
        exit_mode=_HYB_2R,
        min_bars=210,
        convergence_check="ema200",
    ),
    EnsembleComponentSpec(
        component_id="S32_LS_HYBRID",
        strategy_id="S32",
        timeframe="6H",
        hours_per_bar=6,
        side_mode="LONG_AND_SHORT",
        exit_mode=_HYB_2R,
        min_bars=210,
        convergence_check="sma200",
    ),
    EnsembleComponentSpec(
        component_id="S14_LS_2R",
        strategy_id="S14",
        timeframe="6H",
        hours_per_bar=6,
        side_mode="LONG_AND_SHORT",
        exit_mode=_FIXED_2R,
        min_bars=210,
        convergence_check="ema200",
    ),
)

_COMPONENTS_MAP: dict[str, EnsembleComponentSpec] = {c.component_id: c for c in E2_COMPONENTS}


def _converged(bars: tuple[OHLCVBar, ...], check: str) -> bool:
    if len(bars) < 200:
        return False
    closes = [b.close for b in bars]
    if check == "sma200":
        return math.isfinite(sma(closes, 200)[-1])
    if check == "ema200":
        return math.isfinite(ema(closes, 200)[-1])
    return True


def _ensure_attribution_state(ps: dict[str, Any]) -> None:
    sa = ps.setdefault("strategy_attribution", {})
    for c in E2_COMPONENTS:
        sa.setdefault(
            c.component_id,
            {"closed_count": 0, "wins": 0, "net_pnl_usdt": 0.0, "funding_usdt": 0.0},
        )
    side_a = ps.setdefault("side_attribution", {})
    for sd in ("LONG", "SHORT"):
        side_a.setdefault(
            sd,
            {"closed_count": 0, "wins": 0, "net_pnl_usdt": 0.0, "funding_usdt": 0.0},
        )


def _compute_attribution_snapshot(state: dict[str, Any], profiles: list[Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for p in profiles:
        ps = state["profiles"][p.id]
        _ensure_attribution_state(ps)
        open_by_comp = {c.component_id: 0 for c in E2_COMPONENTS}
        open_by_side = {"LONG": 0, "SHORT": 0}
        for op in ps["open_positions"]:
            cid = str(op.get("component_id", "UNKNOWN"))
            if cid in open_by_comp:
                open_by_comp[cid] += 1
            sd = str(op.get("side", "SHORT"))
            if sd in open_by_side:
                open_by_side[sd] += 1
        out[p.id] = {
            "alias": PROFILE_ALIASES.get(p.id, p.id),
            "by_strategy": {
                c.component_id: {
                    "open_count": open_by_comp[c.component_id],
                    **ps["strategy_attribution"][c.component_id],
                }
                for c in E2_COMPONENTS
            },
            "by_side": {
                sd: {
                    "open_count": open_by_side[sd],
                    **ps["side_attribution"][sd],
                }
                for sd in ("LONG", "SHORT")
            },
        }
    return out


def _write_e2_dashboard(
    *,
    path: Path,
    now_ms: int,
    last_close_ms: int,
    funnel: dict[str, Any],
    state: dict[str, Any],
    latest_signals: list[dict[str, Any]],
    profiles: list[Any],
    incomplete_windows: dict[str, int],
    misaligned_1h: int,
    nan_skipped: int,
    attribution: dict[str, Any],
) -> None:
    ordered_profiles = sorted(
        profiles,
        key=lambda x: {"reference_50_5x_1pct": 0, "reference_50_5x": 1, "reference_20_5x": 2}.get(
            x.id, 9
        ),
    )
    lines = [
        f"# Paper Trading Shadow Scanner — `{E2_SCANNER_ID}` (Read-Only)",
        "",
        f"- **Atualizado em (UTC):** `{_iso(now_ms)}`",
        f"- **Último candle `2H` (clock mestre) fechado (UTC):** `{_iso(last_close_ms)}`",
        "- **Componentes (mesmos 2 slots globais):** `C05_LONG_HYBRID | 4H`, "
        "`S32_LS_HYBRID | 6H`, `S14_LS_2R | 6H`",
        "- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h` | "
        "**Execução:** `taker_taker`",
        f"- **Lookback 1H:** `{E2_LOOKBACK_1H_HOURS}h` (900x 2H, 450x 4H, 300x 6H -> "
        f"SMA200/EMA200 sem NaN; puladas NaN: `{nan_skipped}`)",
        f"- **Incompletas desc.:** `{incomplete_windows}` | **1H desalinhadas:** `{misaligned_1h}`",
        f"- **Cron UTC:** `{E2_CRON_UTC}` | **Branch:** `{E2_BRANCH}`",
        "- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)",
        f"- **Ciclos concluídos:** `{state.get('cycles_completed', 0)}`",
        f"- **SHA-256 estado:** `{state.get('state_sha256', '')}`",
        "",
        "## Funil de Universo Dinâmico",
        f"- Contratos USDT-FUTURES ativos: `{funnel.get('total_active_usdt_futures', 0)}`",
        f"- Perpétuos cripto limpos: `{funnel.get('clean_crypto_perpetuals', 0)}`",
        f"- Vol 24h >= US\\$ 1M: `{funnel.get('vol_24h_ge_1m', 0)}`",
        f"- Elegíveis (vol 24h >= US\\$ 1M e min_notional <= US\\$ 5,00): "
        f"`{funnel.get('eligible_dynamic_universe', 0)}`",
        "",
        "## Perfis de Observação (máx. 2 posições simultâneas, `5x`, `taker_taker`)",
        "",
        "| Perfil (Alias) | Capital | Risco | Equity | Ret. Líq. | Abertas | Fechados | "
        "Funding | Max DD | Liq. |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for p in ordered_profiles:
        ps = state["profiles"][p.id]
        op_margin = sum(float(op["margin_usdt"]) for op in ps["open_positions"])
        eq = float(ps["cash_usdt"]) + op_margin
        ret = 100.0 * (eq - p.capital_usdt) / p.capital_usdt
        alias = PROFILE_ALIASES.get(p.id, p.id)
        label = f"`{p.id}`" if alias == p.id else f"`{p.id}` (`{alias}`)"
        lines.append(
            f"| {label} | US\\$ {p.capital_usdt:.2f} | {p.max_risk_per_trade_pct:.1f}% | "
            f"US\\$ {eq:.2f} | {ret:+.2f}% | "
            f"{len(ps['open_positions'])}/{p.max_simultaneous_positions} | "
            f"{ps['closed_trades_count']} | {float(ps['total_real_funding_usdt']):+.4f} | "
            f"{float(ps['max_drawdown_pct']):.2f}% | {ps['liquidations_count']} |"
        )

    lines.extend(["", "## Atribuição por Estratégia (`C05` / `S32` / `S14`)", ""])
    lines.append(
        "| Perfil | Componente | Abertas | Fechados | Wins | PnL Líq. (US\\$) | Funding (US\\$) |"
    )
    lines.append("|---|---|---:|---:|---:|---:|---:|")
    for p in ordered_profiles:
        by_s = attribution[p.id]["by_strategy"]
        for c in E2_COMPONENTS:
            st = by_s[c.component_id]
            lines.append(
                f"| `{p.id}` | `{c.component_id}` | {st['open_count']} | {st['closed_count']} | "
                f"{st['wins']} | {float(st['net_pnl_usdt']):+.4f} | "
                f"{float(st['funding_usdt']):+.4f} |"
            )

    lines.extend(["", "## Separação `LONG` vs `SHORT`", ""])
    lines.append(
        "| Perfil | Lado | Abertas | Fechados | Wins | PnL Líq. (US\\$) | Funding (US\\$) |"
    )
    lines.append("|---|---|---:|---:|---:|---:|---:|")
    for p in ordered_profiles:
        by_sd = attribution[p.id]["by_side"]
        for sd in ("LONG", "SHORT"):
            st = by_sd[sd]
            lines.append(
                f"| `{p.id}` | `{sd}` | {st['open_count']} | {st['closed_count']} | "
                f"{st['wins']} | {float(st['net_pnl_usdt']):+.4f} | "
                f"{float(st['funding_usdt']):+.4f} |"
            )

    lines.extend(["", f"## Sinais no último ciclo `{_iso(last_close_ms)}` ({len(latest_signals)})"])
    lines.append("")
    if latest_signals:
        lines.append("| Componente | TF | Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |")
        lines.append("|---|---|---|---|---:|---:|---:|")
        for s in latest_signals[:20]:
            lines.append(
                f"| `{s['component_id']}` | `{s['timeframe']}` | `{s['symbol']}` | "
                f"`{s['side']}` | {s['bar_close']} | {s['atr14']} | "
                f"{s['volume_24h_usdt']:.0f} |"
            )
    else:
        lines.append("_Nenhum sinal acionado neste ciclo._")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_e2_htf_only_shadow_cycle(
    *,
    state_dir: Path | None = None,
    reports_dir: Path | None = None,
    now_utc_ms: int | None = None,
    client: BitgetPublicClient | None = None,
    cost_model: CostModelConfig | None = None,
    max_symbols_override: int | None = None,
    min_volume_24h_usdt: float = 1_000_000.0,
    max_effective_min_notional_usdt: float = 5.0,
    request_interval_seconds: float = 0.08,
) -> dict[str, Any]:
    """Executa um ciclo causal read-only do ensemble shadow E2_HTF_ONLY."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False (paper trading read-only).")

    sdir = state_dir or Path(E2_STATE_DIR)
    rdir = reports_dir or Path(E2_REPORTS_DIR)
    now_ms = now_utc_ms or int(datetime.now(tz=UTC).timestamp() * 1000)
    last_close_ms = (now_ms // TWO_HOURS_MS) * TWO_HOURS_MS

    profiles = build_paper_observation_profiles()
    costs = cost_model or CostModelConfig()
    slip_rate = (costs.slippage_bps + 0.5 * costs.spread_bps) / 10_000.0

    state = load_or_init_scanner_state(sdir, profiles, strategy_id=E2_SCANNER_ID)
    for p in profiles:
        _ensure_attribution_state(state["profiles"][p.id])

    api = client or BitgetPublicClient(request_interval_seconds=request_interval_seconds)
    base_settings = Paper2HScannerSettings(
        state_dir=sdir,
        reports_dir=rdir,
        arm_id=E2_SCANNER_ID,
        lookback_1h_hours=E2_LOOKBACK_1H_HOURS,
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

    start_ms = last_close_ms - E2_LOOKBACK_1H_HOURS * ONE_HOUR_MS
    start_4h_ms = last_close_ms - (E2_LOOKBACK_1H_HOURS // 4) * FOUR_HOURS_MS

    latest_2h_by_sym: dict[str, OHLCVBar] = {}
    atr_by_sym_tf: dict[tuple[str, str], float] = {}
    closed_tf_today: dict[tuple[str, str], bool] = {}
    triggered_candidates: list[dict[str, Any]] = []
    skipped_forming = 0
    incomplete_windows = {"2H": 0, "4H": 0, "6H": 0}
    misaligned_1h = 0
    nan_skipped = 0

    for sym in scan_syms:
        if sym not in contracts_map:
            continue
        try:
            raw_mkt, _ = api.fetch_candles(
                symbol=sym, timeframe="1H", start_ms=start_ms,
                end_ms=last_close_ms + ONE_HOUR_MS, use_cache=False,
            )
            raw_mark, _ = api.fetch_candles(
                symbol=sym, timeframe="1H", start_ms=start_ms,
                end_ms=last_close_ms + ONE_HOUR_MS, is_mark_price=True, use_cache=False,
            )
            cl_mkt = _filter_strictly_closed(raw_mkt, last_close_ms)
            cl_mark = _filter_strictly_closed(raw_mark, last_close_ms)
            skipped_forming += (len(raw_mkt) - len(cl_mkt)) + (len(raw_mark) - len(cl_mark))

            b2_mkt, r2 = aggregate_1h_to_htf(cl_mkt, hours=2)
            b2_mk, _ = aggregate_1h_to_htf(cl_mark, hours=2)
            bars_2h = _merge_mark_into_2h(b2_mkt, b2_mk)

            b4_mkt, r4 = aggregate_1h_to_htf(cl_mkt, hours=4)
            b4_mk, _ = aggregate_1h_to_htf(cl_mark, hours=4)
            bars_4h = _merge_mark_into_2h(b4_mkt, b4_mk)

            b6_mkt, r6 = aggregate_1h_to_htf(cl_mkt, hours=6)
            b6_mk, _ = aggregate_1h_to_htf(cl_mark, hours=6)
            bars_6h = _merge_mark_into_2h(b6_mkt, b6_mk)

            incomplete_windows["2H"] += r2.discarded_incomplete_windows
            incomplete_windows["4H"] += r4.discarded_incomplete_windows
            incomplete_windows["6H"] += r6.discarded_incomplete_windows
            misaligned_1h += r2.discarded_misaligned_bars

            raw_4h, _ = api.fetch_candles(
                symbol=sym, timeframe="4H", start_ms=start_4h_ms,
                end_ms=last_close_ms + FOUR_HOURS_MS, use_cache=False,
            )
            cl_4h = tuple(_filter_strictly_closed(raw_4h, last_close_ms))
            skipped_forming += len(raw_4h) - len(cl_4h)
        except Exception:
            continue

        if not bars_2h or bars_2h[-1].close_timestamp_ms != last_close_ms:
            continue
        latest_2h_by_sym[sym] = bars_2h[-1]

        if not _converged(cl_4h, "ema200"):
            nan_skipped += 1
            continue

        bars_by_tf: dict[str, tuple[OHLCVBar, ...]] = {"4H": bars_4h, "6H": bars_6h}
        for comp in E2_COMPONENTS:
            brs = bars_by_tf[comp.timeframe]
            if len(brs) < comp.min_bars:
                continue
            if brs[-1].close_timestamp_ms != last_close_ms:
                continue
            closed_tf_today[(sym, comp.timeframe)] = True
            if not _converged(brs, comp.convergence_check):
                nan_skipped += 1
                continue
            av = atr([b.high for b in brs], [b.low for b in brs], [b.close for b in brs], 14)
            last_atr = av[-1]
            if not math.isfinite(last_atr) or last_atr <= 0.0:
                continue
            atr_by_sym_tf[(sym, comp.timeframe)] = last_atr

            raw_e, _ = generate_strategy_signals(
                strategy_id=comp.strategy_id,
                bars=brs,
                side_mode=comp.side_mode,
                stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                exit_config=ExitManagementConfig(target_r_multiple=2.0, allow_signal_exit=False),
            )
            filt_e = apply_causal_filter(raw_e, brs, cl_4h, "4H_EMA200_CAUSAL")
            last_idx = len(brs) - 1
            fired = [e for e in filt_e if e.signal_bar_index == last_idx]
            if not fired:
                continue

            tkr = tickers_by_sym.get(sym, {})
            vol_24h = float(tkr.get("usdtVolume", 0.0) or 0.0)
            sig = fired[-1]
            triggered_candidates.append(
                {
                    "cycle_close_utc": _iso(last_close_ms),
                    "component_id": comp.component_id,
                    "strategy_id": comp.strategy_id,
                    "timeframe": comp.timeframe,
                    "exit_mode": comp.exit_mode.mode_id,
                    "symbol": sym,
                    "side": sig.side,
                    "stop_mode": sig.stop_config.mode,
                    "explicit_stop_price": sig.explicit_stop_price,
                    "volume_24h_usdt": round(vol_24h, 2),
                    "bar_open_utc": _iso(brs[-1].timestamp_ms),
                    "bar_close": brs[-1].close,
                    "atr14": round(last_atr, 8),
                }
            )

    # Desempate causal global: maior volume 24h, depois símbolo, depois componente
    triggered_candidates.sort(
        key=lambda r: (-float(r["volume_24h_usdt"]), str(r["symbol"]), str(r["component_id"]))
    )

    prev_processed = int(state.get("last_processed_2h_close_ms") or 0)
    already_processed = prev_processed == last_close_ms
    new_closed_rows: list[dict[str, Any]] = []
    recon_rows: list[dict[str, Any]] = []

    if not already_processed:
        for p in profiles:
            ps = state["profiles"][p.id]
            _ensure_attribution_state(ps)
            still_open: list[dict[str, Any]] = []
            for op in ps["open_positions"]:
                sym = str(op["symbol"])
                side: Literal["LONG", "SHORT"] = str(op.get("side", "SHORT"))  # type: ignore[assignment]
                cid = str(op.get("component_id", "C05_LONG_HYBRID"))
                comp = _COMPONENTS_MAP.get(cid, E2_COMPONENTS[0])
                exit_cfg = comp.exit_mode.to_exit_config(comp.timeframe)
                bar = latest_2h_by_sym.get(sym)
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
                    ps["strategy_attribution"][cid]["funding_usdt"] = round(
                        float(ps["strategy_attribution"][cid]["funding_usdt"]) + new_fund, 6
                    )
                    ps["side_attribution"][side]["funding_usdt"] = round(
                        float(ps["side_attribution"][side]["funding_usdt"]) + new_fund, 6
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
                        ps["strategy_attribution"][cid]["net_pnl_usdt"] = round(
                            float(ps["strategy_attribution"][cid]["net_pnl_usdt"]) + net_p, 6
                        )
                        ps["side_attribution"][side]["net_pnl_usdt"] = round(
                            float(ps["side_attribution"][side]["net_pnl_usdt"]) + net_p, 6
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
                    if (
                        exit_cfg.trailing_atr_multiplier is not None
                        and closed_tf_today.get((sym, comp.timeframe), False)
                        and (sym, comp.timeframe) in atr_by_sym_tf
                    ):
                        upd = update_trailing_stop_price(
                            side=side,
                            current_stop_price=float(op["stop_price"]),
                            reference_close=bar.close,
                            atr_value=atr_by_sym_tf[(sym, comp.timeframe)],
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
                ps["strategy_attribution"][cid]["closed_count"] = (
                    int(ps["strategy_attribution"][cid]["closed_count"]) + 1
                )
                ps["strategy_attribution"][cid]["net_pnl_usdt"] = round(
                    float(ps["strategy_attribution"][cid]["net_pnl_usdt"]) + net_pnl, 6
                )
                ps["side_attribution"][side]["closed_count"] = (
                    int(ps["side_attribution"][side]["closed_count"]) + 1
                )
                ps["side_attribution"][side]["net_pnl_usdt"] = round(
                    float(ps["side_attribution"][side]["net_pnl_usdt"]) + net_pnl, 6
                )
                if net_pnl > 0.0:
                    ps["winning_trades_count"] = int(ps["winning_trades_count"]) + 1
                    ps["strategy_attribution"][cid]["wins"] = (
                        int(ps["strategy_attribution"][cid]["wins"]) + 1
                    )
                    ps["side_attribution"][side]["wins"] = (
                        int(ps["side_attribution"][side]["wins"]) + 1
                    )
                ps["total_fees_usdt"] = round(float(ps["total_fees_usdt"]) + exit_fee, 6)
                ps["total_slippage_usdt"] = round(float(ps["total_slippage_usdt"]) + slip_exit, 6)
                new_closed_rows.append(
                    {
                        "closed_utc": _iso(last_close_ms),
                        "profile_id": p.id,
                        "strategy": E2_SCANNER_ID,
                        "component_id": cid,
                        "timeframe": comp.timeframe,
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
                    }
                )
                recon_rows.append(
                    {
                        "cycle_close_utc": _iso(last_close_ms),
                        "profile_id": p.id,
                        "component_id": cid,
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
                if len(ps["open_positions"]) >= p.max_simultaneous_positions:
                    break
                sym = str(cand["symbol"])
                if sym in cur_open_syms:
                    continue
                cid = str(cand["component_id"])
                comp = _COMPONENTS_MAP[cid]
                exit_cfg = comp.exit_mode.to_exit_config(comp.timeframe)
                side = str(cand["side"])  # type: ignore[assignment]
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

                eq_now = float(ps["cash_usdt"]) + sum(
                    float(op["margin_usdt"]) for op in ps["open_positions"]
                )
                sizing = size_position(
                    side=side,
                    entry_price=entry_px,
                    stop_price=stop_px,
                    equity_usdt=eq_now,
                    available_margin_usdt=float(ps["cash_usdt"]),
                    open_positions_count=len(ps["open_positions"]),
                    current_open_risk_usdt=sum(
                        float(op["risk_usdt"]) for op in ps["open_positions"]
                    ),
                    profile=p,
                    contract=contract,
                    cost_config=costs,
                    entry_is_maker=False,
                )
                if not sizing.approved:
                    continue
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
                        "component_id": cid,
                        "timeframe": comp.timeframe,
                        "side": side,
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
                        "component_id": cid,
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

    attribution = _compute_attribution_snapshot(state, profiles)
    latest_status = {
        "updated_utc": _iso(now_ms),
        "last_closed_bar_close_utc": _iso(last_close_ms),
        "last_closed_2h_close_utc": _iso(last_close_ms),
        "already_processed_bar": already_processed,
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "strategy": E2_SCANNER_ID,
        "ensemble_components": [
            {
                "component_id": c.component_id,
                "strategy_id": c.strategy_id,
                "timeframe": c.timeframe,
                "side_mode": c.side_mode,
                "exit_mode": c.exit_mode.mode_id,
            }
            for c in E2_COMPONENTS
        ],
        "timeframe": "4H+6H",
        "macro_filter": "4H_EMA200_CAUSAL",
        "tie_breaker": "volume_24h",
        "lookback_1h_hours": E2_LOOKBACK_1H_HOURS,
        "profile_aliases": PROFILE_ALIASES,
        "universe_funnel": funnel,
        "symbols_scanned_with_closed_2h": len(latest_2h_by_sym),
        "symbols_scanned_with_closed_bar": len(latest_2h_by_sym),
        "forming_bars_discarded": skipped_forming,
        "incomplete_htf_windows_discarded": incomplete_windows,
        "misaligned_1h_bars_discarded": misaligned_1h,
        "nan_convergence_skipped": nan_skipped,
        "signals_detected_count": len(triggered_candidates),
        "signals_top5": triggered_candidates[:5],
        "state_sha256": digest,
        "cycles_completed": state["cycles_completed"],
        "profiles_summary": {
            p.id: {
                "alias": PROFILE_ALIASES.get(p.id, p.id),
                "cash_usdt": state["profiles"][p.id]["cash_usdt"],
                "open_positions_count": len(state["profiles"][p.id]["open_positions"]),
                "closed_trades_count": state["profiles"][p.id]["closed_trades_count"],
                "net_realized_pnl_usdt": state["profiles"][p.id]["net_realized_pnl_usdt"],
                "max_drawdown_pct": state["profiles"][p.id]["max_drawdown_pct"],
                "total_real_funding_usdt": state["profiles"][p.id]["total_real_funding_usdt"],
            }
            for p in profiles
        },
        "attribution": attribution,
    }
    (rdir / "latest_status.json").write_text(
        json.dumps(latest_status, indent=2, sort_keys=True), encoding="utf-8"
    )
    _write_e2_dashboard(
        path=rdir / "DASHBOARD.md",
        now_ms=now_ms,
        last_close_ms=last_close_ms,
        funnel=funnel,
        state=state,
        latest_signals=triggered_candidates,
        profiles=profiles,
        incomplete_windows=incomplete_windows,
        misaligned_1h=misaligned_1h,
        nan_skipped=nan_skipped,
        attribution=attribution,
    )
    return latest_status
