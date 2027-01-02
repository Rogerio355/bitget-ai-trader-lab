"""Scanners shadow multi-estratégia read-only — PORT_ALL_4_PLUS_C01 e PORT_ALL_6_NOTIONAL_1_5X.

20º e 21º scanners multi-ativo em Paper Trading SOMENTE LEITURA (LIVE_TRADING_ENABLED = False).
Totalmente isolados dos 19 workflows ativos, do coletor de funding/OI e das branches
`paper-state/*` / `data-state/*` existentes:

- `PORT_ALL_4_PLUS_C01` (branch `paper-state/port-all-4-plus-c01`, cron `"43 */2 * * *"`):
  `C43_LS_2R 2H + C05_LONG_HYBRID_SWING5 4H + S32_LS_HYBRID 6H + S14_LS_2R 6H + C01_LONG_8H`
  com `CAP_MARGIN_50PCT`, 2 slots globais, `FREE_SIDE`, `VOLUME_24H`, máx. 1 pos./símbolo.
- `PORT_ALL_6_NOTIONAL_1_5X` (branch `paper-state/port-all-6-notional-1-5x`, cron `"53 */2 * * *"`):
  `C43_LS_2R 2H + C05_LONG_HYBRID_SWING5 4H + S32_LS_HYBRID 6H + S14_LS_2R 6H + C01_LONG_8H
  + S54_LONG_8H` com `CAP_MARGIN_50PCT` + `MAX_NOTIONAL_1_5X_EQUITY`, 2 slots globais,
  `FREE_SIDE`, `VOLUME_24H`, máx. 1 pos./símbolo.

Padrão corrigido (PR #52):
- Buffer `+1` barra em `end_ms` (1H mkt, 1H mark e 4H) + cutoff estrito `<= last_close_ms`.
- Offset `+8h` em `start_ms` evitando borda de chunking de 200 barras no `BitgetPublicClient`.
- Contador de moedas atualizado apenas após confirmar fechamento 2H em `last_close_ms`.
- Saída 100% compatível com `build_unified_snapshot` / `COMPARATIVO_GLOBAL.md`.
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
from bitget_lab.paper.c05_long_hybrid_swing5_4h_scanner import (
    SWING5_ATR_CAP_MULT,
    SWING5_WINDOW_BARS,
    compute_causal_swing5_level,
)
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
from bitget_lab.paper.lote15_htf_scanner import _FIXED_2R, _HYB_2R
from bitget_lab.paper.s60_scanner import _fetch_funding_between
from bitget_lab.research.batch11_exits import ExitModeSpec
from bitget_lab.research.batch13_bidirectional import apply_causal_filter
from bitget_lab.research.batch15_htf import aggregate_1h_to_htf
from bitget_lab.research.batch23_confluences_exits import compute_swing5_structural_stop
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
NOTIONAL_CAP_RULE_ID = "MAX_NOTIONAL_1_5X_EQUITY"
PORTFOLIO_LOOKBACK_1H_HOURS = 1800  # 900x 2H | 450x 4H | 300x 6H | 225x 8H
PORTFOLIO_MACRO_4H_BARS = 450  # 450 barras 4H (75d; % 200 != 0 -> EMA200 4H convergida)


@dataclass(frozen=True)
class PortfolioComponentSpec:
    component_id: str
    strategy_id: str
    timeframe: Literal["2H", "4H", "6H", "8H"]
    hours_per_bar: int
    side_mode: SideMode
    exit_mode: ExitModeSpec
    stop_override: Literal["native", "swing5_cap_3atr"]
    min_bars: int
    convergence_check: Literal["none", "sma200", "ema200"]


_C43_2H = PortfolioComponentSpec(
    component_id="C43_LS_2R",
    strategy_id="C43",
    timeframe="2H",
    hours_per_bar=2,
    side_mode="LONG_AND_SHORT",
    exit_mode=_FIXED_2R,
    stop_override="native",
    min_bars=60,
    convergence_check="none",
)
_C05_SWING5_4H = PortfolioComponentSpec(
    component_id="C05_LONG_HYBRID_SWING5",
    strategy_id="C05",
    timeframe="4H",
    hours_per_bar=4,
    side_mode="LONG",
    exit_mode=_HYB_2R,
    stop_override="swing5_cap_3atr",
    min_bars=210,
    convergence_check="ema200",
)
_S32_6H = PortfolioComponentSpec(
    component_id="S32_LS_HYBRID",
    strategy_id="S32",
    timeframe="6H",
    hours_per_bar=6,
    side_mode="LONG_AND_SHORT",
    exit_mode=_HYB_2R,
    stop_override="native",
    min_bars=210,
    convergence_check="sma200",
)
_S14_6H = PortfolioComponentSpec(
    component_id="S14_LS_2R",
    strategy_id="S14",
    timeframe="6H",
    hours_per_bar=6,
    side_mode="LONG_AND_SHORT",
    exit_mode=_FIXED_2R,
    stop_override="native",
    min_bars=210,
    convergence_check="ema200",
)
_C01_8H = PortfolioComponentSpec(
    component_id="C01_LONG_8H",
    strategy_id="C01",
    timeframe="8H",
    hours_per_bar=8,
    side_mode="LONG",
    exit_mode=_FIXED_2R,
    stop_override="native",
    min_bars=40,
    convergence_check="none",
)
_S54_8H = PortfolioComponentSpec(
    component_id="S54_LONG_8H",
    strategy_id="S54",
    timeframe="8H",
    hours_per_bar=8,
    side_mode="LONG",
    exit_mode=_FIXED_2R,
    stop_override="native",
    min_bars=40,
    convergence_check="none",
)


@dataclass(frozen=True)
class PortfolioShadowScannerSpec:
    """Especificação congelada de um scanner shadow de portfólio multi-estratégia."""

    scanner_id: str
    components: tuple[PortfolioComponentSpec, ...]
    timeframe_label: str
    margin_cap_rule: str
    max_margin_fraction_of_cash: float
    notional_cap_rule: str | None
    max_notional_equity_mult: float | None
    cron_utc: str
    branch: str
    state_dir: str
    reports_dir: str
    lookback_1h_hours: int
    macro_4h_bars: int
    family: str


PORTFOLIO_SHADOW_SPECS: dict[str, PortfolioShadowScannerSpec] = {
    "PORT_ALL_4_PLUS_C01": PortfolioShadowScannerSpec(
        scanner_id="PORT_ALL_4_PLUS_C01",
        components=(_C43_2H, _C05_SWING5_4H, _S32_6H, _S14_6H, _C01_8H),
        timeframe_label="2H-8H",
        margin_cap_rule=CAP_MARGIN_RULE_ID,
        max_margin_fraction_of_cash=CAP_MARGIN_FRACTION,
        notional_cap_rule=None,
        max_notional_equity_mult=None,
        cron_utc="43 */2 * * *",
        branch="paper-state/port-all-4-plus-c01",
        state_dir="state/paper_port_all_4_plus_c01",
        reports_dir="reports/paper_port_all_4_plus_c01",
        lookback_1h_hours=PORTFOLIO_LOOKBACK_1H_HOURS,
        macro_4h_bars=PORTFOLIO_MACRO_4H_BARS,
        family="PORTFOLIO_SHADOW",
    ),
    "PORT_ALL_6_NOTIONAL_1_5X": PortfolioShadowScannerSpec(
        scanner_id="PORT_ALL_6_NOTIONAL_1_5X",
        components=(_C43_2H, _C05_SWING5_4H, _S32_6H, _S14_6H, _C01_8H, _S54_8H),
        timeframe_label="2H-8H",
        margin_cap_rule=CAP_MARGIN_RULE_ID,
        max_margin_fraction_of_cash=CAP_MARGIN_FRACTION,
        notional_cap_rule=NOTIONAL_CAP_RULE_ID,
        max_notional_equity_mult=1.5,
        cron_utc="53 */2 * * *",
        branch="paper-state/port-all-6-notional-1-5x",
        state_dir="state/paper_port_all_6_notional_1_5x",
        reports_dir="reports/paper_port_all_6_notional_1_5x",
        lookback_1h_hours=PORTFOLIO_LOOKBACK_1H_HOURS,
        macro_4h_bars=PORTFOLIO_MACRO_4H_BARS,
        family="PORTFOLIO_CAP_SHADOW",
    ),
}


def _converged(bars: tuple[OHLCVBar, ...], check: str) -> bool:
    if check == "none":
        return True
    if len(bars) < 200:
        return False
    closes = [b.close for b in bars]
    if check == "sma200":
        return math.isfinite(sma(closes, 200)[-1])
    if check == "ema200":
        return math.isfinite(ema(closes, 200)[-1])
    return True


def _ensure_attribution_state(
    ps: dict[str, Any], components: tuple[PortfolioComponentSpec, ...]
) -> None:
    sa = ps.setdefault("strategy_attribution", {})
    for c in components:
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


def _compute_attribution_snapshot(
    state: dict[str, Any], profiles: list[Any], components: tuple[PortfolioComponentSpec, ...]
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for p in profiles:
        ps = state["profiles"][p.id]
        _ensure_attribution_state(ps, components)
        open_by_comp = {c.component_id: 0 for c in components}
        open_by_side = {"LONG": 0, "SHORT": 0}
        for op in ps["open_positions"]:
            cid = str(op.get("component_id", "UNKNOWN"))
            if cid in open_by_comp:
                open_by_comp[cid] += 1
            sd = str(op.get("side", "SHORT"))
            if sd in open_by_side:
                open_by_side[sd] += 1
        out[p.id] = {
            "by_strategy": {
                c.component_id: {
                    "open_count": open_by_comp[c.component_id],
                    **ps["strategy_attribution"][c.component_id],
                }
                for c in components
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


def _write_portfolio_dashboard(
    *,
    path: Path,
    spec: PortfolioShadowScannerSpec,
    now_ms: int,
    last_close_ms: int,
    funnel: dict[str, Any],
    state: dict[str, Any],
    latest_signals: list[dict[str, Any]],
    profiles: list[Any],
    incomplete_windows: dict[str, int],
    misaligned_1h: int,
    nan_skipped: int,
    cap_margin_applied_total: int,
    notional_cap_applied_total: int,
) -> None:
    comp_labels = ", ".join(f"`{c.component_id} ({c.timeframe})`" for c in spec.components)
    shield_str = f"`{spec.margin_cap_rule}` ({spec.max_margin_fraction_of_cash * 100:.0f}%)"
    if spec.notional_cap_rule and spec.max_notional_equity_mult is not None:
        shield_str += f" + `{spec.notional_cap_rule}` ({spec.max_notional_equity_mult:.1f}x eq)"
    lines = [
        f"# Paper Trading Portfolio Shadow Scanner — `{spec.scanner_id}` (Read-Only)",
        "",
        f"- **Atualizado em (UTC):** `{_iso(now_ms)}`",
        f"- **Último candle `2H` (clock mestre) fechado (UTC):** `{_iso(last_close_ms)}`",
        f"- **Componentes (2 slots globais, `FREE_SIDE`, máx. 1/símbolo):** {comp_labels}",
        f"- **Blindagem:** {shield_str} (cap margem apl.: `{cap_margin_applied_total}`, "
        f"cap notional apl.: `{notional_cap_applied_total}`)",
        "- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `VOLUME_24H` | "
        "**Execução:** `taker_taker`",
        f"- **Lookback 1H:** `{spec.lookback_1h_hours}h` (macro 4H: `{spec.macro_4h_bars}` barras, "
        f"puladas NaN: `{nan_skipped}`)",
        f"- **Incompletas desc.:** `{incomplete_windows}` | **1H desalinhadas:** `{misaligned_1h}`",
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
        "## Perfis de Observação (máx. 2 posições simultâneas, `5x`, `taker_taker`)",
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
    lines.extend(["", f"## Sinais no último candle ({len(latest_signals)})", ""])
    if latest_signals:
        lines.append("| Componente | TF | Moeda | Lado | Close | Stop Mode | Volume 24h (USDT) |")
        lines.append("|---|---|---|---|---:|---|---:|")
        for s in latest_signals[:20]:
            lines.append(
                f"| `{s['component_id']}` | `{s['timeframe']}` | `{s['symbol']}` | "
                f"`{s['side']}` | {s['bar_close']} | `{s['stop_mode']}` | "
                f"{s['volume_24h_usdt']:.0f} |"
            )
    else:
        lines.append("_Nenhum sinal acionado neste candle._")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_paper_portfolio_shadow_cycle(
    *,
    spec: PortfolioShadowScannerSpec,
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
    """Executa um ciclo barra-a-barra (clock mestre 2H) de um portfólio shadow read-only."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False (paper trading read-only).")

    sdir = state_dir or Path(spec.state_dir)
    rdir = reports_dir or Path(spec.reports_dir)
    now_ms = now_utc_ms or int(datetime.now(tz=UTC).timestamp() * 1000)
    last_close_ms = (now_ms // TWO_HOURS_MS) * TWO_HOURS_MS
    comp_map = {c.component_id: c for c in spec.components}
    needed_hours = sorted({c.hours_per_bar for c in spec.components})
    tf_label_by_hours = {2: "2H", 4: "4H", 6: "6H", 8: "8H"}
    max_hours = max(needed_hours)

    profiles = build_paper_observation_profiles()
    costs = cost_model or CostModelConfig()
    slip_rate = (costs.slippage_bps + 0.5 * costs.spread_bps) / 10_000.0

    state = load_or_init_scanner_state(sdir, profiles, strategy_id=spec.scanner_id)
    state["timeframe"] = spec.timeframe_label
    state["margin_cap_rule"] = spec.margin_cap_rule
    state["max_margin_fraction_of_cash"] = spec.max_margin_fraction_of_cash
    if spec.notional_cap_rule:
        state["notional_cap_rule"] = spec.notional_cap_rule
        state["max_notional_equity_mult"] = spec.max_notional_equity_mult
    for p in profiles:
        _ensure_attribution_state(state["profiles"][p.id], spec.components)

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

    # +max_hours evita que lookback múltiplo de 200 (1800h) isole a barra de buffer
    # no chunking de 200 barras do BitgetPublicClient.
    start_ms = last_close_ms - (spec.lookback_1h_hours + max_hours) * ONE_HOUR_MS
    start_4h_ms = last_close_ms - spec.macro_4h_bars * FOUR_HOURS_MS

    latest_2h_by_sym: dict[str, OHLCVBar] = {}
    latest_bar_by_sym_tf: dict[tuple[str, str], OHLCVBar] = {}
    atr_by_sym_tf: dict[tuple[str, str], float] = {}
    triggered_candidates: list[dict[str, Any]] = []
    skipped_forming = 0
    incomplete_windows: dict[str, int] = {tf_label_by_hours[h]: 0 for h in needed_hours}
    misaligned_1h = 0
    nan_skipped = 0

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

        bars_by_tf: dict[str, tuple[OHLCVBar, ...]] = {}
        for h in needed_hours:
            tf_str = tf_label_by_hours[h]
            bm, rep = aggregate_1h_to_htf(cl_mkt, hours=h)
            bk, _ = aggregate_1h_to_htf(cl_mark, hours=h)
            incomplete_windows[tf_str] += rep.discarded_incomplete_windows
            if h == 2:
                misaligned_1h += rep.discarded_misaligned_bars
            bars_merged = _merge_mark_into_2h(bm, bk)
            bars_by_tf[tf_str] = bars_merged
            if bars_merged and bars_merged[-1].close_timestamp_ms == last_close_ms:
                latest_bar_by_sym_tf[(sym, tf_str)] = bars_merged[-1]
                av = atr(
                    [b.high for b in bars_merged],
                    [b.low for b in bars_merged],
                    [b.close for b in bars_merged],
                    14,
                )
                if av and math.isfinite(av[-1]) and av[-1] > 0.0:
                    atr_by_sym_tf[(sym, tf_str)] = av[-1]

        b2 = bars_by_tf.get("2H", ())
        # Contador de moedas atualizado apenas após confirmar candle 2H fechado em last_close_ms.
        if not b2 or b2[-1].close_timestamp_ms != last_close_ms:
            continue
        latest_2h_by_sym[sym] = b2[-1]

        tkr = tickers_by_sym.get(sym, {})
        vol_24h = float(tkr.get("usdtVolume", 0.0) or 0.0)
        for comp in spec.components:
            if last_close_ms % (comp.hours_per_bar * ONE_HOUR_MS) != 0:
                continue
            bars_tf = bars_by_tf.get(comp.timeframe, ())
            if len(bars_tf) < comp.min_bars:
                continue
            if bars_tf[-1].close_timestamp_ms != last_close_ms:
                continue
            if not _converged(bars_tf, comp.convergence_check):
                nan_skipped += 1
                continue
            last_atr = atr_by_sym_tf.get((sym, comp.timeframe))
            if last_atr is None or not math.isfinite(last_atr) or last_atr <= 0.0:
                continue

            raw_entries, _ = generate_strategy_signals(
                strategy_id=comp.strategy_id,
                bars=bars_tf,
                side_mode=comp.side_mode,
                stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                exit_config=ExitManagementConfig(target_r_multiple=2.0, allow_signal_exit=False),
            )
            filt_entries = apply_causal_filter(raw_entries, bars_tf, cl_4h, "4H_EMA200_CAUSAL")
            last_idx = len(bars_tf) - 1
            fired = [e for e in filt_entries if e.signal_bar_index == last_idx]
            if not fired:
                continue
            sig = fired[-1]
            latest_bar = bars_tf[-1]
            swing5_lvl: float | None = None
            stop_mode_label = sig.stop_config.mode
            if comp.stop_override == "swing5_cap_3atr":
                swing5_lvl = compute_causal_swing5_level(
                    bars_tf,
                    signal_bar_index=last_idx,
                    side=sig.side,
                    window_bars=SWING5_WINDOW_BARS,
                )
                stop_mode_label = "swing5_cap_3atr"

            obs_last = float(tkr.get("lastPr", latest_bar.close) or latest_bar.close)
            obs_mark = float(
                tkr.get("markPrice", latest_bar.mark_close or latest_bar.close)
                or (latest_bar.mark_close or latest_bar.close)
            )
            triggered_candidates.append(
                {
                    "cycle_close_utc": _iso(last_close_ms),
                    "component_id": comp.component_id,
                    "strategy": spec.scanner_id,
                    "strategy_id": comp.strategy_id,
                    "timeframe": comp.timeframe,
                    "symbol": sym,
                    "side": sig.side,
                    "stop_mode": stop_mode_label,
                    "explicit_stop_price": sig.explicit_stop_price,
                    "swing5_level": round(swing5_lvl, 8) if swing5_lvl is not None else None,
                    "volume_24h_usdt": round(vol_24h, 2),
                    "bar_open_utc": _iso(latest_bar.timestamp_ms),
                    "bar_close": latest_bar.close,
                    "atr14": round(last_atr, 8),
                    "observed_last_px": obs_last,
                    "observed_mark_px": obs_mark,
                }
            )

    # Tie-breaker causal VOLUME_24H (FREE_SIDE, sem restrição de direção)
    triggered_candidates.sort(
        key=lambda r: (-float(r["volume_24h_usdt"]), str(r["symbol"]), str(r["component_id"]))
    )

    prev_processed = int(state.get("last_processed_2h_close_ms") or 0)
    already_processed = prev_processed == last_close_ms
    new_closed_rows: list[dict[str, Any]] = []
    recon_rows: list[dict[str, Any]] = []
    cap_margin_applied_total = 0
    notional_cap_applied_total = 0

    if not already_processed:
        for p in profiles:
            ps = state["profiles"][p.id]
            _ensure_attribution_state(ps, spec.components)
            still_open: list[dict[str, Any]] = []
            for op in ps["open_positions"]:
                sym = str(op["symbol"])
                cid = str(op.get("component_id", ""))
                comp = comp_map.get(cid)
                tf_str = str(op.get("timeframe", comp.timeframe if comp else "2H"))
                side: Literal["LONG", "SHORT"] = str(op.get("side", "LONG"))  # type: ignore[assignment]
                bar = latest_bar_by_sym_tf.get((sym, tf_str))
                contract = contracts_map.get(sym)
                if bar is None or contract is None or comp is None:
                    still_open.append(op)
                    continue
                if int(op["entry_ts"]) >= last_close_ms:
                    still_open.append(op)
                    continue

                exit_cfg = comp.exit_mode.to_exit_config(comp.timeframe)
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
                    cur_atr = atr_by_sym_tf.get((sym, tf_str))
                    if exit_cfg.trailing_atr_multiplier is not None and cur_atr is not None:
                        upd = update_trailing_stop_price(
                            side=side,
                            current_stop_price=float(op["stop_price"]),
                            reference_close=bar.close,
                            atr_value=cur_atr,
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

                sa_rec = ps["strategy_attribution"].setdefault(
                    cid, {"closed_count": 0, "wins": 0, "net_pnl_usdt": 0.0, "funding_usdt": 0.0}
                )
                sa_rec["closed_count"] = int(sa_rec["closed_count"]) + 1
                if net_pnl > 0.0:
                    sa_rec["wins"] = int(sa_rec["wins"]) + 1
                sa_rec["net_pnl_usdt"] = round(float(sa_rec["net_pnl_usdt"]) + net_pnl, 6)
                sa_rec["funding_usdt"] = round(
                    float(sa_rec["funding_usdt"]) + float(op.get("funding_accum_usdt", 0.0)), 6
                )
                sd_rec = ps["side_attribution"].setdefault(
                    side, {"closed_count": 0, "wins": 0, "net_pnl_usdt": 0.0, "funding_usdt": 0.0}
                )
                sd_rec["closed_count"] = int(sd_rec["closed_count"]) + 1
                if net_pnl > 0.0:
                    sd_rec["wins"] = int(sd_rec["wins"]) + 1
                sd_rec["net_pnl_usdt"] = round(float(sd_rec["net_pnl_usdt"]) + net_pnl, 6)
                sd_rec["funding_usdt"] = round(
                    float(sd_rec["funding_usdt"]) + float(op.get("funding_accum_usdt", 0.0)), 6
                )

                new_closed_rows.append(
                    {
                        "closed_utc": _iso(last_close_ms),
                        "profile_id": p.id,
                        "strategy": spec.scanner_id,
                        "component_id": cid,
                        "timeframe": tf_str,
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
                        "notional_cap_rule": spec.notional_cap_rule or "",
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
                sym = str(cand["symbol"])
                cid = str(cand["component_id"])
                comp = comp_map[cid]
                side = str(cand["side"])  # type: ignore[assignment]
                if len(ps["open_positions"]) >= p.max_simultaneous_positions:
                    break
                if sym in cur_open_syms:
                    continue
                contract = contracts_map.get(sym)
                if contract is None:
                    continue

                exit_cfg = comp.exit_mode.to_exit_config(comp.timeframe)
                raw_entry = float(cand["bar_close"])
                entry_px = (
                    raw_entry * (1.0 + slip_rate)
                    if side == "LONG"
                    else raw_entry * (1.0 - slip_rate)
                )
                try:
                    if comp.stop_override == "swing5_cap_3atr":
                        sw_lvl = float(cand["swing5_level"])
                        stop_px = compute_swing5_structural_stop(
                            side=side,
                            entry_price=entry_px,
                            swing_level=sw_lvl,
                            atr_value=float(cand["atr14"]),
                            tick_size=contract.tick_size,
                            atr_cap_mult=SWING5_ATR_CAP_MULT,
                        )
                    else:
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

                eff_avail_margin = free_cash * spec.max_margin_fraction_of_cash
                notional_limit_margin: float | None = None
                if spec.max_notional_equity_mult is not None and eq_now > 0.0:
                    aligned_entry = round_price_to_tick(
                        entry_px, contract.tick_size, mode="nearest"
                    )
                    if aligned_entry > 0.0:
                        eff_lev = min(p.initial_leverage, contract.max_leverage)
                        friction = costs.one_way_friction_rate()
                        eff_entry_s = (
                            aligned_entry * (1.0 + friction)
                            if side == "LONG"
                            else aligned_entry * max(1e-9, 1.0 - friction)
                        )
                        margin_per_unit = (eff_entry_s / eff_lev) + (
                            eff_entry_s * costs.effective_taker_fee(contract)
                        )
                        max_qty_notional = (eq_now * spec.max_notional_equity_mult) / aligned_entry
                        notional_limit_margin = max_qty_notional * margin_per_unit
                        eff_avail_margin = min(eff_avail_margin, notional_limit_margin)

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
                margin_only = size_position(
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
                sizing = size_position(
                    side=side,
                    entry_price=entry_px,
                    stop_price=stop_px,
                    equity_usdt=eq_now,
                    available_margin_usdt=eff_avail_margin,
                    open_positions_count=len(ps["open_positions"]),
                    current_open_risk_usdt=open_risk,
                    profile=p,
                    contract=contract,
                    cost_config=costs,
                    entry_is_maker=False,
                )
                if not sizing.approved:
                    continue
                was_margin_capped = uncapped.approved and margin_only.approved and (
                    margin_only.qty < uncapped.qty
                )
                was_notional_capped = (
                    notional_limit_margin is not None
                    and margin_only.approved
                    and sizing.qty < margin_only.qty
                )
                if was_margin_capped:
                    cap_margin_applied_total += 1
                if was_notional_capped:
                    notional_cap_applied_total += 1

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
                        "margin_cap_rule": spec.margin_cap_rule,
                        "margin_cap_applied": was_margin_capped,
                        "notional_cap_rule": spec.notional_cap_rule or "",
                        "notional_cap_applied": was_notional_capped,
                        "entry_ts": last_close_ms,
                        "entry_price": round(entry_px, 8),
                        "qty": sizing.qty,
                        "margin_usdt": round(sizing.required_margin_usdt, 6),
                        "notional_usdt": round(sizing.qty * entry_px, 6),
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

    attribution = _compute_attribution_snapshot(state, profiles, spec.components)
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
        "timeframe": spec.timeframe_label,
        "ensemble_components": [
            {
                "component_id": c.component_id,
                "strategy_id": c.strategy_id,
                "timeframe": c.timeframe,
                "side_mode": c.side_mode,
                "stop_override": c.stop_override,
                "exit_mode": c.exit_mode.mode_id,
            }
            for c in spec.components
        ],
        "macro_filter": "4H_EMA200_CAUSAL",
        "direction_rule": "FREE_SIDE",
        "tie_breaker": "VOLUME_24H",
        "margin_cap_rule": spec.margin_cap_rule,
        "max_margin_fraction_of_cash": spec.max_margin_fraction_of_cash,
        "notional_cap_rule": spec.notional_cap_rule,
        "max_notional_equity_mult": spec.max_notional_equity_mult,
        "cap_margin_applied_count": cap_margin_applied_total,
        "notional_cap_applied_count": notional_cap_applied_total,
        "lookback_1h_hours": spec.lookback_1h_hours,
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
    _write_portfolio_dashboard(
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
        nan_skipped=nan_skipped,
        cap_margin_applied_total=cap_margin_applied_total,
        notional_cap_applied_total=notional_cap_applied_total,
    )
    return latest_status
