"""Lote Empírico 16 — Varredura Sistemática EXCLUSIVA de LONG em LTF (`30m`).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; zero API keys; zero chamadas à API Bitget.
- Reaproveita 100% o cache local do Lote 13 (trava `_forbid_http`, nenhum holdout novo).
- Sem alterações nos 13 workflows de paper trading, painel unificado ou paper-state/*.
- Catálogo completo: todos os 122 templates, SOMENTE lado `LONG` (5m excluído).
- Nota factual de cobertura de cache: o cache local do Lote 13 (`batch13-shard-0..4`,
  Run 52400568469) contém `30m`, `1H` e `4H` para W1_2025_2026 (20 moedas) e W2_2024
  (17 moedas), e NÃO contém velas `15m`. Sem chamadas HTTP nem imputação de dados,
  o timeframe `15m` não foi simulado neste lote (documentado explicitamente).
- Fase 1 (triagem causal rápida): ranqueia configurações LONG com retorno líquido > 0,
  n >= 30 trades e >= 55% das moedas positivas em AMBAS as janelas (W1 e W2).
- Fase 2 (carteira multi-ativo): Top 12 da Fase 1 + baseline `C34 | fixed_3_5r |
  4H_EMA200_CAUSAL` em `reference_50_5x` e `reference_20_5x` (2 slots, 5x, `volume_24h`,
  `taker_taker` e `maker_taker` realista com saídas sempre taker).
"""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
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
from bitget_lab.research.batch11_exits import (
    _compute_atr_filled,
    write_csv,
)
from bitget_lab.research.batch12_ltf_scan import (
    BATCH12_EXEC_MODES,
    BATCH12_EXIT_MODES,
    BATCH12_SYMBOLS,
    load_all_batch12_arms,
    run_fast_causal_exit_sim,
)
from bitget_lab.research.batch13_bidirectional import (
    BATCH13_WINDOWS,
    FilterMode,
    apply_causal_filter,
    simulate_bidirectional_portfolio,
)
from bitget_lab.risk import ContractSpec, ExitManagementConfig, StopModelConfig
from bitget_lab.strategies import generate_strategy_signals

BATCH16_FILTERS: tuple[FilterMode, ...] = ("4H_EMA200_CAUSAL", "LOCAL_EMA100_CAUSAL")
BATCH16_TIMEFRAME = "30m"
C34_BASELINE_KEY = ("C34", "fixed_3_5r", "4H_EMA200_CAUSAL")

BATCH16_CAVEATS: tuple[str, ...] = (
    "offline_cache_only: zero chamadas à API pública da Bitget; dados carregados "
    "exclusivamente do cache local do Lote 13 (batch13-shard-0..4, Run 52400568469).",
    "no_new_holdout_unlocked: nenhum holdout novo foi desbloqueado; estudo sobre "
    "W1_2025_2026_BEAR_MIX (20 moedas) e W2_2024_BULL_MIX (17 moedas reais).",
    "15m_absent_from_lote13_cache: o cache local do Lote 13 contém apenas 30m, 1H e 4H "
    "(não contém 15m). Como a execução exige zero HTTP e zero imputação — e o cache do "
    "Lote 12 cobre apenas 2025-12-25..2026-12-25 (sem W2_2024 e com holdout selado) — "
    "a varredura cobriu integralmente 30m nas duas janelas opostas; 15m exigiria coleta "
    "sharded futura caso aprovado.",
    "maker_taker_ohlcv: simulação em barras OHLCV não simula fila do livro de ofertas, "
    "execução parcial nem não-preenchimento (non-fill) de ordens limite maker; "
    "stop-loss, trailing e breakeven são sempre executados como taker (0,06% / 3 bps).",
    "availability_2024: INITUSDT, HOMEUSDT e SKYAIUSDT inexistem em W2_2024 (zero imputação).",
)


@dataclass(frozen=True)
class LongConfigKey:
    strategy_id: str
    exit_mode: str
    filter_mode: FilterMode
    exec_mode: str


def _forbid_http(url: str, params: dict[str, Any]) -> dict[str, Any]:
    raise RuntimeError(f"OFFLINE_CACHE_ONLY: HTTP call forbidden ({url}, {params})")


def _load_long_strategy_ids() -> tuple[str, ...]:
    arms = [a for a in load_all_batch12_arms() if a.side == "LONG"]
    seen: list[str] = []
    for a in arms:
        if a.strategy_id not in seen:
            seen.append(a.strategy_id)
    if len(seen) != 122:
        raise RuntimeError(f"Expected 122 LONG templates, got {len(seen)}")
    return tuple(seen)


def _load_30m_and_4h_only(
    api: BitgetPublicClient, symbol: str, start_ms: int, end_ms: int, macro_warmup_days: int = 45
) -> tuple[tuple[OHLCVBar, ...], tuple[OHLCVBar, ...]]:
    """Carrega apenas 30m (market+mark) e 4H do cache local (zero HTTP, pula 1H)."""
    from bitget_lab.research.batch5_maker_taker import _merge_mark_bars

    mkt, _ = api.fetch_candles(
        symbol=symbol, timeframe="30m", start_ms=start_ms, end_ms=end_ms, is_mark_price=False
    )
    mark, _ = api.fetch_candles(
        symbol=symbol, timeframe="30m", start_ms=start_ms, end_ms=end_ms, is_mark_price=True
    )
    merged_30m = _merge_mark_bars(mkt, mark)
    start_4h = start_ms - macro_warmup_days * 24 * 3_600_000
    macro_4h, _ = api.fetch_candles(
        symbol=symbol, timeframe="4H", start_ms=start_4h, end_ms=end_ms, is_mark_price=False
    )
    return merged_30m, macro_4h


def _build_long_filter_masks(
    bars: Sequence[OHLCVBar], macro_4h: Sequence[OHLCVBar]
) -> dict[FilterMode, list[bool]]:
    """Pré-calcula máscaras booleanas 100% causais para filtros LONG (1x por ativo)."""
    import math

    from bitget_lab.data import align_htf_to_ltf
    from bitget_lab.indicators import ema

    n = len(bars)
    closes = [b.close for b in bars]
    ema100 = ema(closes, 100)
    local_mask = [math.isfinite(ema100[i]) and closes[i] > ema100[i] for i in range(n)]

    macro_mask = [False] * n
    if macro_4h and n > 0:
        htf_ema = ema([hb.close for hb in macro_4h], 200)
        ema_by_ts = {hb.timestamp_ms: ev for hb, ev in zip(macro_4h, htf_ema, strict=True)}
        aligned = align_htf_to_ltf(bars, macro_4h)
        for i, hb in enumerate(aligned):
            if hb is None:
                continue
            ev = ema_by_ts.get(hb.timestamp_ms, float("nan"))
            if math.isfinite(ev) and hb.close > ev:
                macro_mask[i] = True

    return {
        "4H_EMA200_CAUSAL": macro_mask,
        "LOCAL_EMA100_CAUSAL": local_mask,
    }


def _eval_symbol_window_worker(
    args: tuple[str, str, str, tuple[str, ...], str | None],
) -> tuple[str, str, list[dict[str, Any]]]:
    """Worker paralelo: avalia os 122 templates LONG em 1 (window, symbol) com checkpoint."""
    cache_dir_str, window_id, symbol, strategy_ids, ckpt_dir_str = args
    ckpt_path: Path | None = None
    if ckpt_dir_str:
        ckpt_path = Path(ckpt_dir_str) / f"{window_id}__{symbol}.json"
        if ckpt_path.exists():
            return window_id, symbol, json.loads(ckpt_path.read_text(encoding="utf-8"))

    win = next(w for w in BATCH13_WINDOWS if w.window_id == window_id)
    api = BitgetPublicClient(
        cache=MarketDataCache(Path(cache_dir_str)),
        http_get=_forbid_http,
        request_interval_seconds=0.0,
    )
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    if symbol not in contracts:
        return window_id, symbol, []
    bars, macro_4h = _load_30m_and_4h_only(api, symbol, win.start_ms, win.end_ms)
    if len(bars) < 100:
        return window_id, symbol, []
    ct = contracts[symbol]
    atr14 = _compute_atr_filled(bars, ct.tick_size, 14)
    masks = _build_long_filter_masks(bars, macro_4h)

    out_rows: list[dict[str, Any]] = []
    stop_cfg = StopModelConfig(mode="atr", atr_multiplier=2.0)
    exit_stub = ExitManagementConfig(target_r_multiple=2.0, allow_signal_exit=False)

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
                    timeframe=BATCH16_TIMEFRAME,
                )
                for em in BATCH12_EXEC_MODES:
                    p = sim[em]
                    if p["trades_closed"] == 0:
                        continue
                    out_rows.append(
                        {
                            "window_id": window_id,
                            "symbol": symbol,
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
    if ckpt_path is not None:
        ckpt_path.parent.mkdir(parents=True, exist_ok=True)
        ckpt_path.write_text(json.dumps(out_rows), encoding="utf-8")
    return window_id, symbol, out_rows


def aggregate_phase1_and_select_survivors(
    *,
    per_symbol_rows: Sequence[dict[str, Any]],
    strategy_ids: Sequence[str],
    symbols_available_by_window: dict[str, int],
    min_trades_per_window: int = 30,
    min_pct_positive_coins: float = 55.0,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Agrega Fase 1 nas duas janelas e filtra sobreviventes LONG consistentes."""
    # Agrupa por (window, strategy, exit, filter, exec)
    grouped: dict[tuple[str, str, str, str, str], list[dict[str, Any]]] = {}
    for r in per_symbol_rows:
        gk = (r["window_id"], r["strategy_id"], r["exit_mode"], r["filter_mode"], r["exec_mode"])
        grouped.setdefault(gk, []).append(r)

    win_stats: dict[tuple[str, str, str, str], dict[str, dict[str, Any]]] = {}
    for sid in strategy_ids:
        for ex in BATCH12_EXIT_MODES:
            for fmode in BATCH16_FILTERS:
                for em in BATCH12_EXEC_MODES:
                    ck = (sid, ex.mode_id, fmode, em)
                    win_stats[ck] = {}
                    for win in BATCH13_WINDOWS:
                        sub = grouped.get((win.window_id, sid, ex.mode_id, fmode, em), [])
                        n_univ = max(1, symbols_available_by_window.get(win.window_id, 1))
                        nt = sum(int(x["trades_closed"]) for x in sub)
                        nw = sum(int(x["wins_count"]) for x in sub)
                        net = sum(float(x["net_sum_usdt"]) for x in sub)
                        gw = sum(float(x["gross_wins_usdt"]) for x in sub)
                        gl = sum(float(x["gross_losses_usdt"]) for x in sub)
                        rs = sum(float(x["r_sum"]) for x in sub)
                        st01 = sum(float(x["st01_net_usdt"]) for x in sub)
                        st03 = sum(float(x["st03_net_usdt"]) for x in sub)
                        liqs = sum(int(x["liquidations"]) for x in sub)
                        pos_syms = sum(1 for x in sub if float(x["net_sum_usdt"]) > 0.0)
                        pct_pos = 100.0 * pos_syms / n_univ
                        win_stats[ck][win.window_id] = {
                            "trades": nt,
                            "win_rate_pct": round(100.0 * nw / nt, 2) if nt else 0.0,
                            "pos_coins": pos_syms,
                            "pct_coins_pos": round(pct_pos, 2),
                            "net_usdt": round(net, 2),
                            "pf": round(gw / gl, 4) if gl > 0.0 else (99.0 if gw > 0 else 0.0),
                            "er": round(rs / nt, 4) if nt else 0.0,
                            "st01_usdt": round(st01, 2),
                            "st03_usdt": round(st03, 2),
                            "liqs": liqs,
                        }

    w1_id = "W1_2025_2026_BEAR_MIX"
    w2_id = "W2_2024_BULL_MIX"
    all_summary: list[dict[str, Any]] = []
    for (sid, ex_id, fmode, em), wm in win_stats.items():
        w1 = wm[w1_id]
        w2 = wm[w2_id]
        passes = (
            w1["net_usdt"] > 0.0
            and w2["net_usdt"] > 0.0
            and w1["trades"] >= min_trades_per_window
            and w2["trades"] >= min_trades_per_window
            and w1["pct_coins_pos"] >= min_pct_positive_coins
            and w2["pct_coins_pos"] >= min_pct_positive_coins
        )
        both_st03_pos = w1["st03_usdt"] > 0.0 and w2["st03_usdt"] > 0.0
        min_er = min(float(w1["er"]), float(w2["er"]))
        min_pf = min(float(w1["pf"]), float(w2["pf"]))
        all_summary.append(
            {
                "strategy_id": sid,
                "exit_mode": ex_id,
                "filter_mode": fmode,
                "exec_mode": em,
                "passes_phase1_gate": passes,
                "both_st03_positive": both_st03_pos,
                "min_er": round(min_er, 4),
                "min_pf": round(min_pf, 4),
                "avg_er": round(0.5 * (float(w1["er"]) + float(w2["er"])), 4),
                "w1_trades": w1["trades"],
                "w1_pct_coins_pos": w1["pct_coins_pos"],
                "w1_win_rate_pct": w1["win_rate_pct"],
                "w1_net_usdt": w1["net_usdt"],
                "w1_pf": w1["pf"],
                "w1_er": w1["er"],
                "w1_st01_usdt": w1["st01_usdt"],
                "w1_st03_usdt": w1["st03_usdt"],
                "w1_liqs": w1["liqs"],
                "w2_trades": w2["trades"],
                "w2_pct_coins_pos": w2["pct_coins_pos"],
                "w2_win_rate_pct": w2["win_rate_pct"],
                "w2_net_usdt": w2["net_usdt"],
                "w2_pf": w2["pf"],
                "w2_er": w2["er"],
                "w2_st01_usdt": w2["st01_usdt"],
                "w2_st03_usdt": w2["st03_usdt"],
                "w2_liqs": w2["liqs"],
            }
        )

    all_summary.sort(
        key=lambda x: (
            not x["passes_phase1_gate"],
            not x["both_st03_positive"],
            -x["min_er"],
            -x["min_pf"],
        )
    )
    survivors = [x for x in all_summary if x["passes_phase1_gate"]]
    return all_summary, survivors


def _write_readme(
    output_dir: Path,
    manifest: dict[str, Any],
    survivors: list[dict[str, Any]],
    all_summary: list[dict[str, Any]],
    phase2_rows: list[dict[str, Any]],
) -> None:
    c = manifest["counts"]
    lines = [
        "# Lote Empírico 16 — Varredura Sistemática EXCLUSIVA de `LONG` em LTF (`30m`)",
        "",
        f"- **Fonte de dados:** `{manifest['cache_source']}` — **zero chamadas à API Bitget**.",
        "- **Travas:** `LIVE_TRADING_ENABLED = False`, zero API keys, nenhum holdout novo "
        "desbloqueado.",
        "- **Cobertura `15m`:** não simulado (ausente no cache local do Lote 13; ver ressalvas).",
        f"- **Fase 1:** `{c['phase1_templates']}` templates `LONG` × `3` saídas × `2` filtros × "
        f"`2` execuções = `{c['phase1_configs_evaluated']}` configs avaliadas em `W1` e `W2`.",
        f"- **Sobreviventes do gate Fase 1** (`net > 0`, `n >= 30`, `>= 55%` moedas positivas "
        f"nas DUAS janelas): **`{c['phase1_survivors_count']}`** configs.",
        f"- **Fase 2 (carteira):** `{c['phase2_candidates_count']}` candidatos únicos "
        f"(Top da Fase 1 + baseline `C34 | fixed_3_5r | 4H_EMA200_CAUSAL`), "
        f"`{c['phase2_portfolio_simulations']}` simulações, `{c['phase2_liquidations']}` "
        "liquidações.",
        "",
        "## 1. Top 15 Sobreviventes da Fase 1 (ou Top 15 gerais se < 15)",
        "",
        "| Estrat. | Saída | Filtro | Exec | W1 tr | W1 %pos | W1 PF | W1 E[R] | W1 St03 "
        "| W2 tr | W2 %pos | W2 PF | W2 E[R] | W2 St03 | Gate? |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    show_f1 = survivors[:15] if survivors else all_summary[:15]
    for r in show_f1:
        lines.append(
            f"| `{r['strategy_id']}` | `{r['exit_mode']}` | `{r['filter_mode']}` "
            f"| `{r['exec_mode']}` | {r['w1_trades']} | {r['w1_pct_coins_pos']}% | {r['w1_pf']} "
            f"| {r['w1_er']:+.4f} | {r['w1_st03_usdt']:+.1f} | {r['w2_trades']} "
            f"| {r['w2_pct_coins_pos']}% | {r['w2_pf']} | {r['w2_er']:+.4f} "
            f"| {r['w2_st03_usdt']:+.1f} | {'SIM' if r['passes_phase1_gate'] else 'NÃO'} |"
        )

    lines += [
        "",
        "## 2. Fase 2 — Carteira Multi-Ativo (`reference_50_5x`, 2 slots, 5x, `volume_24h`)",
        "",
        "| Estrat. | Saída | Filtro | Exec | W1 tr | W1 Ret% | W1 PF | W1 DD% | W1 St03% "
        "| W2 tr | W2 Ret% | W2 PF | W2 DD% | W2 St03% | Δ vs C34 (W1 / W2) |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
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
            f"| {w2.get('stress_003_net_pct', 0)}% "
            f"| {float(w1.get('delta_ret_pct_vs_c34', 0)):+.2f}pp / "
            f"{float(w2.get('delta_ret_pct_vs_c34', 0)):+.2f}pp |"
        )

    lines += ["", "## 3. Ressalvas", ""]
    for c_txt in BATCH16_CAVEATS:
        lines.append(f"- {c_txt}")
    (output_dir / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_batch16_long_ltf_study(
    *,
    cache_dir: Path,
    output_dir: Path,
    max_workers: int | None = None,
    top_k_phase2: int = 12,
    checkpoint_dir: Path | None = None,
    cache_source_label: str = "batch13-shard-0..4 (Run 52400568469)",
) -> dict[str, Any]:
    """Executa Fase 1 (122 templates LONG em paralelo offline) e Fase 2 (carteira 2 slots)."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    if not cache_dir.exists():
        raise FileNotFoundError(f"Cache directory not found: {cache_dir}")

    output_dir.mkdir(parents=True, exist_ok=True)
    strategy_ids = _load_long_strategy_ids()

    api = BitgetPublicClient(
        cache=MarketDataCache(cache_dir),
        http_get=_forbid_http,
        request_interval_seconds=0.0,
    )
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    cfg = load_lab_config()
    p20, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))

    # Fase 1: envia todos os pares (window, symbol) direto aos workers (zero pré-leitura 1H)
    ckpt_str = str(checkpoint_dir) if checkpoint_dir else None
    tasks: list[tuple[str, str, str, tuple[str, ...], str | None]] = [
        (str(cache_dir), win.window_id, sym, strategy_ids, ckpt_str)
        for win in BATCH13_WINDOWS
        for sym in BATCH12_SYMBOLS
        if sym in contracts
    ]

    workers = max_workers or min(4, os.cpu_count() or 1)
    print(
        f"[Lote 16 Fase 1] tasks={len(tasks)} workers={workers} "
        f"templates={len(strategy_ids)} tf={BATCH16_TIMEFRAME} (LONG only)",
        flush=True,
    )
    per_symbol_rows: list[dict[str, Any]] = []
    avail_syms: dict[str, set[str]] = {w.window_id: set() for w in BATCH13_WINDOWS}
    done = 0
    if workers <= 1:
        for t in tasks:
            wid, sym, chunk = _eval_symbol_window_worker(t)
            done += 1
            if chunk:
                avail_syms[wid].add(sym)
            per_symbol_rows.extend(chunk)
            print(f"[Fase 1 {done}/{len(tasks)}] {wid} {sym}: rows={len(chunk)}", flush=True)
    else:
        from concurrent.futures import as_completed

        with ProcessPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(_eval_symbol_window_worker, t) for t in tasks]
            for fut in as_completed(futs):
                wid, sym, chunk = fut.result()
                done += 1
                if chunk:
                    avail_syms[wid].add(sym)
                per_symbol_rows.extend(chunk)
                print(f"[Fase 1 {done}/{len(tasks)}] {wid} {sym}: rows={len(chunk)}", flush=True)

    # Ordena deterministicamente após coleta concorrente
    per_symbol_rows.sort(
        key=lambda r: (
            r["window_id"],
            r["symbol"],
            r["strategy_id"],
            r["filter_mode"],
            r["exit_mode"],
            r["exec_mode"],
        )
    )
    avail_counts: dict[str, int] = {
        w.window_id: len(avail_syms[w.window_id]) for w in BATCH13_WINDOWS
    }

    all_summary, survivors = aggregate_phase1_and_select_survivors(
        per_symbol_rows=per_symbol_rows,
        strategy_ids=strategy_ids,
        symbols_available_by_window=avail_counts,
    )

    # Seleciona Top K únicos (strategy, exit, filter) da Fase 1 + baseline C34_LONG_3_5R
    pool_source = survivors if survivors else all_summary
    selected_keys: list[tuple[str, str, FilterMode]] = []
    for r in pool_source:
        ck = (str(r["strategy_id"]), str(r["exit_mode"]), r["filter_mode"])
        if ck not in selected_keys:
            selected_keys.append(ck)
        if len(selected_keys) >= top_k_phase2:
            break
    if C34_BASELINE_KEY not in selected_keys:
        selected_keys.append(C34_BASELINE_KEY)

    exit_map = {e.mode_id: e for e in BATCH12_EXIT_MODES}
    print(
        f"[Lote 16 Fase 2] avail={avail_counts} survivors={len(survivors)} "
        f"selected_unique={len(selected_keys)} (incl. C34 baseline)",
        flush=True,
    )

    # Fase 2: simulação de carteira multi-ativo (2 slots, 5x, volume_24h, TT e MT realista)
    phase2_rows: list[dict[str, Any]] = []
    for win in BATCH13_WINDOWS:
        assets_30m: dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]] = {}
        macro_map: dict[str, tuple[OHLCVBar, ...]] = {}
        atr_map: dict[str, list[float]] = {}
        qvol_map: dict[str, list[float]] = {}

        for sym in BATCH12_SYMBOLS:
            if sym not in contracts:
                continue
            bars, macro_4h = _load_30m_and_4h_only(api, sym, win.start_ms, win.end_ms)
            if len(bars) < 100:
                continue
            ct = contracts[sym]
            assets_30m[sym] = (ct, bars)
            macro_map[sym] = macro_4h
            atr_map[sym] = _compute_atr_filled(bars, ct.tick_size, 14)
            pq = [0.0] * (len(bars) + 1)
            for bi, b in enumerate(bars):
                pq[bi + 1] = pq[bi] + max(0.0, b.volume * b.close)
            qvol_map[sym] = pq

        raw_cache: dict[str, dict[str, list[EntrySignal]]] = {}
        for sid, ex_id, fmode in selected_keys:
            if sid not in raw_cache:
                d: dict[str, list[EntrySignal]] = {}
                for sym, (_, bars) in assets_30m.items():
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
                    raw_cache[sid][sym], assets_30m[sym][1], macro_map[sym], fmode
                )
                for sym in raw_cache[sid]
            }
            ex_spec = exit_map[ex_id]
            for prof in (p50, p20):
                for em in BATCH12_EXEC_MODES:
                    sim = simulate_bidirectional_portfolio(
                        assets_data=assets_30m,
                        signals_by_sym=filt_by_sym,
                        atr_by_sym=atr_map,
                        qvol_by_sym=qvol_map,
                        exit_mode=ex_spec,
                        timeframe=BATCH16_TIMEFRAME,
                        profile=prof,
                        exec_mode=em,
                        tie_breaker="volume_24h",
                    )
                    tot_row = next(x for x in sim["rows"] if x["side_slice"] == "TOTAL")
                    cap = prof.capital_usdt
                    phase2_rows.append(
                        {
                            "window_id": win.window_id,
                            "symbols_count": len(assets_30m),
                            "timeframe": BATCH16_TIMEFRAME,
                            "strategy_id": sid,
                            "exit_mode": ex_id,
                            "filter_mode": fmode,
                            "exec_mode": em,
                            "profile_id": prof.id,
                            "is_c34_baseline": (sid, ex_id, fmode) == C34_BASELINE_KEY,
                            "trades_closed": tot_row["trades_closed"],
                            "insufficient_evidence": tot_row["insufficient_evidence"],
                            "win_rate_pct": tot_row["win_rate_pct"],
                            "net_return_usdt": tot_row["net_return_usdt"],
                            "net_return_pct": tot_row["net_return_pct"],
                            "profit_factor": tot_row["profit_factor"],
                            "expectancy_r": tot_row["expectancy_r"],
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

    # Calcula deltas diretos contra C34_LONG_3_5R | 4H_EMA200_CAUSAL por (window, profile, exec)
    base_map = {
        (r["window_id"], r["profile_id"], r["exec_mode"]): r
        for r in phase2_rows
        if r["is_c34_baseline"]
    }
    for r in phase2_rows:
        b = base_map[(r["window_id"], r["profile_id"], r["exec_mode"])]
        r["delta_ret_pct_vs_c34"] = round(
            float(r["net_return_pct"]) - float(b["net_return_pct"]), 2
        )
        r["delta_er_vs_c34"] = round(float(r["expectancy_r"]) - float(b["expectancy_r"]), 4)
        r["delta_dd_vs_c34"] = round(
            float(r["max_drawdown_pct"]) - float(b["max_drawdown_pct"]), 2
        )

    write_csv(output_dir / "phase1_per_symbol.csv", per_symbol_rows)
    write_csv(output_dir / "phase1_summary.csv", all_summary)
    write_csv(output_dir / "phase1_survivors.csv", survivors)
    write_csv(output_dir / "phase2_portfolio_results.csv", phase2_rows)
    (output_dir / "phase2_portfolio_results.json").write_text(
        json.dumps(phase2_rows, indent=2), encoding="utf-8"
    )

    manifest = {
        "batch": "lote_empirico_16_long_ltf",
        "git_commit_sha": resolve_git_commit_sha(),
        "generated_at_utc": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "bitget_api_calls": 0,
        "cache_source": cache_source_label,
        "holdout_unlocked": False,
        "timeframe_executed": BATCH16_TIMEFRAME,
        "timeframes_skipped": ["15m"],
        "symbols_available_by_window": avail_counts,
        "filters": list(BATCH16_FILTERS),
        "exit_modes": [e.mode_id for e in BATCH12_EXIT_MODES],
        "exec_modes": list(BATCH12_EXEC_MODES),
        "phase2_selected": [list(k) for k in selected_keys],
        "caveats": list(BATCH16_CAVEATS),
        "counts": {
            "phase1_templates": len(strategy_ids),
            "phase1_configs_evaluated": len(all_summary),
            "phase1_per_symbol_rows": len(per_symbol_rows),
            "phase1_survivors_count": len(survivors),
            "phase2_candidates_count": len(selected_keys),
            "phase2_portfolio_simulations": len(phase2_rows),
            "phase2_liquidations": sum(int(r["liquidations"]) for r in phase2_rows),
        },
        "top_10_survivors": survivors[:10],
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    _write_readme(output_dir, manifest, survivors, all_summary, phase2_rows)
    return manifest
