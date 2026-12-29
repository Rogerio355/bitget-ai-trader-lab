"""Lote Empírico 17 — Varredura Sistemática EXCLUSIVA de LONG em `15m` (Multi-Regime).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; zero API keys; isolamento absoluto do bitget-ai-trader.
- Sem alterações nos 13 workflows de paper trading, painel unificado ou branches paper-state/*.
- Nenhum holdout novo desbloqueado.
- Duas janelas opostas:
  * W1_2025_2026_BEAR_MIX: 2025-07-01..2026-12-25 UTC (20 moedas)
  * W2_2024_BULL_MIX: 2024-01-01..2025-01-01 UTC (17 moedas reais; zero imputação para
    INITUSDT, HOMEUSDT e SKYAIUSDT)
- Catálogo completo: 122 templates, SOMENTE lado `LONG`, timeframe `15m`.
- Saídas: fixed_2_0r, fixed_3_5r, hybrid_p50_2_0r_be_trail (stop inicial ATR 2.0x).
- Filtros causais: 4H_EMA200_CAUSAL e LOCAL_EMA100_CAUSAL.
- Execução: taker_taker e maker_taker realista (todas as saídas sempre taker).
- Ressalva explícita: maker_taker em OHLCV não modela fila do livro, execução parcial nem non-fill.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import load_lab_config
from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.metrics import resolve_git_commit_sha
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch4_market_wide import _MTF_STRATEGY_IDS
from bitget_lab.research.batch5_maker_taker import _merge_mark_bars
from bitget_lab.research.batch11_exits import (
    _compute_atr_filled,
    iso_utc,
    write_csv,
)
from bitget_lab.research.batch12_ltf_scan import (
    BATCH12_EXEC_MODES,
    BATCH12_EXIT_MODES,
    BATCH12_SYMBOLS,
    run_fast_causal_exit_sim,
)
from bitget_lab.research.batch13_bidirectional import (
    BATCH13_WINDOWS,
    FilterMode,
    WindowSpec,
    apply_causal_filter,
    simulate_bidirectional_portfolio,
)
from bitget_lab.research.batch16_long_ltf import (
    BATCH16_FILTERS,
    C34_BASELINE_KEY,
    _build_long_filter_masks,
    _load_long_strategy_ids,
    aggregate_phase1_and_select_survivors,
)
from bitget_lab.risk import ContractSpec, ExitManagementConfig, StopModelConfig
from bitget_lab.strategies import generate_strategy_signals

BATCH17_TIMEFRAME = "15m"
C34_30M_BASELINE_CSV = Path("reports/lote_empirico_16_long_ltf/phase2_portfolio_results.csv")

BATCH17_CAVEATS: tuple[str, ...] = (
    "maker_taker_ohlcv: simulação em barras OHLCV não modela posição na fila do livro de "
    "ofertas, execução parcial nem não-preenchimento (non-fill) de ordens limite maker; "
    "stop-loss, trailing e breakeven são sempre executados como taker (0,06% / 3 bps).",
    "availability_2024: moedas listadas após 2024-01-01 participam apenas com seus candles "
    "reais disponíveis (zero imputação); INITUSDT, HOMEUSDT e SKYAIUSDT inexistem em W2_2024 "
    "e são documentadas em availability_2024.csv.",
    "no_new_holdout_unlocked: estudo multi-regime sobre W1_2025_2026_BEAR_MIX e W2_2024_BULL_MIX "
    "sem desbloquear nenhum holdout novo.",
    "baseline_30m_reference: deltas contra C34_LONG_3_5R | 30m utilizam os resultados exatos "
    "auditados no Lote 16 (mesmas janelas W1/W2, mesmas moedas, mesmos perfis e custos).",
)


def _collect_15m_and_4h(
    *,
    api: BitgetPublicClient,
    symbol: str,
    window: WindowSpec,
    macro_warmup_days: int = 45,
) -> tuple[tuple[OHLCVBar, ...], tuple[OHLCVBar, ...], list[dict[str, Any]], dict[str, Any]]:
    """Coleta 15m (market + mark) e 4H (com warmup causal) via API pública ou cache local."""
    mkt, qm = api.fetch_candles(
        symbol=symbol,
        timeframe=BATCH17_TIMEFRAME,
        start_ms=window.start_ms,
        end_ms=window.end_ms,
        is_mark_price=False,
    )
    mark, qk = api.fetch_candles(
        symbol=symbol,
        timeframe=BATCH17_TIMEFRAME,
        start_ms=window.start_ms,
        end_ms=window.end_ms,
        is_mark_price=True,
    )
    merged = _merge_mark_bars(mkt, mark)

    start_4h = window.start_ms - macro_warmup_days * 24 * 3_600_000
    macro_4h, q4 = api.fetch_candles(
        symbol=symbol,
        timeframe="4H",
        start_ms=start_4h,
        end_ms=window.end_ms,
        is_mark_price=False,
    )
    q_rows: list[dict[str, Any]] = []
    for tf, kind, q in (
        (BATCH17_TIMEFRAME, "market", qm),
        (BATCH17_TIMEFRAME, "mark", qk),
        ("4H", "market", q4),
    ):
        q_rows.append(
            {
                "window_id": window.window_id,
                "symbol": symbol,
                "timeframe": tf,
                "kind": kind,
                "raw_count": q.raw_count,
                "valid_count": q.valid_count,
                "gaps_count": len(q.gaps),
                "missing_bars_total": q.missing_bars_total,
                "is_clean": q.is_clean,
                "first_bar_utc": iso_utc(q.first_timestamp_ms),
                "last_bar_open_utc": iso_utc(q.last_timestamp_ms),
            }
        )
    avail = {
        "window_id": window.window_id,
        "symbol": symbol,
        "bars_15m": len(merged),
        "bars_4h": len(macro_4h),
        "first_15m_utc": iso_utc(merged[0].timestamp_ms) if merged else "",
        "last_15m_utc": iso_utc(merged[-1].close_timestamp_ms) if merged else "",
        "available": len(merged) >= 200,
    }
    return merged, macro_4h, q_rows, avail


def select_phase2_candidates(
    *,
    all_summary: Sequence[dict[str, Any]],
    survivors: Sequence[dict[str, Any]],
    top_k: int = 12,
) -> list[tuple[str, str, FilterMode]]:
    """Seleciona até `top_k` configs únicas priorizando sobreviventes TT e MT + C34 15m."""
    tt_surv = [r for r in survivors if r["exec_mode"] == "taker_taker"]
    mt_surv = [r for r in survivors if r["exec_mode"] == "maker_taker"]

    selected: list[tuple[str, str, FilterMode]] = []

    def _add_from(rows: Sequence[dict[str, Any]], limit: int) -> None:
        added = 0
        for r in rows:
            if len(selected) >= top_k or added >= limit:
                break
            ck = (str(r["strategy_id"]), str(r["exit_mode"]), r["filter_mode"])
            if ck not in selected:
                selected.append(ck)
                added += 1

    # Reserva espaço equilibrado para sobreviventes taker_taker e maker_taker
    _add_from(tt_surv, max(1, top_k // 2))
    _add_from(mt_surv, max(1, top_k - len(selected)))
    _add_from(survivors, top_k - len(selected))
    if not selected:
        _add_from(all_summary, top_k)
    if C34_BASELINE_KEY not in selected:
        selected.append(C34_BASELINE_KEY)
    return selected


def _load_c34_30m_reference(
    csv_path: Path = C34_30M_BASELINE_CSV,
) -> dict[tuple[str, str, str], dict[str, Any]]:
    ref: dict[tuple[str, str, str], dict[str, Any]] = {}
    if not csv_path.exists():
        return ref
    with csv_path.open(encoding="utf-8") as fp:
        for r in csv.DictReader(fp):
            if str(r.get("is_c34_baseline")) == "True":
                ref[(r["window_id"], r["profile_id"], r["exec_mode"])] = r
    return ref


def run_batch17_shard(
    *,
    shard_index: int,
    num_shards: int,
    output_dir: Path,
    cache_dir: Path,
    request_interval_seconds: float = 0.08,
) -> dict[str, Any]:
    """Coleta 1 shard (W1+W2 em 15m+4H) e executa Fase 1 (122 templates LONG) no shard."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    syms = tuple(s for i, s in enumerate(BATCH12_SYMBOLS) if i % num_shards == shard_index)
    strategy_ids = _load_long_strategy_ids()

    out_s = output_dir / "shards" / f"shard_{shard_index}"
    out_s.mkdir(parents=True, exist_ok=True)
    api = BitgetPublicClient(
        cache=MarketDataCache(cache_dir), request_interval_seconds=request_interval_seconds
    )
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}

    q_all: list[dict[str, Any]] = []
    av_all: list[dict[str, Any]] = []
    p1_rows: list[dict[str, Any]] = []
    stop_cfg = StopModelConfig(mode="atr", atr_multiplier=2.0)
    exit_stub = ExitManagementConfig(target_r_multiple=2.0, allow_signal_exit=False)

    for win in BATCH13_WINDOWS:
        for sym in syms:
            if sym not in contracts:
                continue
            bars, macro_4h, q_rows, avail = _collect_15m_and_4h(
                api=api, symbol=sym, window=win
            )
            q_all.extend(q_rows)
            av_all.append(avail)
            print(
                f"[shard {shard_index}] {win.window_id} {sym}: "
                f"15m={avail['bars_15m']} 4H={avail['bars_4h']} avail={avail['available']}",
                flush=True,
            )
            if not avail["available"]:
                continue
            ct = contracts[sym]
            atr14 = _compute_atr_filled(bars, ct.tick_size, 14)
            masks = _build_long_filter_masks(bars, macro_4h)

            for sid in strategy_ids:
                raw_e, _ = generate_strategy_signals(
                    strategy_id=sid,
                    bars=bars,
                    side_mode="LONG",
                    stop_config=stop_cfg,
                    exit_config=exit_stub,
                    htf_bars=macro_4h if sid in _MTF_STRATEGY_IDS else None,
                )
                if not raw_e:
                    continue
                for fmode in BATCH16_FILTERS:
                    fmask = masks[fmode]
                    filt_e = [
                        e
                        for e in raw_e
                        if 0 <= e.signal_bar_index < len(fmask) and fmask[e.signal_bar_index]
                    ]
                    if not filt_e:
                        continue
                    for ex in BATCH12_EXIT_MODES:
                        sim = run_fast_causal_exit_sim(
                            contract=ct,
                            bars=bars,
                            atr14=atr14,
                            entries=filt_e,
                            exit_mode=ex,
                            timeframe=BATCH17_TIMEFRAME,
                        )
                        for em in BATCH12_EXEC_MODES:
                            p = sim[em]
                            if p["trades_closed"] == 0:
                                continue
                            p1_rows.append(
                                {
                                    "window_id": win.window_id,
                                    "symbol": sym,
                                    "strategy_id": sid,
                                    "exit_mode": ex.mode_id,
                                    "filter_mode": fmode,
                                    "exec_mode": em,
                                    "trades_closed": p["trades_closed"],
                                    "wins_count": p["wins_count"],
                                    "net_sum_usdt": p["net_sum_usdt"],
                                    "gross_wins_usdt": p["gross_wins_usdt"],
                                    "gross_losses_usdt": p["gross_losses_usdt"],
                                    "r_sum": p["r_sum"],
                                    "st01_net_usdt": p["st01_net_usdt"],
                                    "st03_net_usdt": p["st03_net_usdt"],
                                    "liquidations": p["liquidations"],
                                }
                            )
            print(
                f"[shard {shard_index}] {win.window_id} {sym}: fase1 done "
                f"(cum_rows={len(p1_rows)})",
                flush=True,
            )

    write_csv(out_s / "quality.csv", q_all)
    write_csv(out_s / "availability.csv", av_all)
    write_csv(out_s / "phase1_per_symbol.csv", p1_rows)
    return {
        "shard_index": shard_index,
        "symbols": list(syms),
        "quality_rows": len(q_all),
        "phase1_rows": len(p1_rows),
    }


def _write_readme(
    output_dir: Path,
    manifest: dict[str, Any],
    tt_surv: list[dict[str, Any]],
    mt_surv: list[dict[str, Any]],
    phase2_rows: list[dict[str, Any]],
    c34_30m_ref: dict[tuple[str, str, str], dict[str, Any]],
) -> None:
    c = manifest["counts"]
    w1_n = manifest["symbols_available_by_window"].get("W1_2025_2026_BEAR_MIX", 0)
    w2_n = manifest["symbols_available_by_window"].get("W2_2024_BULL_MIX", 0)
    lines = [
        "# Lote Empírico 17 — Varredura Sistemática de `LONG` em `15m` (Multi-Regime)",
        "",
        f"- **Janelas:** `W1_2025_2026_BEAR_MIX` ({w1_n} moedas) "
        f"vs `W2_2024_BULL_MIX` ({w2_n} moedas reais, zero imputação).",
        "- **Travas:** `LIVE_TRADING_ENABLED = False`, zero API keys, nenhum holdout novo.",
        f"- **Fase 1:** `122` templates `LONG` × `3` saídas × `2` filtros × `2` execuções = "
        f"`{c['phase1_configs_evaluated']}` configs (`{c['phase1_per_symbol_rows']}` linhas).",
        "- **Sobreviventes do gate (`net > 0`, `n >= 30`, `>= 55%` moedas pos. em W1 e W2):** "
        f"`{c['phase1_survivors_taker_taker']}` em `taker_taker` · "
        f"**`{c['phase1_survivors_maker_taker']}` em `maker_taker`**.",
        f"- **Fase 2 (carteira 2 slots, 5x, `volume_24h`):** `{c['phase2_candidates_count']}` "
        f"candidatos únicos, `{c['phase2_portfolio_simulations']}` sims, "
        f"`{c['phase2_liquidations']}` liquidações.",
        "",
        "## 1. Sobreviventes Fase 1 — `taker_taker` (Top 12)",
        "",
        "| Estrat. | Saída | Filtro | W1 tr | W1 %pos | W1 PF | W1 E[R] | W1 St03 "
        "| W2 tr | W2 %pos | W2 PF | W2 E[R] | W2 St03 |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    if tt_surv:
        for r in tt_surv[:12]:
            lines.append(
                f"| `{r['strategy_id']}` | `{r['exit_mode']}` | `{r['filter_mode']}` "
                f"| {r['w1_trades']} | {r['w1_pct_coins_pos']}% | {r['w1_pf']} | {r['w1_er']:+.4f} "
                f"| {r['w1_st03_usdt']:+.1f} | {r['w2_trades']} | {r['w2_pct_coins_pos']}% "
                f"| {r['w2_pf']} | {r['w2_er']:+.4f} | {r['w2_st03_usdt']:+.1f} |"
            )
    else:
        lines.append(
            "| _Nenhum sobrevivente em `taker_taker`._ | — | — | — | — | — | — | — | — | — "
            "| — | — | — |"
        )

    lines += [
        "",
        "## 2. Sobreviventes Fase 1 — `maker_taker` realista (Top 12)",
        "",
        "| Estrat. | Saída | Filtro | W1 tr | W1 %pos | W1 PF | W1 E[R] | W1 St03 "
        "| W2 tr | W2 %pos | W2 PF | W2 E[R] | W2 St03 |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    if mt_surv:
        for r in mt_surv[:12]:
            lines.append(
                f"| `{r['strategy_id']}` | `{r['exit_mode']}` | `{r['filter_mode']}` "
                f"| {r['w1_trades']} | {r['w1_pct_coins_pos']}% | {r['w1_pf']} | {r['w1_er']:+.4f} "
                f"| {r['w1_st03_usdt']:+.1f} | {r['w2_trades']} | {r['w2_pct_coins_pos']}% "
                f"| {r['w2_pf']} | {r['w2_er']:+.4f} | {r['w2_st03_usdt']:+.1f} |"
            )
    else:
        lines.append(
            "| _Nenhum sobrevivente em `maker_taker`._ | — | — | — | — | — | — | — | — | — "
            "| — | — | — |"
        )

    lines += [
        "",
        "## 3. Fase 2 — Carteira Multi-Ativo (`reference_50_5x`, 2 slots, 5x, `volume_24h`)",
        "",
        "| Estrat. | Saída | Filtro | Exec | W1 tr | W1 Ret% | W1 PF | W1 DD% | W1 St03% "
        "| W2 tr | W2 Ret% | W2 PF | W2 DD% | W2 St03% |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    by_cfg: dict[tuple[str, str, str, str], dict[str, dict[str, Any]]] = {}
    for r in phase2_rows:
        if r["profile_id"] != "reference_50_5x":
            continue
        k = (r["strategy_id"], r["exit_mode"], r["filter_mode"], r["exec_mode"])
        by_cfg.setdefault(k, {})[r["window_id"]] = r

    for (sid, ex_id, fm, em), wm in sorted(
        by_cfg.items(),
        key=lambda kv: -min(
            float(kv[1].get("W1_2025_2026_BEAR_MIX", {}).get("net_return_pct", -999)),
            float(kv[1].get("W2_2024_BULL_MIX", {}).get("net_return_pct", -999)),
        ),
    ):
        w1 = wm.get("W1_2025_2026_BEAR_MIX", {})
        w2 = wm.get("W2_2024_BULL_MIX", {})
        lines.append(
            f"| `{sid}` | `{ex_id}` | `{fm}` | `{em}` "
            f"| {w1.get('trades_closed', 0)} | {w1.get('net_return_pct', 0)}% "
            f"| {w1.get('profit_factor')} | {w1.get('max_drawdown_pct')}% "
            f"| {w1.get('stress_003_net_pct', 0)}% "
            f"| {w2.get('trades_closed', 0)} | {w2.get('net_return_pct', 0)}% "
            f"| {w2.get('profit_factor')} | {w2.get('max_drawdown_pct')}% "
            f"| {w2.get('stress_003_net_pct', 0)}% |"
        )

    if c34_30m_ref:
        lines += [
            "",
            "## 4. Baseline de Referência — `C34_LONG_3_5R | 30m` (Lote 16, `reference_50_5x`)",
            "",
            "| Janela | Exec | Trades | Ret% | PF | E[R] | DD% | St03% |",
            "|---|---|---:|---:|---:|---:|---:|---:|",
        ]
        for w in ("W1_2025_2026_BEAR_MIX", "W2_2024_BULL_MIX"):
            for em in ("taker_taker", "maker_taker"):
                b = c34_30m_ref.get((w, "reference_50_5x", em))
                if b:
                    lines.append(
                        f"| `{w}` | `{em}` | {b['trades_closed']} | {b['net_return_pct']}% "
                        f"| {b['profit_factor']} | {b['expectancy_r']} "
                        f"| {b['max_drawdown_pct']}% | {b['stress_003_net_pct']}% |"
                    )

    lines += ["", "## 5. Ressalvas", ""]
    for c_txt in BATCH17_CAVEATS:
        lines.append(f"- {c_txt}")
    (output_dir / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_batch17_aggregate_and_phase2(
    *,
    num_shards: int,
    output_dir: Path,
    cache_dir: Path,
    top_k_phase2: int = 12,
) -> dict[str, Any]:
    """Consolida os 10 shards, separa TT vs MT na Fase 1 e executa Fase 2 em carteira."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    all_q: list[dict[str, Any]] = []
    all_av: list[dict[str, Any]] = []
    p1_rows: list[dict[str, Any]] = []
    for idx in range(num_shards):
        sd = output_dir / "shards" / f"shard_{idx}"
        with (sd / "quality.csv").open(encoding="utf-8") as fp:
            all_q.extend(csv.DictReader(fp))
        with (sd / "availability.csv").open(encoding="utf-8") as fp:
            all_av.extend(csv.DictReader(fp))
        with (sd / "phase1_per_symbol.csv").open(encoding="utf-8") as fp:
            for r in csv.DictReader(fp):
                p1_rows.append(
                    {
                        **r,
                        "trades_closed": int(r["trades_closed"]),
                        "wins_count": int(r["wins_count"]),
                        "net_sum_usdt": float(r["net_sum_usdt"]),
                        "gross_wins_usdt": float(r["gross_wins_usdt"]),
                        "gross_losses_usdt": float(r["gross_losses_usdt"]),
                        "r_sum": float(r["r_sum"]),
                        "st01_net_usdt": float(r["st01_net_usdt"]),
                        "st03_net_usdt": float(r["st03_net_usdt"]),
                        "liquidations": int(r["liquidations"]),
                    }
                )

    avail_counts: dict[str, int] = {}
    for w in BATCH13_WINDOWS:
        avail_counts[w.window_id] = sum(
            1 for r in all_av if r["window_id"] == w.window_id and str(r["available"]) == "True"
        )

    strategy_ids = _load_long_strategy_ids()
    all_summary, survivors = aggregate_phase1_and_select_survivors(
        per_symbol_rows=p1_rows,
        strategy_ids=strategy_ids,
        symbols_available_by_window=avail_counts,
    )
    tt_surv = [r for r in survivors if r["exec_mode"] == "taker_taker"]
    mt_surv = [r for r in survivors if r["exec_mode"] == "maker_taker"]
    selected_keys = select_phase2_candidates(
        all_summary=all_summary, survivors=survivors, top_k=top_k_phase2
    )
    exit_map = {e.mode_id: e for e in BATCH12_EXIT_MODES}

    def _forbid_http(url: str, params: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError(f"OFFLINE_CACHE_ONLY: HTTP call forbidden ({url}, {params})")

    api = BitgetPublicClient(
        cache=MarketDataCache(cache_dir),
        http_get=_forbid_http,
        request_interval_seconds=0.0,
    )
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    cfg = load_lab_config()
    p20, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    c34_30m_ref = _load_c34_30m_reference()

    phase2_rows: list[dict[str, Any]] = []
    for win in BATCH13_WINDOWS:
        assets_15m: dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]] = {}
        macro_map: dict[str, tuple[OHLCVBar, ...]] = {}
        atr_map: dict[str, list[float]] = {}
        qvol_map: dict[str, list[float]] = {}

        for sym in BATCH12_SYMBOLS:
            if sym not in contracts:
                continue
            bars, macro_4h, _, avail = _collect_15m_and_4h(api=api, symbol=sym, window=win)
            if not avail["available"]:
                continue
            ct = contracts[sym]
            assets_15m[sym] = (ct, bars)
            macro_map[sym] = macro_4h
            atr_map[sym] = _compute_atr_filled(bars, ct.tick_size, 14)
            pq = [0.0] * (len(bars) + 1)
            for bi, b in enumerate(bars):
                pq[bi + 1] = pq[bi] + max(0.0, b.volume * b.close)
            qvol_map[sym] = pq

        print(
            f"[Fase 2] {win.window_id}: syms={len(assets_15m)} candidates={len(selected_keys)}",
            flush=True,
        )
        raw_cache: dict[str, dict[str, list[EntrySignal]]] = {}
        for sid, ex_id, fmode in selected_keys:
            if sid not in raw_cache:
                d: dict[str, list[EntrySignal]] = {}
                for sym, (_, bars) in assets_15m.items():
                    re_e, _ = generate_strategy_signals(
                        strategy_id=sid,
                        bars=bars,
                        side_mode="LONG",
                        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                        exit_config=ExitManagementConfig(
                            target_r_multiple=2.0, allow_signal_exit=False
                        ),
                        htf_bars=macro_map[sym] if sid in _MTF_STRATEGY_IDS else None,
                    )
                    d[sym] = re_e
                raw_cache[sid] = d

            filt_by_sym = {
                sym: apply_causal_filter(
                    raw_cache[sid][sym], assets_15m[sym][1], macro_map[sym], fmode
                )
                for sym in raw_cache[sid]
            }
            ex_spec = exit_map[ex_id]
            for prof in (p50, p20):
                for em in BATCH12_EXEC_MODES:
                    sim = simulate_bidirectional_portfolio(
                        assets_data=assets_15m,
                        signals_by_sym=filt_by_sym,
                        atr_by_sym=atr_map,
                        qvol_by_sym=qvol_map,
                        exit_mode=ex_spec,
                        timeframe=BATCH17_TIMEFRAME,
                        profile=prof,
                        exec_mode=em,
                        tie_breaker="volume_24h",
                    )
                    tot_row = next(x for x in sim["rows"] if x["side_slice"] == "TOTAL")
                    cap = prof.capital_usdt
                    ref30 = c34_30m_ref.get((win.window_id, prof.id, em))
                    d_ret = (
                        round(float(tot_row["net_return_pct"]) - float(ref30["net_return_pct"]), 2)
                        if ref30
                        else None
                    )
                    d_er = (
                        round(float(tot_row["expectancy_r"]) - float(ref30["expectancy_r"]), 4)
                        if ref30
                        else None
                    )
                    phase2_rows.append(
                        {
                            "window_id": win.window_id,
                            "symbols_count": len(assets_15m),
                            "timeframe": BATCH17_TIMEFRAME,
                            "strategy_id": sid,
                            "exit_mode": ex_id,
                            "filter_mode": fmode,
                            "exec_mode": em,
                            "profile_id": prof.id,
                            "is_c34_15m_ref": (sid, ex_id, fmode) == C34_BASELINE_KEY,
                            "trades_closed": tot_row["trades_closed"],
                            "insufficient_evidence": tot_row["insufficient_evidence"],
                            "win_rate_pct": tot_row["win_rate_pct"],
                            "net_return_usdt": tot_row["net_return_usdt"],
                            "net_return_pct": tot_row["net_return_pct"],
                            "delta_ret_pct_vs_c34_30m": d_ret,
                            "profit_factor": tot_row["profit_factor"],
                            "expectancy_r": tot_row["expectancy_r"],
                            "delta_er_vs_c34_30m": d_er,
                            "max_drawdown_pct": tot_row["max_drawdown_pct"],
                            "liquidations": tot_row["liquidations"],
                            "stress_001_net_usdt": tot_row["stress_001_net_usdt"],
                            "stress_001_net_pct": round(
                                100.0 * float(tot_row["stress_001_net_usdt"]) / cap, 2
                            ),
                            "stress_003_net_usdt": tot_row["stress_003_net_usdt"],
                            "stress_003_net_pct": round(
                                100.0 * float(tot_row["stress_003_net_usdt"]) / cap, 2
                            ),
                            "rej_maxP": tot_row["rej_maxP"],
                            "rej_minQ": tot_row["rej_minQ"],
                            "rej_minN": tot_row["rej_minN"],
                            "rej_liqS": tot_row["rej_liqS"],
                            "rej_noM": tot_row["rej_noM"],
                            "rej_maxRisk": tot_row["rej_maxRisk"],
                        }
                    )

    av_2024 = [r for r in all_av if r["window_id"] == "W2_2024_BULL_MIX"]
    write_csv(output_dir / "data_quality_report.csv", all_q)
    write_csv(output_dir / "availability_all_windows.csv", all_av)
    write_csv(output_dir / "availability_2024.csv", av_2024)
    write_csv(output_dir / "phase1_summary.csv", all_summary)
    write_csv(output_dir / "phase1_survivors.csv", survivors)
    write_csv(output_dir / "phase1_survivors_taker_taker.csv", tt_surv)
    write_csv(output_dir / "phase1_survivors_maker_taker.csv", mt_surv)
    write_csv(output_dir / "phase2_portfolio_results.csv", phase2_rows)
    (output_dir / "phase2_portfolio_results.json").write_text(
        json.dumps(phase2_rows, indent=2), encoding="utf-8"
    )

    manifest = {
        "batch": "lote_empirico_17_long_15m_multi_regime",
        "git_commit_sha": resolve_git_commit_sha(),
        "generated_at_utc": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "holdout_unlocked": False,
        "timeframe": BATCH17_TIMEFRAME,
        "side_mode": "LONG",
        "symbols_available_by_window": avail_counts,
        "symbols_excluded_2024": [
            r["symbol"] for r in av_2024 if str(r["available"]) != "True"
        ],
        "filters": list(BATCH16_FILTERS),
        "exit_modes": [e.mode_id for e in BATCH12_EXIT_MODES],
        "exec_modes": list(BATCH12_EXEC_MODES),
        "phase2_selected": [list(k) for k in selected_keys],
        "caveats": list(BATCH17_CAVEATS),
        "counts": {
            "data_quality_rows": len(all_q),
            "availability_rows": len(all_av),
            "phase1_templates": len(strategy_ids),
            "phase1_configs_evaluated": len(all_summary),
            "phase1_per_symbol_rows": len(p1_rows),
            "phase1_survivors_total": len(survivors),
            "phase1_survivors_taker_taker": len(tt_surv),
            "phase1_survivors_maker_taker": len(mt_surv),
            "phase2_candidates_count": len(selected_keys),
            "phase2_portfolio_simulations": len(phase2_rows),
            "phase2_liquidations": sum(int(r["liquidations"]) for r in phase2_rows),
        },
        "top_10_taker_taker": tt_surv[:10],
        "top_10_maker_taker": mt_surv[:10],
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    _write_readme(output_dir, manifest, tt_surv, mt_surv, phase2_rows, c34_30m_ref)
    return manifest
