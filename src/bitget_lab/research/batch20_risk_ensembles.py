"""Lote Empírico 20 — Controle de Risco em Ensembles (0.5% / 1.0% / 2.0%).

100% offline sobre o cache local do Lote 13 (`_forbid_http`, zero chamadas HTTP à Bitget,
zero holdout novo desbloqueado, `LIVE_TRADING_ENABLED = False`).

Ensembles avaliados (grade fechada 30m, trailing atualizado estritamente no fechamento da barra
nativa, 2 slots globais, 5x isolado, `tie_breaker="volume_24h"`, `taker_taker`, stops nativos):
- `E2_CORE_BALANCEADO`: C05_LONG_HYBRID_4H + C34_LONG_3_5R_30M + C51_SHORT_3_5R_30M
  + C35_SHORT_HYBRID_30M
- `E2_HTF_ONLY`: C05_LONG_HYBRID_4H + S32_LS_HYBRID_6H + S14_LS_2R_6H

Grade de risco por trade: 0.5%, 1.0% e 2.0% (baseline) nas bancas US$ 50 e US$ 20 (5x isolado).
Monte Carlo (1.000 sims, seed fixa 20261230):
- Composto em R (`eq *= max(0.0, 1.0 + (risk_pct / 100.0) * r_mult)`) respeitando o risco % do
  cenário, lado a lado com o bootstrap aditivo em USDT (`run_monte_carlo_bootstrap`).
"""

from __future__ import annotations

import csv
import json
import math
import random
import subprocess
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import AccountProfile
from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.research.batch13_bidirectional import BATCH13_WINDOWS, apply_causal_filter
from bitget_lab.research.batch19_ensemble_robustness import (
    BARS_PER_24H,
    BATCH19_STRATEGIES,
    MC_SEED,
    MC_SIMULATIONS,
    TF_MS,
    _EnsArmed,
    _forbid_http,
    _load_symbol_bundle,
    _percentile,
    run_monte_carlo_bootstrap,
    simulate_multi_tf_portfolio,
)
from bitget_lab.risk import ExitManagementConfig, StopModelConfig
from bitget_lab.strategies import generate_strategy_signals

BATCH20_ENSEMBLES: dict[str, tuple[str, ...]] = {
    "E2_CORE_BALANCEADO": (
        "C05_LONG_HYBRID_4H",
        "C34_LONG_3_5R_30M",
        "C51_SHORT_3_5R_30M",
        "C35_SHORT_HYBRID_30M",
    ),
    "E2_HTF_ONLY": (
        "C05_LONG_HYBRID_4H",
        "S32_LS_HYBRID_6H",
        "S14_LS_2R_6H",
    ),
}

CAPITALS_USDT: tuple[float, ...] = (50.0, 20.0)
RISK_PCT_GRID: tuple[float, ...] = (0.5, 1.0, 2.0)


def build_risk_grid_profiles() -> tuple[AccountProfile, ...]:
    """Constrói os 6 perfis canônicos (US$ 50 / US$ 20 × 0.5% / 1.0% / 2.0% risco, 5x, 2 slots)."""
    profiles: list[AccountProfile] = []
    for cap in CAPITALS_USDT:
        for risk_pct in RISK_PCT_GRID:
            rtag = f"{risk_pct:.1f}".replace(".", "_")
            profiles.append(
                AccountProfile(
                    id=f"ref_{int(cap)}_5x_r{rtag}",
                    label=f"US$ {int(cap)} (5x, risco {risk_pct:.1f}%/trade)",
                    purpose="realistic_validation",
                    is_fictitious_sampling=False,
                    capital_usdt=cap,
                    initial_leverage=5.0,
                    reference_margin_per_position_usdt=cap / 5.0,
                    indicative_notional_per_position_usdt=cap,
                    max_simultaneous_positions=2,
                    max_risk_per_trade_pct=risk_pct,
                    max_total_open_risk_pct=round(2.0 * risk_pct, 4),
                    sizing_mode="risk_and_stop_distance_after_costs",
                    notes="",
                )
            )
    return tuple(profiles)


def run_monte_carlo_compounded_r(
    r_multiples: Sequence[float],
    *,
    risk_pct: float,
    simulations: int = MC_SIMULATIONS,
    seed: int = MC_SEED,
) -> dict[str, Any]:
    """Bootstrap composto em R (N sims, seed fixa) respeitando o risco % por trade do cenário."""
    n = len(r_multiples)
    if n == 0 or risk_pct <= 0.0:
        return {
            "comp_p50_ret_pct": 0.0,
            "comp_p05_ret_pct": 0.0,
            "comp_max_dd_p95_pct": 0.0,
            "comp_prob_loss_pct": 0.0,
        }
    rng = random.Random(seed)
    risk_frac = risk_pct / 100.0
    final_rets: list[float] = []
    max_dds: list[float] = []
    losses = 0
    for _ in range(simulations):
        sample = rng.choices(r_multiples, k=n)
        eq = 1.0
        peak = 1.0
        mdd = 0.0
        for rm in sample:
            eq = max(0.0, eq * (1.0 + risk_frac * rm))
            if eq > peak:
                peak = eq
            elif peak > 0.0:
                mdd = max(mdd, 100.0 * (peak - eq) / peak)
            if eq == 0.0:
                mdd = 100.0
                break
        ret = 100.0 * (eq - 1.0)
        final_rets.append(ret)
        max_dds.append(mdd)
        if ret < 0.0:
            losses += 1
    final_rets.sort()
    max_dds.sort()
    return {
        "comp_p50_ret_pct": round(_percentile(final_rets, 50.0), 2),
        "comp_p05_ret_pct": round(_percentile(final_rets, 5.0), 2),
        "comp_max_dd_p95_pct": round(_percentile(max_dds, 95.0), 2),
        "comp_prob_loss_pct": round(100.0 * losses / simulations, 2),
    }


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", encoding="utf-8", newline="") as fp:
        w = csv.DictWriter(fp, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def run_batch20_study(*, cache_dir: Path, output_dir: Path) -> dict[str, Any]:
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    output_dir.mkdir(parents=True, exist_ok=True)
    api = BitgetPublicClient(
        cache=MarketDataCache(cache_dir),
        http_get=_forbid_http,
        request_interval_seconds=0.0,
    )
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    specs_map = {s.name: s for s in BATCH19_STRATEGIES}
    needed_names = sorted({m for members in BATCH20_ENSEMBLES.values() for m in members})
    profiles = build_risk_grid_profiles()

    results_rows: list[dict[str, Any]] = []
    attr_rows: list[dict[str, Any]] = []
    mc_rows: list[dict[str, Any]] = []
    symbols_by_window: dict[str, int] = {}

    cache_candles_dir = cache_dir / "candles"
    all_symbols = sorted(p.name for p in cache_candles_dir.iterdir() if p.is_dir())

    for win in BATCH13_WINDOWS:
        wid = win.window_id
        window_months = (win.end_ms - win.start_ms) / (30.4375 * 86_400_000)
        bundles: dict[str, dict[str, Any]] = {}
        for sym in all_symbols:
            if sym not in contracts:
                continue
            sym_dir = cache_candles_dir / sym
            req_30 = sym_dir / f"{sym}_30m_market_{win.start_ms}_{win.end_ms}.json"
            req_1h = sym_dir / f"{sym}_1H_market_{win.start_ms}_{win.end_ms}.json"
            if not req_30.exists() or not req_1h.exists():
                continue
            b = _load_symbol_bundle(api, sym, win.start_ms, win.end_ms)
            if b["series"]["30m"] and b["series"]["2H"]:
                bundles[sym] = b
        symbols_by_window[wid] = len(bundles)
        print(f"[Lote 20 {wid}] symbols={len(bundles)} months={window_months:.2f}", flush=True)

        native_close_map: dict[tuple[str, str], dict[int, tuple[float, float]]] = {}
        for sym, b in bundles.items():
            for tf in ("30m", "4H", "6H"):
                brs = b["series"][tf]
                av = b["atrs"][tf]
                native_close_map[(sym, tf)] = {
                    br.close_timestamp_ms: (br.close, av[i])
                    for i, br in enumerate(brs)
                    if math.isfinite(av[i]) and av[i] > 0.0
                }

        armed_by_strat: dict[str, list[_EnsArmed]] = {}
        for sname in needed_names:
            spec = specs_map[sname]
            exit_cfg = spec.exit_mode.to_exit_config(spec.timeframe)
            lookback = BARS_PER_24H[spec.timeframe]
            tf_ms = TF_MS[spec.timeframe]
            evs: list[_EnsArmed] = []
            for sym, b in sorted(bundles.items()):
                brs = b["series"][spec.timeframe]
                av = b["atrs"][spec.timeframe]
                pq = b["qvols"][spec.timeframe]
                if len(brs) < 30:
                    continue
                raw_e, _ = generate_strategy_signals(
                    strategy_id=spec.strategy_id,
                    bars=brs,
                    side_mode=spec.side_mode,
                    stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                    exit_config=ExitManagementConfig(
                        target_r_multiple=2.0, allow_signal_exit=False
                    ),
                )
                filt_e = apply_causal_filter(raw_e, brs, b["macro_4h"], spec.filter_mode)
                for sig in filt_e:
                    si = sig.signal_bar_index
                    if not (0 <= si < len(brs) - 1):
                        continue
                    a_val = av[si]
                    if not math.isfinite(a_val) or a_val <= 0.0:
                        continue
                    score = pq[si + 1] - pq[max(0, si - lookback + 1)]
                    arm_ts = brs[si].close_timestamp_ms
                    eb = 1 if sig.order_type == "MARKET_NEXT_OPEN" else sig.expiry_bars
                    exp_ts = arm_ts + eb * tf_ms
                    evs.append(
                        _EnsArmed(
                            spec.name, sym, sig, exit_cfg, spec.timeframe, arm_ts, exp_ts,
                            a_val, score,
                        )
                    )
            armed_by_strat[sname] = evs

        exec_30m = {sym: (contracts[sym], bundles[sym]["series"]["30m"]) for sym in sorted(bundles)}

        for ens_id, members in BATCH20_ENSEMBLES.items():
            combined_evs: list[_EnsArmed] = []
            for mname in members:
                combined_evs.extend(armed_by_strat[mname])
            for prof in profiles:
                res = simulate_multi_tf_portfolio(
                    exec_bars_by_sym=exec_30m,
                    exec_timeframe="30m",
                    armed_events=combined_evs,
                    native_bars_close_map=native_close_map,
                    profile=prof,
                    exec_mode="taker_taker",
                    window_months=window_months,
                )
                m = res["metrics"]
                trades = res["closed_trades"]
                results_rows.append(
                    {
                        "window_id": wid,
                        "symbols_count": len(bundles),
                        "ensemble_id": ens_id,
                        "capital_usdt": prof.capital_usdt,
                        "risk_pct": prof.max_risk_per_trade_pct,
                        "max_total_risk_pct": prof.max_total_open_risk_pct,
                        "profile_id": prof.id,
                        **m,
                    }
                )

                tot_tr = len(trades)
                tot_abs = sum(abs(t.net_pnl) for t in trades)
                for mname in members:
                    sub = [t for t in trades if t.strategy_name == mname]
                    spnl = sum(t.net_pnl for t in sub)
                    sabs = sum(abs(t.net_pnl) for t in sub)
                    attr_rows.append(
                        {
                            "window_id": wid,
                            "ensemble_id": ens_id,
                            "capital_usdt": prof.capital_usdt,
                            "risk_pct": prof.max_risk_per_trade_pct,
                            "strategy_name": mname,
                            "timeframe": specs_map[mname].timeframe,
                            "trades": len(sub),
                            "trade_share_pct": round(100.0 * len(sub) / tot_tr, 2)
                            if tot_tr
                            else 0.0,
                            "net_pnl_usdt": round(spnl, 4),
                            "abs_pnl_share_pct": round(100.0 * sabs / tot_abs, 2)
                            if tot_abs
                            else 0.0,
                            "win_rate_pct": round(
                                100.0 * sum(1 for t in sub if t.net_pnl > 0) / len(sub), 2
                            )
                            if sub
                            else 0.0,
                        }
                    )

                mc_comp = run_monte_carlo_compounded_r(
                    [t.r_mult for t in trades],
                    risk_pct=prof.max_risk_per_trade_pct,
                )
                mc_add = run_monte_carlo_bootstrap(
                    [t.net_pnl for t in trades],
                    capital_usdt=prof.capital_usdt,
                )
                mc_rows.append(
                    {
                        "window_id": wid,
                        "ensemble_id": ens_id,
                        "capital_usdt": prof.capital_usdt,
                        "risk_pct": prof.max_risk_per_trade_pct,
                        "trades_count": len(trades),
                        "actual_ret_pct": m["net_return_pct"],
                        "actual_max_dd_pct": m["max_drawdown_pct"],
                        "simulations": MC_SIMULATIONS,
                        "seed": MC_SEED,
                        **mc_comp,
                        "add_p50_ret_pct": mc_add["p50_ret_pct"],
                        "add_p05_ret_pct": mc_add["p05_ret_pct"],
                        "add_max_dd_p95_pct": mc_add["max_dd_p95_pct"],
                        "add_prob_loss_pct": mc_add["prob_loss_pct"],
                    }
                )

    _write_csv(output_dir / "portfolio_risk_grid.csv", results_rows)
    _write_csv(output_dir / "strategy_attribution.csv", attr_rows)
    _write_csv(output_dir / "monte_carlo_comp_vs_add.csv", mc_rows)

    git_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    manifest = {
        "batch": "lote_empirico_20_risco_ensembles",
        "git_commit_sha": git_sha,
        "generated_at_utc": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_trading_enabled": False,
        "bitget_api_calls": 0,
        "holdout_unlocked": False,
        "exec_mode": "taker_taker",
        "exec_grid_timeframe": "30m",
        "leverage": 5.0,
        "max_simultaneous_positions": 2,
        "tie_breaker": "volume_24h",
        "capitals_usdt": list(CAPITALS_USDT),
        "risk_pct_grid": list(RISK_PCT_GRID),
        "mc_simulations": MC_SIMULATIONS,
        "mc_seed": MC_SEED,
        "symbols_by_window": symbols_by_window,
        "ensembles": {k: list(v) for k, v in BATCH20_ENSEMBLES.items()},
        "counts": {
            "portfolio_rows": len(results_rows),
            "attribution_rows": len(attr_rows),
            "monte_carlo_rows": len(mc_rows),
        },
        "caveats": [
            "offline_cache_only: zero chamadas HTTP à Bitget; 100% cache local do Lote 13.",
            "native_production_stops: C05/C34/C51/C35 usam stop explícito nativo; S32/S14 usam "
            "ATR(14)*2.0x nativo.",
            "mixed_tf_execution_grid: ambos os ensembles rodam na grade fechada de 30m com "
            "arm_ts = close_timestamp_ms da barra nativa e trailing apenas no fechamento nativo.",
            "mc_compounded_r_vs_additive: simulação composta em R aplica risco % constante sobre "
            "o equity corrente usando r_mult real dos trades fechados; bootstrap aditivo soma PnL "
            "em USDT (onde perdas compostas tardias podem atingir piso 0).",
            "availability_2024: INITUSDT, HOMEUSDT e SKYAIUSDT ausentes em W2_2024 (zero "
            "imputação).",
        ],
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    _write_readme(output_dir / "README.md", manifest=manifest, rows=results_rows, mc=mc_rows)
    return manifest


def _write_readme(
    path: Path,
    *,
    manifest: dict[str, Any],
    rows: list[dict[str, Any]],
    mc: list[dict[str, Any]],
) -> None:
    lines = [
        "# Lote Empírico 20 — Controle de Risco em Ensembles (`0.5%` / `1.0%` / `2.0%`)",
        "",
        f"- **Gerado em (UTC):** `{manifest['generated_at_utc']}` | **Commit:** "
        f"`{manifest['git_commit_sha'][:7]}`",
        "- **Travas:** `LIVE_TRADING_ENABLED = False`, `bitget_api_calls = 0`, "
        "`holdout_unlocked = false`.",
        "- **Configuração:** `taker_taker`, `5x` isolado, `2` slots globais, "
        "`tie_breaker=\"volume_24h\"`, grade fechada `30m`.",
        f"- **Cobertura:** `{manifest['symbols_by_window']}`.",
        "",
        "## 1. Grade de Risco (`portfolio_risk_grid.csv`)",
        "",
        "| Janela | Ensemble | Banca | Risco | Tr (tr/m) | WR% | Ret% | PF | E[R] | DD% | St03% | "
        "L/S PnL | Liq | Rej (`maxP/minQ/minN/liqS/noM`) |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---|",
    ]
    for r in rows:
        flag = "*" if r["insufficient_evidence"] else ""
        rej_s = (
            f"{r['rej_maxP']}/{r['rej_minQ']}/{r['rej_minN']}/{r['rej_liqS']}/{r['rej_noM']}"
        )
        lines.append(
            f"| `{r['window_id'][:2]}` | `{r['ensemble_id']}` | {int(r['capital_usdt'])} | "
            f"{r['risk_pct']:.1f}% | {r['trades_closed']}{flag} ({r['trades_per_month']}) | "
            f"{r['win_rate_pct']}% | {r['net_return_pct']}% | {r['profit_factor']} | "
            f"{r['expectancy_r']} | {r['max_drawdown_pct']}% | {r['stress_003_net_pct']}% | "
            f"{r['long_net_usdt']:+.2f}/{r['short_net_usdt']:+.2f} | {r['liquidations']} | "
            f"`{rej_s}` |"
        )

    lines.extend(
        [
            "",
            "## 2. Monte Carlo (`1.000` sims, seed `20261230`): Composto em R vs Aditivo USDT",
            "",
            "| Janela | Ensemble | Banca | Risco | Atual% | C-p50% | C-p05% | C-DD95% | "
            "C-P(loss)% | A-p50% | A-p05% | A-DD95% | A-P(loss)% |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for r in mc:
        lines.append(
            f"| `{r['window_id'][:2]}` | `{r['ensemble_id']}` | {int(r['capital_usdt'])} | "
            f"{r['risk_pct']:.1f}% | {r['actual_ret_pct']}% | {r['comp_p50_ret_pct']}% | "
            f"{r['comp_p05_ret_pct']}% | {r['comp_max_dd_p95_pct']}% | "
            f"{r['comp_prob_loss_pct']}% | {r['add_p50_ret_pct']}% | "
            f"{r['add_p05_ret_pct']}% | {r['add_max_dd_p95_pct']}% | {r['add_prob_loss_pct']}% |"
        )

    lines.extend(["", "## Ressalvas", ""])
    for c in manifest["caveats"]:
        lines.append(f"- {c}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
