"""Lote Empírico 18 — Varredura Sistemática EXCLUSIVA de LONG em `1H` e `4H` (Offline).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; zero API keys; zero chamadas à API Bitget.
- Reaproveita 100% o cache local do Lote 13 (trava `_forbid_http`, nenhum holdout novo).
- Sem alterações nos 13 workflows de paper trading, painel unificado ou paper-state/*.
- Duas janelas opostas:
  * W1_2025_2026_BEAR_MIX: 2025-07-01..2026-12-25 UTC (20 moedas)
  * W2_2024_BULL_MIX: 2024-01-01..2025-01-01 UTC (17 moedas reais; zero imputação para
    INITUSDT, HOMEUSDT e SKYAIUSDT)
- Catálogo completo:
  * `1H`: todos os 122 templates LONG (estratégias MTF S67..S71 recebem `htf_bars=macro_4h`).
  * `4H`: 117 templates LONG não-MTF (S67..S71 explicitamente puladas e documentadas por
    incompatibilidade MTF sem série HTF superior no cache). Barras `4H` são agregadas
    causalmente de `1H` (market + mark), preservando mark price real para liquidação.
- Filtro `4H_EMA200_CAUSAL` utiliza a série `4H` em cache com warmup pré-janela de 45 dias.
- Saídas: fixed_2_0r, fixed_3_5r, hybrid_p50_2_0r_be_trail (stop inicial ATR 2.0x).
- Execução: taker_taker e maker_taker realista (todas as saídas sempre taker).
- Fase 2 prioriza sobreviventes `taker_taker` (sem muleta maker) + comparação direta com
  `C34_LONG_3_5R | 30m` (Lote 16).
"""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import load_lab_config
from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.metrics import resolve_git_commit_sha
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch4_market_wide import _MTF_STRATEGY_IDS
from bitget_lab.research.batch5_maker_taker import _merge_mark_bars
from bitget_lab.research.batch11_exits import _compute_atr_filled, write_csv
from bitget_lab.research.batch12_ltf_scan import (
    BATCH12_EXEC_MODES,
    BATCH12_EXIT_MODES,
    BATCH12_SYMBOLS,
    run_fast_causal_exit_sim,
)
from bitget_lab.research.batch13_bidirectional import (
    BATCH13_WINDOWS,
    FilterMode,
    apply_causal_filter,
    simulate_bidirectional_portfolio,
)
from bitget_lab.research.batch15_htf import aggregate_1h_to_htf
from bitget_lab.research.batch16_long_ltf import (
    BATCH16_FILTERS,
    _build_long_filter_masks,
    _load_long_strategy_ids,
    aggregate_phase1_and_select_survivors,
)
from bitget_lab.research.batch17_long_15m import C34_30M_BASELINE_CSV, _load_c34_30m_reference
from bitget_lab.risk import ContractSpec, ExitManagementConfig, StopModelConfig
from bitget_lab.strategies import generate_strategy_signals

Batch18Tf = Literal["1H", "4H"]
BATCH18_TIMEFRAMES: tuple[Batch18Tf, ...] = ("1H", "4H")

BATCH18_CAVEATS: tuple[str, ...] = (
    "offline_cache_only: zero chamadas à API pública da Bitget; dados carregados "
    "exclusivamente do cache local do Lote 13 (batch13-shard-0..4, Run 52400568469).",
    "no_new_holdout_unlocked: estudo multi-regime sobre W1_2025_2026_BEAR_MIX (20 moedas) "
    "e W2_2024_BULL_MIX (17 moedas reais) sem desbloquear nenhum holdout novo.",
    "mtf_4h_skipped: as 5 estratégias MTF (S67, S68, S69, S70, S71) foram executadas "
    "normalmente em 1H com `htf_bars=macro_4h` fechado e explicitamente puladas em 4H "
    "por ausência de série HTF superior no cache (evitando look-ahead/auto-referência).",
    "maker_taker_ohlcv: simulação em barras OHLCV não modela fila do livro de ofertas, "
    "execução parcial nem não-preenchimento (non-fill) de ordens limite maker; "
    "stop-loss, trailing e breakeven são sempre executados como taker (0,06% / 3 bps).",
    "4h_mark_aggregation: barras 4H simuladas são agregadas causalmente de 1H (market+mark) "
    "para preservar preço de marca real na checagem de liquidação; o filtro 4H_EMA200_CAUSAL "
    "usa a série 4H do cache com warmup pré-janela de 45 dias.",
    "availability_2024: INITUSDT, HOMEUSDT e SKYAIUSDT inexistem em W2_2024 (zero imputação).",
)


def _forbid_http(url: str, params: dict[str, Any]) -> dict[str, Any]:
    raise RuntimeError(f"OFFLINE_CACHE_ONLY: HTTP call forbidden ({url}, {params})")


def get_strategies_for_tf(timeframe: Batch18Tf) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Retorna `(avaliáveis, puladas_mtf)` para o timeframe."""
    all_ids = _load_long_strategy_ids()
    if timeframe == "1H":
        return all_ids, ()
    kept = tuple(s for s in all_ids if s not in _MTF_STRATEGY_IDS)
    skipped = tuple(s for s in all_ids if s in _MTF_STRATEGY_IDS)
    return kept, skipped


def _load_1h_4h_series(
    api: BitgetPublicClient, symbol: str, start_ms: int, end_ms: int, macro_warmup_days: int = 45
) -> tuple[tuple[OHLCVBar, ...], tuple[OHLCVBar, ...], tuple[OHLCVBar, ...], int, int]:
    """Retorna `(bars_1h_with_mark, bars_4h_agg_with_mark, macro_4h_warmup, inc_4h, mis_1h)`."""
    mkt_1h, _ = api.fetch_candles(
        symbol=symbol, timeframe="1H", start_ms=start_ms, end_ms=end_ms, is_mark_price=False
    )
    mark_1h, _ = api.fetch_candles(
        symbol=symbol, timeframe="1H", start_ms=start_ms, end_ms=end_ms, is_mark_price=True
    )
    merged_1h = _merge_mark_bars(mkt_1h, mark_1h)
    agg_4h, rep_4h = aggregate_1h_to_htf(merged_1h, hours=4)

    start_4h = start_ms - macro_warmup_days * 24 * 3_600_000
    macro_4h, _ = api.fetch_candles(
        symbol=symbol, timeframe="4H", start_ms=start_4h, end_ms=end_ms, is_mark_price=False
    )
    return (
        merged_1h,
        agg_4h,
        macro_4h,
        rep_4h.discarded_incomplete_windows,
        rep_4h.discarded_misaligned_bars,
    )


def _eval_worker(
    args: tuple[str, str, str, Batch18Tf, tuple[str, ...], str | None],
) -> tuple[str, str, Batch18Tf, list[dict[str, Any]], int, int]:
    """Worker paralelo: avalia um (window, symbol, timeframe) com checkpoint em disco."""
    cache_dir_str, window_id, symbol, tf, strategy_ids, ckpt_dir_str = args
    ckpt_path: Path | None = None
    if ckpt_dir_str:
        ckpt_path = Path(ckpt_dir_str) / f"{window_id}__{tf}__{symbol}.json"
        if ckpt_path.exists():
            saved = json.loads(ckpt_path.read_text(encoding="utf-8"))
            return (
                window_id,
                symbol,
                tf,
                saved["rows"],
                int(saved.get("inc_4h", 0)),
                int(saved.get("mis_1h", 0)),
            )

    win = next(w for w in BATCH13_WINDOWS if w.window_id == window_id)
    api = BitgetPublicClient(
        cache=MarketDataCache(Path(cache_dir_str)),
        http_get=_forbid_http,
        request_interval_seconds=0.0,
    )
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    if symbol not in contracts:
        return window_id, symbol, tf, [], 0, 0

    bars_1h, bars_4h_agg, macro_4h, inc_4h, mis_1h = _load_1h_4h_series(
        api, symbol, win.start_ms, win.end_ms
    )
    bars = bars_1h if tf == "1H" else bars_4h_agg
    if len(bars) < 50:
        return window_id, symbol, tf, [], inc_4h, mis_1h

    ct = contracts[symbol]
    atr14 = _compute_atr_filled(bars, ct.tick_size, 14)
    masks = _build_long_filter_masks(bars, macro_4h)

    stop_cfg = StopModelConfig(mode="atr", atr_multiplier=2.0)
    exit_stub = ExitManagementConfig(target_r_multiple=2.0, allow_signal_exit=False)
    out_rows: list[dict[str, Any]] = []

    for sid in strategy_ids:
        raw_e, _ = generate_strategy_signals(
            strategy_id=sid,
            bars=bars,
            side_mode="LONG",
            stop_config=stop_cfg,
            exit_config=exit_stub,
            htf_bars=macro_4h if (tf == "1H" and sid in _MTF_STRATEGY_IDS) else None,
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
                    timeframe=tf,
                )
                for em in BATCH12_EXEC_MODES:
                    p = sim[em]
                    if p["trades_closed"] == 0:
                        continue
                    out_rows.append(
                        {
                            "window_id": window_id,
                            "timeframe": tf,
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
        ckpt_path.write_text(
            json.dumps({"rows": out_rows, "inc_4h": inc_4h, "mis_1h": mis_1h}), encoding="utf-8"
        )
    return window_id, symbol, tf, out_rows, inc_4h, mis_1h


def select_phase2_tt_first(
    *,
    all_summary: Sequence[dict[str, Any]],
    survivors_tt: Sequence[dict[str, Any]],
    survivors_mt: Sequence[dict[str, Any]],
    top_k: int = 12,
) -> list[tuple[Batch18Tf, str, str, FilterMode, str]]:
    """Prioriza sobreviventes `taker_taker` (sem muleta maker); completa com MT se < top_k."""
    selected: list[tuple[Batch18Tf, str, str, FilterMode, str]] = []
    seen: set[tuple[str, str, str, str]] = set()

    def _add(rows: Sequence[dict[str, Any]], origin: str) -> None:
        for r in rows:
            if len(selected) >= top_k:
                return
            ck = (str(r["timeframe"]), str(r["strategy_id"]), str(r["exit_mode"]), r["filter_mode"])
            if ck not in seen:
                seen.add(ck)
                selected.append(
                    (
                        r["timeframe"],
                        str(r["strategy_id"]),
                        str(r["exit_mode"]),
                        r["filter_mode"],
                        origin,
                    )
                )

    _add(survivors_tt, "taker_taker_survivor")
    if len(selected) < top_k:
        _add(survivors_mt, "maker_taker_survivor_fill")
    if not selected:
        _add([r for r in all_summary if r["exec_mode"] == "taker_taker"], "top_taker_taker_overall")
    return selected


def _write_readme(
    output_dir: Path,
    manifest: dict[str, Any],
    tt_surv: list[dict[str, Any]],
    mt_surv: list[dict[str, Any]],
    phase2_rows: list[dict[str, Any]],
    c34_30m_ref: dict[tuple[str, str, str], dict[str, Any]],
) -> None:
    c = manifest["counts"]
    av = manifest["symbols_available_by_tf_window"]
    lines = [
        "# Lote Empírico 18 — Varredura Sistemática EXCLUSIVA de `LONG` em `1H` e `4H`",
        "",
        f"- **Fonte de dados:** `{manifest['cache_source']}` — **zero chamadas à API Bitget**.",
        "- **Travas:** `LIVE_TRADING_ENABLED = False`, zero API keys, nenhum holdout novo.",
        f"- **Cobertura:** `1H` ({av['1H']['W1_2025_2026_BEAR_MIX']}/"
        f"{av['1H']['W2_2024_BULL_MIX']} moedas, `122` templates) · "
        f"`4H` ({av['4H']['W1_2025_2026_BEAR_MIX']}/"
        f"{av['4H']['W2_2024_BULL_MIX']} moedas, `117` não-MTF; puladas: "
        + ", ".join(f"`{s}`" for s in manifest["skipped_mtf_4h"])
        + ").",
        f"- **Fase 1:** `{c['phase1_configs_evaluated']}` configs "
        f"(`{c['phase1_per_symbol_rows']}` linhas por moeda/TF).",
        "- **Sobreviventes do gate (`net > 0`, `n >= 30`, `>= 55%` moedas pos. em W1 e W2):** "
        f"**`{c['phase1_survivors_taker_taker']}` em `taker_taker`** · "
        f"`{c['phase1_survivors_maker_taker']}` em `maker_taker`.",
        f"- **Fase 2 (carteira 2 slots, 5x, `volume_24h`, prioridade TT):** "
        f"`{c['phase2_candidates_count']}` candidatos únicos, "
        f"`{c['phase2_portfolio_simulations']}` sims, "
        f"`{c['phase2_liquidations']}` liquidações.",
        "",
        "## 1. Sobreviventes Fase 1 — `taker_taker` (Top 15)",
        "",
        "| TF | Estrat. | Saída | Filtro | W1 tr | W1 %pos | W1 PF | W1 E[R] | W1 St03 "
        "| W2 tr | W2 %pos | W2 PF | W2 E[R] | W2 St03 |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    if tt_surv:
        for r in tt_surv[:15]:
            lines.append(
                f"| `{r['timeframe']}` | `{r['strategy_id']}` | `{r['exit_mode']}` "
                f"| `{r['filter_mode']}` | {r['w1_trades']} | {r['w1_pct_coins_pos']}% "
                f"| {r['w1_pf']} | {r['w1_er']:+.4f} | {r['w1_st03_usdt']:+.1f} "
                f"| {r['w2_trades']} | {r['w2_pct_coins_pos']}% | {r['w2_pf']} "
                f"| {r['w2_er']:+.4f} | {r['w2_st03_usdt']:+.1f} |"
            )
    else:
        lines.append(
            "| _Nenhum sobrevivente em `taker_taker`._ | — | — | — | — | — | — | — | — | — "
            "| — | — | — | — |"
        )

    lines += [
        "",
        "## 2. Sobreviventes Fase 1 — `maker_taker` realista (Top 15)",
        "",
        "| TF | Estrat. | Saída | Filtro | W1 tr | W1 %pos | W1 PF | W1 E[R] | W1 St03 "
        "| W2 tr | W2 %pos | W2 PF | W2 E[R] | W2 St03 |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    if mt_surv:
        for r in mt_surv[:15]:
            lines.append(
                f"| `{r['timeframe']}` | `{r['strategy_id']}` | `{r['exit_mode']}` "
                f"| `{r['filter_mode']}` | {r['w1_trades']} | {r['w1_pct_coins_pos']}% "
                f"| {r['w1_pf']} | {r['w1_er']:+.4f} | {r['w1_st03_usdt']:+.1f} "
                f"| {r['w2_trades']} | {r['w2_pct_coins_pos']}% | {r['w2_pf']} "
                f"| {r['w2_er']:+.4f} | {r['w2_st03_usdt']:+.1f} |"
            )
    else:
        lines.append(
            "| _Nenhum sobrevivente em `maker_taker`._ | — | — | — | — | — | — | — | — | — "
            "| — | — | — | — |"
        )

    lines += [
        "",
        "## 3. Fase 2 — Carteira Multi-Ativo (`reference_50_5x`, `taker_taker` prioritário)",
        "",
        "| TF | Estrat. | Saída | Filtro | Exec | Origem | W1 tr | W1 Ret% | W1 PF | W1 DD% "
        "| W1 St03% | W2 tr | W2 Ret% | W2 PF | W2 DD% | W2 St03% |",
        "|---|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    by_cfg: dict[tuple[str, str, str, str, str], dict[str, dict[str, Any]]] = {}
    for r in phase2_rows:
        if r["profile_id"] != "reference_50_5x":
            continue
        k = (r["timeframe"], r["strategy_id"], r["exit_mode"], r["filter_mode"], r["exec_mode"])
        by_cfg.setdefault(k, {})[r["window_id"]] = r

    for (tf, sid, ex_id, fm, em), wm in sorted(
        by_cfg.items(),
        key=lambda kv: (
            kv[0][4] != "taker_taker",
            -min(
                float(kv[1].get("W1_2025_2026_BEAR_MIX", {}).get("net_return_pct", -999)),
                float(kv[1].get("W2_2024_BULL_MIX", {}).get("net_return_pct", -999)),
            ),
        ),
    ):
        w1 = wm.get("W1_2025_2026_BEAR_MIX", {})
        w2 = wm.get("W2_2024_BULL_MIX", {})
        orig = "TT" if "taker" in str(w1.get("selected_from", "")) else "MT"
        lines.append(
            f"| `{tf}` | `{sid}` | `{ex_id}` | `{fm}` | `{em}` | `{orig}` "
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
    for c_txt in BATCH18_CAVEATS:
        lines.append(f"- {c_txt}")
    (output_dir / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_batch18_long_1h_4h_study(
    *,
    cache_dir: Path,
    output_dir: Path,
    max_workers: int | None = None,
    top_k_phase2: int = 12,
    checkpoint_dir: Path | None = None,
    cache_source_label: str = "batch13-shard-0..4 (Run 52400568469)",
) -> dict[str, Any]:
    """Executa Lote 18 offline em `1H` e `4H` (Fase 1 com checkpoint + Fase 2 TT-first)."""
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
    c34_30m_ref = _load_c34_30m_reference(C34_30M_BASELINE_CSV)

    ids_by_tf: dict[Batch18Tf, tuple[str, ...]] = {}
    skipped_mtf_4h: tuple[str, ...] = ()
    for tf in BATCH18_TIMEFRAMES:
        kept, skipped = get_strategies_for_tf(tf)
        ids_by_tf[tf] = kept
        if tf == "4H":
            skipped_mtf_4h = skipped

    ckpt_str = str(checkpoint_dir) if checkpoint_dir else None
    tasks: list[tuple[str, str, str, Batch18Tf, tuple[str, ...], str | None]] = [
        (str(cache_dir), win.window_id, sym, tf, ids_by_tf[tf], ckpt_str)
        for tf in BATCH18_TIMEFRAMES
        for win in BATCH13_WINDOWS
        for sym in BATCH12_SYMBOLS
        if sym in contracts
    ]

    workers = max_workers or min(4, os.cpu_count() or 1)
    print(
        f"[Lote 18 Fase 1] tasks={len(tasks)} workers={workers} "
        f"1H={len(ids_by_tf['1H'])} 4H={len(ids_by_tf['4H'])} (skip={list(skipped_mtf_4h)})",
        flush=True,
    )
    per_symbol_rows: list[dict[str, Any]] = []
    avail_syms: dict[str, dict[str, set[str]]] = {
        tf: {w.window_id: set() for w in BATCH13_WINDOWS} for tf in BATCH18_TIMEFRAMES
    }
    agg_4h_inc = 0
    agg_1h_mis = 0
    done = 0

    def _consume(
        wid: str, sym: str, tf: Batch18Tf, chunk: list[dict[str, Any]], inc: int, mis: int
    ) -> None:
        nonlocal done, agg_4h_inc, agg_1h_mis
        done += 1
        if chunk:
            avail_syms[tf][wid].add(sym)
        if tf == "4H":
            agg_4h_inc += inc
            agg_1h_mis += mis
        per_symbol_rows.extend(chunk)
        if done % 10 == 0 or done == len(tasks):
            print(
                f"[Fase 1 {done}/{len(tasks)}] last={wid} {tf} {sym}: rows={len(chunk)}",
                flush=True,
            )

    if workers <= 1:
        for t in tasks:
            _consume(*_eval_worker(t))
    else:
        with ProcessPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(_eval_worker, t) for t in tasks]
            for fut in as_completed(futs):
                _consume(*fut.result())

    avail_counts_tf: dict[str, dict[str, int]] = {
        tf: {w.window_id: len(avail_syms[tf][w.window_id]) for w in BATCH13_WINDOWS}
        for tf in BATCH18_TIMEFRAMES
    }

    all_summary: list[dict[str, Any]] = []
    all_survivors: list[dict[str, Any]] = []
    for tf in BATCH18_TIMEFRAMES:
        tf_rows = [r for r in per_symbol_rows if r["timeframe"] == tf]
        tf_sum, tf_surv = aggregate_phase1_and_select_survivors(
            per_symbol_rows=tf_rows,
            strategy_ids=ids_by_tf[tf],
            symbols_available_by_window=avail_counts_tf[tf],
        )
        for r in tf_sum:
            all_summary.append({"timeframe": tf, **r})
        for r in tf_surv:
            all_survivors.append({"timeframe": tf, **r})

    all_summary.sort(
        key=lambda x: (
            not x["passes_phase1_gate"],
            not x["both_st03_positive"],
            -x["min_er"],
            -x["min_pf"],
        )
    )
    all_survivors.sort(key=lambda x: (not x["both_st03_positive"], -x["min_er"], -x["min_pf"]))
    tt_surv = [r for r in all_survivors if r["exec_mode"] == "taker_taker"]
    mt_surv = [r for r in all_survivors if r["exec_mode"] == "maker_taker"]

    selected = select_phase2_tt_first(
        all_summary=all_summary,
        survivors_tt=tt_surv,
        survivors_mt=mt_surv,
        top_k=top_k_phase2,
    )
    exit_map = {e.mode_id: e for e in BATCH12_EXIT_MODES}
    print(
        f"[Lote 18 Fase 2] avail={avail_counts_tf} tt_surv={len(tt_surv)} "
        f"mt_surv={len(mt_surv)} selected={len(selected)}",
        flush=True,
    )

    phase2_rows: list[dict[str, Any]] = []
    for win in BATCH13_WINDOWS:
        assets_tf: dict[Batch18Tf, dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]]] = {
            "1H": {},
            "4H": {},
        }
        macro_map: dict[str, tuple[OHLCVBar, ...]] = {}
        atr_tf: dict[Batch18Tf, dict[str, list[float]]] = {"1H": {}, "4H": {}}
        qvol_tf: dict[Batch18Tf, dict[str, list[float]]] = {"1H": {}, "4H": {}}

        for sym in BATCH12_SYMBOLS:
            if sym not in contracts:
                continue
            b1h, b4h, m4h, _, _ = _load_1h_4h_series(api, sym, win.start_ms, win.end_ms)
            if len(b1h) < 50:
                continue
            ct = contracts[sym]
            macro_map[sym] = m4h
            for tf, bars in (("1H", b1h), ("4H", b4h)):
                if len(bars) < 50:
                    continue
                assets_tf[tf][sym] = (ct, bars)
                atr_tf[tf][sym] = _compute_atr_filled(bars, ct.tick_size, 14)
                pq = [0.0] * (len(bars) + 1)
                for bi, b in enumerate(bars):
                    pq[bi + 1] = pq[bi] + max(0.0, b.volume * b.close)
                qvol_tf[tf][sym] = pq

        raw_cache: dict[tuple[Batch18Tf, str], dict[str, list[EntrySignal]]] = {}
        for tf, sid, ex_id, fmode, origin in selected:
            ck = (tf, sid)
            if ck not in raw_cache:
                d: dict[str, list[EntrySignal]] = {}
                for sym, (_, bars) in assets_tf[tf].items():
                    re_e, _ = generate_strategy_signals(
                        strategy_id=sid,
                        bars=bars,
                        side_mode="LONG",
                        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                        exit_config=ExitManagementConfig(
                            target_r_multiple=2.0, allow_signal_exit=False
                        ),
                        htf_bars=(
                            macro_map[sym] if (tf == "1H" and sid in _MTF_STRATEGY_IDS) else None
                        ),
                    )
                    d[sym] = re_e
                raw_cache[ck] = d

            filt_by_sym = {
                sym: apply_causal_filter(
                    raw_cache[ck][sym], assets_tf[tf][sym][1], macro_map[sym], fmode
                )
                for sym in raw_cache[ck]
            }
            ex_spec = exit_map[ex_id]
            for prof in (p50, p20):
                for em in BATCH12_EXEC_MODES:
                    sim = simulate_bidirectional_portfolio(
                        assets_data=assets_tf[tf],
                        signals_by_sym=filt_by_sym,
                        atr_by_sym=atr_tf[tf],
                        qvol_by_sym=qvol_tf[tf],
                        exit_mode=ex_spec,
                        timeframe=tf,
                        profile=prof,
                        exec_mode=em,
                        tie_breaker="volume_24h",
                    )
                    tot_row = next(x for x in sim["rows"] if x["side_slice"] == "TOTAL")
                    cap = prof.capital_usdt
                    ref30 = c34_30m_ref.get((win.window_id, prof.id, em))
                    phase2_rows.append(
                        {
                            "window_id": win.window_id,
                            "symbols_count": len(assets_tf[tf]),
                            "timeframe": tf,
                            "strategy_id": sid,
                            "exit_mode": ex_id,
                            "filter_mode": fmode,
                            "exec_mode": em,
                            "profile_id": prof.id,
                            "selected_from": origin,
                            "trades_closed": tot_row["trades_closed"],
                            "insufficient_evidence": tot_row["insufficient_evidence"],
                            "win_rate_pct": tot_row["win_rate_pct"],
                            "net_return_usdt": tot_row["net_return_usdt"],
                            "net_return_pct": tot_row["net_return_pct"],
                            "delta_ret_pct_vs_c34_30m": (
                                round(
                                    float(tot_row["net_return_pct"])
                                    - float(ref30["net_return_pct"]),
                                    2,
                                )
                                if ref30
                                else None
                            ),
                            "profit_factor": tot_row["profit_factor"],
                            "expectancy_r": tot_row["expectancy_r"],
                            "delta_er_vs_c34_30m": (
                                round(
                                    float(tot_row["expectancy_r"]) - float(ref30["expectancy_r"]),
                                    4,
                                )
                                if ref30
                                else None
                            ),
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

    skipped_rows = [
        {
            "timeframe": "4H",
            "strategy_id": s,
            "reason": "MTF strategy requires closed HTF > 4H series (not in Lote 13 cache)",
        }
        for s in skipped_mtf_4h
    ]
    write_csv(output_dir / "skipped_mtf_4h.csv", skipped_rows)
    write_csv(output_dir / "phase1_summary.csv", all_summary)
    write_csv(output_dir / "phase1_survivors.csv", all_survivors)
    write_csv(output_dir / "phase1_survivors_taker_taker.csv", tt_surv)
    write_csv(output_dir / "phase1_survivors_maker_taker.csv", mt_surv)
    write_csv(output_dir / "phase2_portfolio_results.csv", phase2_rows)
    (output_dir / "phase2_portfolio_results.json").write_text(
        json.dumps(phase2_rows, indent=2), encoding="utf-8"
    )

    manifest = {
        "batch": "lote_empirico_18_long_1h_4h_offline",
        "git_commit_sha": resolve_git_commit_sha(),
        "generated_at_utc": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "bitget_api_calls": 0,
        "cache_source": cache_source_label,
        "holdout_unlocked": False,
        "timeframes": list(BATCH18_TIMEFRAMES),
        "side_mode": "LONG",
        "skipped_mtf_4h": list(skipped_mtf_4h),
        "agg_4h_discarded_incomplete_windows": agg_4h_inc,
        "agg_1h_misaligned_bars": agg_1h_mis,
        "symbols_available_by_tf_window": avail_counts_tf,
        "filters": list(BATCH16_FILTERS),
        "exit_modes": [e.mode_id for e in BATCH12_EXIT_MODES],
        "exec_modes": list(BATCH12_EXEC_MODES),
        "phase2_selected": [list(k) for k in selected],
        "caveats": list(BATCH18_CAVEATS),
        "counts": {
            "templates_1h": len(ids_by_tf["1H"]),
            "templates_4h": len(ids_by_tf["4H"]),
            "skipped_mtf_4h": len(skipped_mtf_4h),
            "phase1_configs_evaluated": len(all_summary),
            "phase1_per_symbol_rows": len(per_symbol_rows),
            "phase1_survivors_total": len(all_survivors),
            "phase1_survivors_taker_taker": len(tt_surv),
            "phase1_survivors_maker_taker": len(mt_surv),
            "phase2_candidates_count": len(selected),
            "phase2_portfolio_simulations": len(phase2_rows),
            "phase2_liquidations": sum(int(r["liquidations"]) for r in phase2_rows),
        },
        "top_10_taker_taker": tt_surv[:10],
        "top_10_maker_taker": mt_surv[:10],
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    _write_readme(output_dir, manifest, tt_surv, mt_surv, phase2_rows, c34_30m_ref)
    return manifest
