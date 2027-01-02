"""Lote Empírico 33 — Carteiras HTF com Novos Templates (sem C43_LS_2R 2H) vs Benchmarks.

Estudo 100% offline (`_forbid_http`) sobre o cache local SHA-256 do Lote 13
(`W1_2025_2026_BEAR_MIX` e `W2_2024_BULL_MIX`, zero imputação).
Padrão: timestamp UTC real (`armed_close_ts`), `taker_taker`, `5x` isolado,
`2` slots globais, `FREE_SIDE`, máx. `1` posição por símbolo e
`tie_breaker="volume_24h"` nas bancas `reference_50_5x` e `reference_20_5x`.

Benchmarks do Lote 31:
- `PORT_ALL_4_PLUS_C01`: `C43_LS_2R` (2H) + `C05_LONG_HYBRID_SWING5` (4H) +
  `S32_LS_HYBRID` (6H) + `S14_LS_2R` (6H) + `C01_LONG_8H` (`CAP_MARGIN_50PCT`)
- `PORT_ALL_6_NOTIONAL_1_5X`: `PORT_ALL_4_PLUS_C01` + `S54_LONG_8H`
  (`CAP_MARGIN_50PCT` + `MAX_NOTIONAL_1_5X_EQUITY`)

Carteiras candidatas SEM `C43_LS_2R` (2H):
- `PORT_NEW_HTF_4`: `C42_SHORT_12H` + `S54_LONG_8H` + `C44_LONG_12H` + `C20_LONG_1D`
  (`CAP_MARGIN_50PCT`)
- `PORT_NEW_HTF_5`: `PORT_NEW_HTF_4` + `C01_LONG_8H` (`CAP_MARGIN_50PCT`)
- `PORT_NEW_HTF_5_NOTIONAL_1_5X`: `PORT_NEW_HTF_5` + `MAX_NOTIONAL_1_5X_EQUITY`
- `PORT_HYBRID_S54_C42`: `S54_LONG_8H` + `C42_SHORT_12H` (`CAP_MARGIN_50PCT`)
- `PORT_HYBRID_C01_C42`: `C01_LONG_8H` + `C42_SHORT_12H` (`CAP_MARGIN_50PCT`)

Avaliações executadas para todas as 7 carteiras:
- `SLIP_1X`, `SLIP_2X` e `SLIP_3X` (slippage adverso apenas na saída não-liquidação).
- Estresse de funding `0,01%/8h` e `0,03%/8h`.
- Remoção dos top-3 melhores trades (outliers).
- Walk-forward em 3 sub-períodos cronológicos iguais (`P1`, `P2`, `P3`, sem look-ahead).
- Monte Carlo (`10.000` iterações, seed fixa `330001`, bootstrap dos pares
  `(r_multiple, realized_risk_fraction)`): Ret `p5`/`p50`/`p95`, Max DD `p50`/`p95`/`p99`,
  `P(DD>=30%)` e `P(DD>=50%)`.

Sinalização `insufficient_evidence` quando `< 30` trades fechados.
Trava rígida: `LIVE_TRADING_ENABLED = False`, zero API keys e zero alteração nos 21 scanners.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import load_lab_config
from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.engine import EntrySignal
from bitget_lab.metrics import resolve_git_commit_sha
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch11_exits import write_csv
from bitget_lab.research.batch13_bidirectional import BATCH13_WINDOWS, apply_causal_filter
from bitget_lab.research.batch23_confluences_exits import _forbid_http
from bitget_lab.research.batch25_liquidation_shield import BATCH25_CHAMPIONS, Batch25ChampionSpec
from bitget_lab.research.batch27_walkforward_mc import (
    _ms_to_iso_utc,
    run_monte_carlo_r_bootstrap,
    split_window_subperiods,
)
from bitget_lab.research.batch29_new_templates import (
    _FIXED_2R_SPEC,
    BASELINE_MARGIN_FRACTION,
    PORT_ALL_4_MEMBER_IDS,
    Batch29Tf,
    PortfolioMember29,
    _load_window_tf_data_29,
)
from bitget_lab.research.batch31_port_all_6 import simulate_batch31_portfolio
from bitget_lab.risk import ExitManagementConfig, StopModelConfig
from bitget_lab.strategies import SideMode, generate_strategy_signals

DEFAULT_MC_ITERATIONS_33 = 10_000
DEFAULT_MC_SEED_33 = 330001
DEFAULT_SUBPERIODS_33 = 3
SLIP_SCENARIOS_33: tuple[tuple[str, float], ...] = (
    ("SLIP_1X", 1.0),
    ("SLIP_2X", 2.0),
    ("SLIP_3X", 3.0),
)

NEEDED_TIMEFRAMES_33: tuple[Batch29Tf, ...] = ("2H", "4H", "6H", "8H", "12H", "1D")


@dataclass(frozen=True)
class NewMemberSpec33:
    member_id: str
    strategy_id: str
    timeframe: Batch29Tf
    side_mode: SideMode


NEW_MEMBER_SPECS_33: tuple[NewMemberSpec33, ...] = (
    NewMemberSpec33("C42_SHORT_12H", "C42", "12H", "SHORT"),
    NewMemberSpec33("S54_LONG_8H", "S54", "8H", "LONG"),
    NewMemberSpec33("C44_LONG_12H", "C44", "12H", "LONG"),
    NewMemberSpec33("C20_LONG_1D", "C20", "1D", "LONG"),
    NewMemberSpec33("C01_LONG_8H", "C01", "8H", "LONG"),
)


@dataclass(frozen=True)
class PortfolioSpec33:
    portfolio_id: str
    group: str
    member_ids: tuple[str, ...]
    max_notional_equity_mult: float | None = None


PORTFOLIOS_33: tuple[PortfolioSpec33, ...] = (
    PortfolioSpec33(
        portfolio_id="PORT_ALL_4_PLUS_C01",
        group="BENCHMARK",
        member_ids=(*PORT_ALL_4_MEMBER_IDS, "C01_LONG_8H"),
        max_notional_equity_mult=None,
    ),
    PortfolioSpec33(
        portfolio_id="PORT_ALL_6_NOTIONAL_1_5X",
        group="BENCHMARK",
        member_ids=(*PORT_ALL_4_MEMBER_IDS, "C01_LONG_8H", "S54_LONG_8H"),
        max_notional_equity_mult=1.5,
    ),
    PortfolioSpec33(
        portfolio_id="PORT_NEW_HTF_4",
        group="NEW_HTF_NO_2H",
        member_ids=("C42_SHORT_12H", "S54_LONG_8H", "C44_LONG_12H", "C20_LONG_1D"),
        max_notional_equity_mult=None,
    ),
    PortfolioSpec33(
        portfolio_id="PORT_NEW_HTF_5",
        group="NEW_HTF_NO_2H",
        member_ids=("C42_SHORT_12H", "S54_LONG_8H", "C44_LONG_12H", "C20_LONG_1D", "C01_LONG_8H"),
        max_notional_equity_mult=None,
    ),
    PortfolioSpec33(
        portfolio_id="PORT_NEW_HTF_5_NOTIONAL_1_5X",
        group="NEW_HTF_NO_2H",
        member_ids=("C42_SHORT_12H", "S54_LONG_8H", "C44_LONG_12H", "C20_LONG_1D", "C01_LONG_8H"),
        max_notional_equity_mult=1.5,
    ),
    PortfolioSpec33(
        portfolio_id="PORT_HYBRID_S54_C42",
        group="NEW_HTF_NO_2H",
        member_ids=("S54_LONG_8H", "C42_SHORT_12H"),
        max_notional_equity_mult=None,
    ),
    PortfolioSpec33(
        portfolio_id="PORT_HYBRID_C01_C42",
        group="NEW_HTF_NO_2H",
        member_ids=("C01_LONG_8H", "C42_SHORT_12H"),
        max_notional_equity_mult=None,
    ),
)

PORTFOLIO_ORDER_33: tuple[str, ...] = tuple(p.portfolio_id for p in PORTFOLIOS_33)

_CHAMPIONS_BY_ID: dict[str, Batch25ChampionSpec] = {c.champion_id: c for c in BATCH25_CHAMPIONS}

BATCH33_CAVEATS: tuple[str, ...] = (
    "offline_cache_only: zero chamadas HTTP (`_forbid_http`); cache SHA-256 do Lote 13 "
    "(batch13-shard-0..4, Run 52400568469).",
    "zero_imputation: INITUSDT, HOMEUSDT e SKYAIUSDT inexistem em W2_2024_BULL_MIX (17 moedas).",
    "utc_clock_ordering: todas as simulações usam timestamp UTC real (`armed_close_ts`), "
    "`taker_taker`, 5x isolado, 2 slots globais, `FREE_SIDE`, máx. 1 posição/símbolo, "
    "`CAP_MARGIN_50PCT` e `tie_breaker=\"volume_24h\"`.",
    "notional_cap_1_5x_equity: `PORT_ALL_6_NOTIONAL_1_5X` e `PORT_NEW_HTF_5_NOTIONAL_1_5X` "
    "limitam `qty * entry_price <= 1.5 * equity` via teto equivalente de margem sem alterar stop.",
    "no_2h_candidates: `PORT_NEW_HTF_4`, `PORT_NEW_HTF_5`, `PORT_NEW_HTF_5_NOTIONAL_1_5X`, "
    "`PORT_HYBRID_S54_C42` e `PORT_HYBRID_C01_C42` excluem `C43_LS_2R` (2H).",
    "htf_signal_spec: `C42_SHORT_12H`, `S54_LONG_8H`, `C44_LONG_12H`, `C20_LONG_1D` e "
    "`C01_LONG_8H` usam stop ATR 2.0x nativo, alvo fixo 2.0R e filtro `4H_EMA200_CAUSAL`.",
    "slippage_stress: `SLIP_2X` e `SLIP_3X` multiplicam `TAKER_ONE_WAY_SLIP_RATE` apenas na saída "
    "(não-liquidação), mantendo entradas e sizing idênticos ao baseline `SLIP_1X`.",
    "walk_forward_subperiods: 3 sub-períodos cronológicos iguais (`P1`, `P2`, `P3`) com equity "
    "reiniciado e corte estrito `ts_open >= sub_start_ms` e `ts_close <= sub_end_ms`.",
    "monte_carlo_bootstrap: 10.000 iterações com seed fixa `330001`, bootstrap com reposição "
    "dos pares `(r_multiple, realized_risk_fraction)` realizados (`eq *= max(0.0, 1.0 + r * f)`).",
    "selection_bias_note: `C42`, `S54`, `C44`, `C20` e `C01` foram selecionados como "
    "sobreviventes no Lote 29 nas mesmas janelas W1/W2; resultados exigem validação futura "
    "fora da amostra (paper trading).",
)


def _fmt_pf(val: Any) -> str:
    return "n/a" if val is None else f"{float(val):.2f}"


def _fmt_pct_opt(val: Any) -> str:
    return "n/a" if val is None else f"{float(val):.1f}%"


def _write_readme(
    output_dir: Path,
    manifest: dict[str, Any],
    slip_rows: list[dict[str, Any]],
    wf_sub_rows: list[dict[str, Any]],
    wf_sum_rows: list[dict[str, Any]],
    mc_rows: list[dict[str, Any]],
) -> None:
    lines = [
        "# Lote Empírico 33 — Carteiras HTF com Novos Templates (sem C43_LS_2R 2H) vs Benchmarks",
        "",
        f"- **Gerado em (UTC):** `{manifest['generated_at_utc']}`",
        f"- **Commit SHA:** `{manifest['git_commit_sha']}`",
        f"- **Fonte de cache:** `{manifest['cache_source']}` (`_forbid_http`, 0 chamadas API)",
        "- **Configuração:** timestamp UTC real, `taker_taker`, `5x` isolado, `2` slots, "
        "`FREE_SIDE`, `CAP_MARGIN_50PCT`, máx. `1` pos./símbolo, `tie_breaker=\"volume_24h\"`",
        f"- **Monte Carlo:** `{manifest['mc_iterations']}` iter., seed `{manifest['mc_seed']}`",
        "- **Trava:** `LIVE_TRADING_ENABLED = False`",
        "",
    ]

    mc_idx = {
        (r["portfolio_id"], r["slip_scenario"], r["window_id"], r["profile_id"]): r
        for r in mc_rows
    }

    for pid in ("reference_50_5x", "reference_20_5x"):
        lines.extend(
            [
                f"## Comparação de Carteiras (`SLIP_1X` / `SLIP_2X` / `SLIP_3X`, `{pid}`)",
                "",
                (
                    "| Carteira | Grupo | Slip | Janela | Trades | WR% | Ret% | PF | E[R] | "
                    "DD% | Liq | St03% | Top-3 % | Sem T3 Ret% (PF) | scaled | L / S Ret% |"
                ),
                "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for r in slip_rows:
            if r["profile_id"] != pid or r["side_slice"] != "TOTAL":
                continue
            lrow = next(
                x
                for x in slip_rows
                if x["profile_id"] == pid
                and x["portfolio_id"] == r["portfolio_id"]
                and x["slip_scenario"] == r["slip_scenario"]
                and x["window_id"] == r["window_id"]
                and x["side_slice"] == "LONG"
            )
            srow = next(
                x
                for x in slip_rows
                if x["profile_id"] == pid
                and x["portfolio_id"] == r["portfolio_id"]
                and x["slip_scenario"] == r["slip_scenario"]
                and x["window_id"] == r["window_id"]
                and x["side_slice"] == "SHORT"
            )
            fl = "*" if r["insufficient_evidence"] else ""
            lines.append(
                f"| `{r['portfolio_id']}` | `{r['portfolio_group']}` | `{r['slip_scenario']}` | "
                f"`{r['window_id']}` | {r['trades_closed']}{fl} | {r['win_rate_pct']:.1f}% | "
                f"{r['net_return_pct']:+.2f}% | {_fmt_pf(r['profit_factor'])} | "
                f"{r['expectancy_r']:+.3f} | {r['max_drawdown_pct']:.2f}% | {r['liquidations']} | "
                f"{r['stress_003_net_pct']:+.2f}% | {_fmt_pct_opt(r['top3_share_of_net_pct'])} | "
                f"{r['no_top3_net_pct']:+.2f}% ({_fmt_pf(r['no_top3_profit_factor'])}) | "
                f"{r['cap_scaled_count']} | "
                f"{lrow['net_return_pct']:+.1f}%/{srow['net_return_pct']:+.1f}% |"
            )
        lines.append("")

        lines.extend(
            [
                f"## Walk-Forward em 3 Sub-janelas (`SLIP_1X`, `{pid}`)",
                "",
                (
                    "| Carteira | Janela | P1 Ret% (tr/WR/PF/E[R]/DD) | "
                    "P2 Ret% (tr/WR/PF/E[R]/DD) | P3 Ret% (tr/WR/PF/E[R]/DD) | +Sub (%) |"
                ),
                "|---|---|---:|---:|---:|---:|",
            ]
        )
        for s in wf_sum_rows:
            if s["profile_id"] != pid:
                continue
            subs = sorted(
                (
                    r
                    for r in wf_sub_rows
                    if r["profile_id"] == pid
                    and r["portfolio_id"] == s["portfolio_id"]
                    and r["window_id"] == s["window_id"]
                ),
                key=lambda r: int(r["sub_index"]),
            )
            cells = []
            for r in subs:
                fl = "*" if r["insufficient_evidence"] else ""
                cells.append(
                    f"{r['net_return_pct']:+.2f}% ({r['trades_closed']}{fl}/"
                    f"{r['win_rate_pct']:.1f}%/{_fmt_pf(r['profit_factor'])}/"
                    f"{r['expectancy_r']:+.2f}/{r['max_drawdown_pct']:.2f}%)"
                )
            lines.append(
                f"| `{s['portfolio_id']}` | `{s['window_id']}` | "
                f"{cells[0]} | {cells[1]} | {cells[2]} | "
                f"{s['positive_subperiods_count']}/3 ({s['positive_subperiods_pct']:.1f}%) |"
            )
        lines.append("")

        lines.extend(
            [
                f"## Monte Carlo (`{manifest['mc_iterations']}` iter., seed "
                f"`{manifest['mc_seed']}`, `{pid}`)",
                "",
                (
                    "| Carteira | Slip | Janela | Trades | Ret p5% | Ret p50% | Ret p95% | "
                    "DD p50% | DD p95% | DD p99% | P(DD>=30%) | P(DD>=50%) |"
                ),
                "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for r in slip_rows:
            if r["profile_id"] != pid or r["side_slice"] != "TOTAL":
                continue
            mc = mc_idx[(r["portfolio_id"], r["slip_scenario"], r["window_id"], pid)]
            fl = "*" if mc["insufficient_evidence"] else ""
            lines.append(
                f"| `{mc['portfolio_id']}` | `{mc['slip_scenario']}` | `{mc['window_id']}` | "
                f"{mc['trades_closed']}{fl} | {mc['ret_p5_pct']:+.2f}% | "
                f"{mc['ret_p50_pct']:+.2f}% | {mc['ret_p95_pct']:+.2f}% | "
                f"{mc['dd_p50_pct']:.2f}% | {mc['dd_p95_pct']:.2f}% | {mc['dd_p99_pct']:.2f}% | "
                f"{mc['prob_dd_ge_30_pct']:.2f}% | {mc['prob_dd_ge_50_pct']:.2f}% |"
            )
        lines.append("")

    lines.append("_`*` indica `insufficient_evidence` (`< 30` trades fechados)._")
    (output_dir / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_batch33_htf_new_portfolio_study(
    *,
    cache_dir: Path,
    output_dir: Path,
    cache_source_label: str = "batch13-shard-0..4 (Run 52400568469)",
    mc_iterations: int = DEFAULT_MC_ITERATIONS_33,
    mc_seed: int = DEFAULT_MC_SEED_33,
    n_subperiods: int = DEFAULT_SUBPERIODS_33,
) -> dict[str, Any]:
    """Executa o Lote Empírico 33 100% offline (`_forbid_http`)."""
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
    profiles = (p50, p20)

    slip_rows: list[dict[str, Any]] = []
    wf_sub_rows: list[dict[str, Any]] = []
    wf_sum_rows: list[dict[str, Any]] = []
    mc_rows: list[dict[str, Any]] = []

    for win in BATCH13_WINDOWS:
        print(f"[Lote 33] Carregando cache {win.window_id}...", flush=True)
        assets_tf, macro_map, atr_tf, qvol_tf = _load_window_tf_data_29(
            api, contracts, win.start_ms, win.end_ms, NEEDED_TIMEFRAMES_33
        )
        sub_bounds = split_window_subperiods(win.start_ms, win.end_ms, n_subperiods=n_subperiods)
        sig_cache: dict[tuple[str, Batch29Tf, SideMode], dict[str, list[EntrySignal]]] = {}

        def _get_sigs(
            tid: str,
            tf: Batch29Tf,
            sm: SideMode,
            _cache: dict[tuple[str, Batch29Tf, SideMode], dict[str, list[EntrySignal]]] = sig_cache,
            _assets: dict[Batch29Tf, dict[str, tuple[Any, Any]]] = assets_tf,
            _macro: dict[str, Any] = macro_map,
        ) -> dict[str, list[EntrySignal]]:
            key = (tid, tf, sm)
            if key not in _cache:
                smap: dict[str, list[EntrySignal]] = {}
                for sym, (_, bars) in _assets[tf].items():
                    raw_e, _ = generate_strategy_signals(
                        strategy_id=tid,
                        bars=bars,
                        side_mode=sm,
                        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                        exit_config=ExitManagementConfig(
                            target_r_multiple=2.0, allow_signal_exit=False
                        ),
                    )
                    smap[sym] = apply_causal_filter(
                        raw_e, bars, _macro[sym], "4H_EMA200_CAUSAL"
                    )
                _cache[key] = smap
            return _cache[key]

        member_pool: dict[str, PortfolioMember29] = {}
        for cid in PORT_ALL_4_MEMBER_IDS:
            ch = _CHAMPIONS_BY_ID[cid]
            member_pool[cid] = PortfolioMember29(
                champion_id=ch.champion_id,
                timeframe=ch.timeframe,
                exit_mode=ch.exit_mode,
                stop_override=ch.stop_override,
                assets_data=assets_tf[ch.timeframe],
                signals_by_sym=_get_sigs(ch.strategy_id, ch.timeframe, ch.side_mode),
                atr_by_sym=atr_tf[ch.timeframe],
                qvol_by_sym=qvol_tf[ch.timeframe],
            )
        for spec in NEW_MEMBER_SPECS_33:
            member_pool[spec.member_id] = PortfolioMember29(
                champion_id=spec.member_id,
                timeframe=spec.timeframe,
                exit_mode=_FIXED_2R_SPEC,
                stop_override="native",
                assets_data=assets_tf[spec.timeframe],
                signals_by_sym=_get_sigs(spec.strategy_id, spec.timeframe, spec.side_mode),
                atr_by_sym=atr_tf[spec.timeframe],
                qvol_by_sym=qvol_tf[spec.timeframe],
            )

        for pspec in PORTFOLIOS_33:
            members = [member_pool[mid] for mid in pspec.member_ids]
            for prof in profiles:
                # 1) Walk-forward em 3 sub-períodos (SLIP_1X)
                pos_cnt = 0
                sub_rets: list[float] = []
                sub_dds: list[float] = []
                sub_trades = 0
                any_insuff = False
                for idx_s, (s_ms, e_ms, sub_label) in enumerate(sub_bounds, start=1):
                    sub_sim = simulate_batch31_portfolio(
                        members=members,
                        profile=prof,
                        max_margin_fraction_of_cash=BASELINE_MARGIN_FRACTION,
                        max_notional_equity_mult=pspec.max_notional_equity_mult,
                        exit_slip_mult=1.0,
                        bar_start_ms=s_ms,
                        bar_end_ms_exclusive=e_ms,
                    )
                    st = sub_sim["rows"][0]
                    is_pos = float(st["net_return_pct"]) > 0.0
                    if is_pos:
                        pos_cnt += 1
                    if st["insufficient_evidence"]:
                        any_insuff = True
                    sub_rets.append(float(st["net_return_pct"]))
                    sub_dds.append(float(st["max_drawdown_pct"]))
                    sub_trades += int(st["trades_closed"])
                    wf_sub_rows.append(
                        {
                            "window_id": win.window_id,
                            "portfolio_id": pspec.portfolio_id,
                            "portfolio_group": pspec.group,
                            "profile_id": prof.id,
                            "sub_index": idx_s,
                            "sub_label": sub_label,
                            "sub_start_utc": _ms_to_iso_utc(s_ms),
                            "sub_end_utc": _ms_to_iso_utc(e_ms),
                            **st,
                            "is_positive": is_pos,
                        }
                    )
                wf_sum_rows.append(
                    {
                        "window_id": win.window_id,
                        "portfolio_id": pspec.portfolio_id,
                        "portfolio_group": pspec.group,
                        "profile_id": prof.id,
                        "positive_subperiods_count": pos_cnt,
                        "total_subperiods": n_subperiods,
                        "positive_subperiods_pct": round(100.0 * pos_cnt / n_subperiods, 2),
                        "min_sub_ret_pct": round(min(sub_rets), 2) if sub_rets else 0.0,
                        "max_sub_ret_pct": round(max(sub_rets), 2) if sub_rets else 0.0,
                        "max_sub_dd_pct": round(max(sub_dds), 2) if sub_dds else 0.0,
                        "total_sub_trades": sub_trades,
                        "any_sub_insufficient_evidence": any_insuff,
                    }
                )

                # 2) Slippage SLIP_1X/2X/3X + Funding 0.01%/0.03% + Outliers + MC (10.000 iter.)
                for slip_label, slip_mult in SLIP_SCENARIOS_33:
                    sim = simulate_batch31_portfolio(
                        members=members,
                        profile=prof,
                        max_margin_fraction_of_cash=BASELINE_MARGIN_FRACTION,
                        max_notional_equity_mult=pspec.max_notional_equity_mult,
                        exit_slip_mult=slip_mult,
                    )
                    for srow in sim["rows"]:
                        slip_rows.append(
                            {
                                "window_id": win.window_id,
                                "portfolio_id": pspec.portfolio_id,
                                "portfolio_group": pspec.group,
                                "slip_scenario": slip_label,
                                "exit_slip_mult": slip_mult,
                                "max_notional_equity_mult": pspec.max_notional_equity_mult,
                                "profile_id": prof.id,
                                **srow,
                            }
                        )
                    tot = sim["rows"][0]
                    mc = run_monte_carlo_r_bootstrap(
                        sim["trades"],
                        nominal_risk_pct=prof.max_risk_per_trade_pct,
                        iterations=mc_iterations,
                        seed=mc_seed,
                    )
                    mc_rows.append(
                        {
                            "window_id": win.window_id,
                            "portfolio_id": pspec.portfolio_id,
                            "portfolio_group": pspec.group,
                            "slip_scenario": slip_label,
                            "profile_id": prof.id,
                            "base_net_return_pct": tot["net_return_pct"],
                            "base_max_dd_pct": tot["max_drawdown_pct"],
                            **mc,
                        }
                    )
            print(f"[Lote 33] {win.window_id} | {pspec.portfolio_id} concluído.", flush=True)

    write_csv(output_dir / "portfolio_slippage_comparison.csv", slip_rows)
    write_csv(output_dir / "portfolio_wf_subperiods.csv", wf_sub_rows)
    write_csv(output_dir / "portfolio_wf_summary.csv", wf_sum_rows)
    write_csv(output_dir / "portfolio_monte_carlo.csv", mc_rows)
    (output_dir / "results.json").write_text(
        json.dumps(
            {
                "portfolio_slippage_comparison": slip_rows,
                "portfolio_wf_subperiods": wf_sub_rows,
                "portfolio_wf_summary": wf_sum_rows,
                "portfolio_monte_carlo": mc_rows,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    manifest = {
        "batch": "lote_empirico_33_portfolio_htf_novos",
        "git_commit_sha": resolve_git_commit_sha(),
        "generated_at_utc": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "bitget_api_calls": 0,
        "cache_source": cache_source_label,
        "holdout_unlocked": False,
        "baseline_rule": "CAP_MARGIN_50PCT",
        "side_policy": "FREE_SIDE",
        "tie_breaker": "VOLUME_24H",
        "mc_iterations": mc_iterations,
        "mc_seed": mc_seed,
        "n_subperiods": n_subperiods,
        "timeframes": list(NEEDED_TIMEFRAMES_33),
        "portfolios": [
            {
                "portfolio_id": p.portfolio_id,
                "group": p.group,
                "member_ids": list(p.member_ids),
                "max_notional_equity_mult": p.max_notional_equity_mult,
            }
            for p in PORTFOLIOS_33
        ],
        "slip_scenarios": [s[0] for s in SLIP_SCENARIOS_33],
        "windows": [w.window_id for w in BATCH13_WINDOWS],
        "profiles": [p.id for p in profiles],
        "caveats": list(BATCH33_CAVEATS),
        "counts": {
            "portfolio_simulations": len(slip_rows) // 3,
            "slip_rows": len(slip_rows),
            "wf_subperiod_runs": len(wf_sub_rows),
            "wf_summary_rows": len(wf_sum_rows),
            "mc_rows": len(mc_rows),
            "total_liquidations": sum(
                int(r["liquidations"]) for r in slip_rows if r["side_slice"] == "TOTAL"
            ),
        },
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    _write_readme(output_dir, manifest, slip_rows, wf_sub_rows, wf_sum_rows, mc_rows)
    return manifest
