"""Lote Empírico 22 — Varredura Sistemática dos 122 templates em `6H`, `12H` e `1D` (Offline).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; zero API keys; zero chamadas à API Bitget.
- Reaproveita 100% o cache local do Lote 13 (trava `_forbid_http`, nenhum holdout novo).
- Sem alterações nos 15 workflows de paper trading, painel unificado ou paper-state/*.
- Agregação estritamente causal `aggregate_1h_to_htf` a partir de barras 1H fechadas em UTC
  (market + mark preservando preço de marca real para liquidação); janelas incompletas
  descartadas e desalinhamentos contabilizados.
- Catálogo completo de 122 templates, `LONG` e `SHORT` separados:
  * 117 templates não-MTF avaliados em `6H`, `12H` e `1D` (`234` braços direcionais por TF).
  * 5 templates MTF (`S67..S71`) explicitamente pulados e registrados em `skipped_mtf_htf.csv`
    por ausência de série HTF superior a `4H` no cache (evita look-ahead/MTF inválido).
- Saídas: `fixed_2_0r`, `fixed_3_5r`, `hybrid_p50_2_0r_be_trail` (stop inicial ATR 2.0x).
- Filtros causais: `4H_EMA200_CAUSAL` e `LOCAL_EMA100_CAUSAL`.
- Foco prioritário em `taker_taker` (`maker_taker` apenas como referência com ressalva OHLCV).
- Fase 1 reporta gates `n >= 20` e `n >= 30` (`insufficient_evidence` se `< 30` em qualquer janela)
  e `%` de moedas positivas em ambas as janelas (`W1_2025_2026_BEAR_MIX` e `W2_2024_BULL_MIX`).
- Fase 2 simula carteira multi-ativo (`taker_taker`, 2 slots globais, 5x, `volume_24h` exato via
  `simulate_htf_bidirectional_portfolio`) em `reference_50_5x` e `reference_20_5x` e compara
  diretamente com `S32_LS_HYBRID | 6H`, `S14_LS_2R | 6H` e `C43_LS_3_5R | 12H`.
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
)
from bitget_lab.research.batch15_htf import (
    HTF_TIMEFRAMES,
    HtfTimeframe,
    aggregate_1h_to_htf,
    simulate_htf_bidirectional_portfolio,
)
from bitget_lab.research.batch16_long_ltf import (
    BATCH16_FILTERS,
    _build_long_filter_masks,
    _load_long_strategy_ids,
)
from bitget_lab.research.batch21_short_1h_4h import _build_short_filter_masks
from bitget_lab.risk import ContractSpec, ExitManagementConfig, StopModelConfig
from bitget_lab.strategies import generate_strategy_signals

SideDir = Literal["LONG", "SHORT"]
BATCH22_SIDES: tuple[SideDir, ...] = ("LONG", "SHORT")
HTF_HOURS: dict[HtfTimeframe, int] = {"6H": 6, "12H": 12, "1D": 24}
W1_ID = "W1_2025_2026_BEAR_MIX"
W2_ID = "W2_2024_BULL_MIX"
MIN_BARS_EVAL = 30

BATCH22_CAVEATS: tuple[str, ...] = (
    "offline_cache_only: zero chamadas à API pública da Bitget; dados carregados "
    "exclusivamente do cache local do Lote 13 (batch13-shard-0..4, Run 52400568469).",
    "no_new_holdout_unlocked: estudo multi-regime sobre W1_2025_2026_BEAR_MIX (20 moedas) "
    "e W2_2024_BULL_MIX (17 moedas reais) sem desbloquear nenhum holdout novo.",
    "mtf_htf_skipped: as 5 estratégias MTF (S67, S68, S69, S70, S71) foram explicitamente "
    "puladas em 6H, 12H e 1D por ausência de série HTF superior a 4H no cache (4H é menor que "
    "6H/12H/1D e causaria MTF inválido ou look-ahead).",
    "ema_warmup_htf: em 1D (e parcialmente 12H), moedas listadas em 2024 (ex.: CATIUSDT, "
    "MEUSDT, MOVEUSDT, HYPEUSDT) não atingem 100 barras para `LOCAL_EMA100_CAUSAL` nem 200 "
    "barras 4H para `4H_EMA200_CAUSAL`; todas estão reportadas em `availability_and_warmup.csv` "
    "com zero imputação.",
    "insufficient_evidence_flag: configs com < 30 trades em W1 ou W2 são explicitamente "
    "marcadas com `insufficient_evidence=True`, mesmo quando passam o gate auxiliar `n >= 20`.",
    "taker_taker_primary: seleção e Fase 2 utilizam exclusivamente `taker_taker` (via "
    "`simulate_htf_bidirectional_portfolio`, lookback 24h exato: 6H=4, 12H=2, 1D=1).",
    "maker_taker_ohlcv_ref_only: números `maker_taker` na Fase 1 servem apenas como referência "
    "— barras OHLCV não modelam fila do livro de ofertas, execução parcial nem non-fill; "
    "stop-loss, trailing e breakeven são sempre taker (0,06% / 3 bps).",
    "availability_2024: INITUSDT, HOMEUSDT e SKYAIUSDT inexistem em W2_2024 (zero imputação).",
)


def _forbid_http(url: str, params: dict[str, Any]) -> dict[str, Any]:
    raise RuntimeError(f"OFFLINE_CACHE_ONLY: HTTP call forbidden ({url}, {params})")


def get_htf_strategies() -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Retorna `(avaliáveis_não_mtf, puladas_mtf)` para 6H/12H/1D."""
    all_ids = _load_long_strategy_ids()
    kept = tuple(s for s in all_ids if s not in _MTF_STRATEGY_IDS)
    skipped = tuple(s for s in all_ids if s in _MTF_STRATEGY_IDS)
    return kept, skipped


def _load_1h_and_htf_series(
    api: BitgetPublicClient,
    symbol: str,
    start_ms: int,
    end_ms: int,
    macro_warmup_days: int = 45,
) -> tuple[
    dict[HtfTimeframe, tuple[OHLCVBar, ...]],
    tuple[OHLCVBar, ...],
    dict[HtfTimeframe, tuple[int, int]],
    int,
]:
    """Carrega 1H (market+mark), agrega causalmente para 6H/12H/1D e carrega 4H warmup."""
    mkt_1h, _ = api.fetch_candles(
        symbol=symbol, timeframe="1H", start_ms=start_ms, end_ms=end_ms, is_mark_price=False
    )
    mark_1h, _ = api.fetch_candles(
        symbol=symbol, timeframe="1H", start_ms=start_ms, end_ms=end_ms, is_mark_price=True
    )
    merged_1h = _merge_mark_bars(mkt_1h, mark_1h)
    htf_map: dict[HtfTimeframe, tuple[OHLCVBar, ...]] = {}
    agg_stats: dict[HtfTimeframe, tuple[int, int]] = {}
    for tf in HTF_TIMEFRAMES:
        bars_htf, rep = aggregate_1h_to_htf(merged_1h, hours=HTF_HOURS[tf])
        htf_map[tf] = bars_htf
        agg_stats[tf] = (rep.discarded_incomplete_windows, rep.discarded_misaligned_bars)

    start_4h = start_ms - macro_warmup_days * 24 * 3_600_000
    macro_4h, _ = api.fetch_candles(
        symbol=symbol, timeframe="4H", start_ms=start_4h, end_ms=end_ms, is_mark_price=False
    )
    return htf_map, macro_4h, agg_stats, len(merged_1h)


def _eval_worker(
    args: tuple[str, str, str, tuple[str, ...], str | None],
) -> tuple[str, str, list[dict[str, Any]], list[dict[str, Any]]]:
    """Worker paralelo: avalia 117 templates × LONG/SHORT × 6H/12H/1D em 1 (window, symbol)."""
    cache_dir_str, window_id, symbol, strategy_ids, ckpt_dir_str = args
    ckpt_path: Path | None = None
    if ckpt_dir_str:
        ckpt_path = Path(ckpt_dir_str) / f"{window_id}__{symbol}.json"
        if ckpt_path.exists():
            saved = json.loads(ckpt_path.read_text(encoding="utf-8"))
            return window_id, symbol, saved["rows"], saved["avail"]

    win = next(w for w in BATCH13_WINDOWS if w.window_id == window_id)
    api = BitgetPublicClient(
        cache=MarketDataCache(Path(cache_dir_str)),
        http_get=_forbid_http,
        request_interval_seconds=0.0,
    )
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    if symbol not in contracts:
        return window_id, symbol, [], []

    htf_map, macro_4h, agg_stats, n_1h = _load_1h_and_htf_series(
        api, symbol, win.start_ms, win.end_ms
    )
    ct = contracts[symbol]
    stop_cfg = StopModelConfig(mode="atr", atr_multiplier=2.0)
    exit_stub = ExitManagementConfig(target_r_multiple=2.0, allow_signal_exit=False)

    out_rows: list[dict[str, Any]] = []
    avail_rows: list[dict[str, Any]] = []

    for tf in HTF_TIMEFRAMES:
        bars = htf_map[tf]
        inc_w, mis_1h = agg_stats[tf]
        evaluated = len(bars) >= MIN_BARS_EVAL
        tf_row_count = 0
        if evaluated:
            atr14 = _compute_atr_filled(bars, ct.tick_size, 14)
            masks_by_side = {
                "LONG": _build_long_filter_masks(bars, macro_4h),
                "SHORT": _build_short_filter_masks(bars, macro_4h),
            }
            for sid in strategy_ids:
                for side in BATCH22_SIDES:
                    raw_e, _ = generate_strategy_signals(
                        strategy_id=sid,
                        bars=bars,
                        side_mode=side,
                        stop_config=stop_cfg,
                        exit_config=exit_stub,
                        htf_bars=None,
                    )
                    if not raw_e:
                        continue
                    masks = masks_by_side[side]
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
                                tf_row_count += 1
                                out_rows.append(
                                    {
                                        "window_id": window_id,
                                        "timeframe": tf,
                                        "side": side,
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
        avail_rows.append(
            {
                "window_id": window_id,
                "timeframe": tf,
                "symbol": symbol,
                "bars_1h": n_1h,
                "bars_htf_agg": len(bars),
                "macro_4h_warmup": len(macro_4h),
                "discarded_incomplete_windows": inc_w,
                "discarded_misaligned_1h": mis_1h,
                "short_for_local_ema100": len(bars) < 100,
                "short_for_macro_ema200_4h": len(macro_4h) < 200,
                "evaluated": evaluated,
                "phase1_rows": tf_row_count,
            }
        )

    if ckpt_path is not None:
        ckpt_path.parent.mkdir(parents=True, exist_ok=True)
        ckpt_path.write_text(json.dumps({"rows": out_rows, "avail": avail_rows}), encoding="utf-8")
    return window_id, symbol, out_rows, avail_rows


def aggregate_phase1_htf(
    *,
    per_symbol_rows: Sequence[dict[str, Any]],
    strategy_ids: Sequence[str],
    avail_counts_tf: dict[str, dict[str, int]],
    min_pct_coins_pos: float = 55.0,
) -> list[dict[str, Any]]:
    """Agrega Fase 1 por `(tf, side, strategy, exit, filter, exec)` com gates n>=20 e n>=30."""
    grouped: dict[tuple[str, str, str, str, str, str, str], list[dict[str, Any]]] = {}
    for r in per_symbol_rows:
        gk = (
            r["window_id"],
            r["timeframe"],
            r["side"],
            r["strategy_id"],
            r["exit_mode"],
            r["filter_mode"],
            r["exec_mode"],
        )
        grouped.setdefault(gk, []).append(r)

    summary: list[dict[str, Any]] = []
    for tf in HTF_TIMEFRAMES:
        for side in BATCH22_SIDES:
            for sid in strategy_ids:
                for ex in BATCH12_EXIT_MODES:
                    for fmode in BATCH16_FILTERS:
                        for em in BATCH12_EXEC_MODES:
                            stats: dict[str, dict[str, Any]] = {}
                            for win in BATCH13_WINDOWS:
                                sub = grouped.get(
                                    (win.window_id, tf, side, sid, ex.mode_id, fmode, em), []
                                )
                                n_univ = max(1, avail_counts_tf[tf].get(win.window_id, 1))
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
                                stats[win.window_id] = {
                                    "trades": nt,
                                    "wr": round(100.0 * nw / nt, 2) if nt else 0.0,
                                    "pos_coins": pos_syms,
                                    "pct_pos": round(100.0 * pos_syms / n_univ, 2),
                                    "net": round(net, 2),
                                    "pf": (
                                        round(gw / gl, 4)
                                        if gl > 0.0
                                        else (99.0 if gw > 0.0 else 0.0)
                                    ),
                                    "er": round(rs / nt, 4) if nt else 0.0,
                                    "st01": round(st01, 2),
                                    "st03": round(st03, 2),
                                    "liqs": liqs,
                                }
                            w1 = stats[W1_ID]
                            w2 = stats[W2_ID]
                            if w1["trades"] == 0 and w2["trades"] == 0:
                                continue
                            both_pos = w1["net"] > 0.0 and w2["net"] > 0.0
                            both_pct = (
                                w1["pct_pos"] >= min_pct_coins_pos
                                and w2["pct_pos"] >= min_pct_coins_pos
                            )
                            passes_n20 = (
                                both_pos and both_pct and w1["trades"] >= 20 and w2["trades"] >= 20
                            )
                            passes_n30 = (
                                both_pos and both_pct and w1["trades"] >= 30 and w2["trades"] >= 30
                            )
                            insuff = w1["trades"] < 30 or w2["trades"] < 30
                            both_st03 = w1["st03"] > 0.0 and w2["st03"] > 0.0
                            summary.append(
                                {
                                    "timeframe": tf,
                                    "side": side,
                                    "strategy_id": sid,
                                    "exit_mode": ex.mode_id,
                                    "filter_mode": fmode,
                                    "exec_mode": em,
                                    "passes_n30_gate": passes_n30,
                                    "passes_n20_gate": passes_n20,
                                    "both_positive": both_pos,
                                    "both_st03_positive": both_st03,
                                    "insufficient_evidence": insuff,
                                    "min_er": round(min(w1["er"], w2["er"]), 4),
                                    "min_pf": round(min(w1["pf"], w2["pf"]), 4),
                                    "w1_trades": w1["trades"],
                                    "w1_wr_pct": w1["wr"],
                                    "w1_pos_coins": w1["pos_coins"],
                                    "w1_pct_coins_pos": w1["pct_pos"],
                                    "w1_net_usdt": w1["net"],
                                    "w1_pf": w1["pf"],
                                    "w1_er": w1["er"],
                                    "w1_st01_usdt": w1["st01"],
                                    "w1_st03_usdt": w1["st03"],
                                    "w1_liqs": w1["liqs"],
                                    "w2_trades": w2["trades"],
                                    "w2_wr_pct": w2["wr"],
                                    "w2_pos_coins": w2["pos_coins"],
                                    "w2_pct_coins_pos": w2["pct_pos"],
                                    "w2_net_usdt": w2["net"],
                                    "w2_pf": w2["pf"],
                                    "w2_er": w2["er"],
                                    "w2_st01_usdt": w2["st01"],
                                    "w2_st03_usdt": w2["st03"],
                                    "w2_liqs": w2["liqs"],
                                }
                            )
    summary.sort(
        key=lambda x: (
            not x["passes_n30_gate"],
            not x["passes_n20_gate"],
            not x["both_st03_positive"],
            -x["min_er"],
            -x["min_pf"],
        )
    )
    return summary


def select_balanced_htf_survivors(
    tt_rows: Sequence[dict[str, Any]],
    *,
    per_bucket: int = 3,
    max_total: int = 16,
) -> list[tuple[HtfTimeframe, SideDir, str, str, FilterMode, str]]:
    """Seleciona sobreviventes `taker_taker` balanceados entre `6H/12H/1D` e `LONG/SHORT`."""
    selected: list[tuple[HtfTimeframe, SideDir, str, str, FilterMode, str]] = []
    seen_cfg: set[tuple[str, str, str, str, str]] = set()
    bucket_counts: dict[tuple[str, str], int] = {}

    def _try_add(rows: Sequence[dict[str, Any]], origin: str, respect_bucket: bool) -> None:
        for r in rows:
            if len(selected) >= max_total:
                return
            tf = r["timeframe"]
            side = r["side"]
            ck = (tf, side, r["strategy_id"], r["exit_mode"], r["filter_mode"])
            if ck in seen_cfg:
                continue
            bk = (tf, side)
            if respect_bucket and bucket_counts.get(bk, 0) >= per_bucket:
                continue
            seen_cfg.add(ck)
            bucket_counts[bk] = bucket_counts.get(bk, 0) + 1
            selected.append(
                (tf, side, r["strategy_id"], r["exit_mode"], r["filter_mode"], origin)
            )

    n30 = [r for r in tt_rows if r["passes_n30_gate"]]
    n20_only = [r for r in tt_rows if r["passes_n20_gate"] and not r["passes_n30_gate"]]
    both_pos = [r for r in tt_rows if r["both_positive"] and not r["passes_n20_gate"]]

    _try_add(n30, "tt_n30_gate", True)
    _try_add(n20_only, "tt_n20_insuff", True)
    if len(selected) < max_total:
        _try_add(n30, "tt_n30_gate_fill", False)
    if len(selected) < max_total:
        _try_add(n20_only, "tt_n20_insuff_fill", False)
    if not selected:
        _try_add(both_pos, "tt_both_pos_fallback", True)
    return selected


def _write_readme(
    output_dir: Path,
    manifest: dict[str, Any],
    tt_long: list[dict[str, Any]],
    tt_short: list[dict[str, Any]],
    phase2_rows: list[dict[str, Any]],
    baseline_rows: list[dict[str, Any]],
    short_warmup_summary: list[str],
) -> None:
    c = manifest["counts"]
    av = manifest["symbols_available_by_tf_window"]
    lines = [
        "# Lote Empírico 22 — Varredura Sistemática dos 122 Templates em `6H`, `12H` e `1D`",
        "",
        f"- **Fonte de dados:** `{manifest['cache_source']}` — **zero chamadas à API Bitget**.",
        "- **Travas:** `LIVE_TRADING_ENABLED = False`, zero API keys, nenhum holdout novo.",
        "- **Cobertura (`117` não-MTF avaliados por lado em cada TF; puladas: "
        + ", ".join(f"`{s}`" for s in manifest["skipped_mtf_htf"])
        + "):**",
        f"  - `6H`: {av['6H'][W1_ID]} moedas (`W1`) / {av['6H'][W2_ID]} (`W2`).",
        f"  - `12H`: {av['12H'][W1_ID]} moedas (`W1`) / {av['12H'][W2_ID]} (`W2`).",
        f"  - `1D`: {av['1D'][W1_ID]} moedas (`W1`) / {av['1D'][W2_ID]} (`W2`).",
        "- **Agregação causal `1H -> HTF`:** "
        f"`incomplete_windows={c['agg_discarded_incomplete_windows']}`, "
        f"`misaligned_1h={c['agg_discarded_misaligned_1h']}`.",
        f"- **Fase 1:** `{c['phase1_configs_evaluated']}` configs "
        f"(`{c['phase1_per_symbol_rows']}` linhas por moeda/TF/lado).",
        f"- **Sobreviventes `taker_taker` (`net > 0`, `>= 55%` moedas pos. em W1 e W2):** "
        f"`n>=30`: **{c['tt_n30_long']} LONG** · **{c['tt_n30_short']} SHORT** | "
        f"`n>=20` (incl. `insufficient_evidence`): **{c['tt_n20_long']} LONG** · "
        f"**{c['tt_n20_short']} SHORT**.",
        f"- **Referência `maker_taker` (apenas ref., ressalva OHLCV):** "
        f"`n>=30`: `{c['mt_n30_total']}` · `n>=20`: `{c['mt_n20_total']}`.",
        f"- **Fase 2 (`taker_taker`, 2 slots, 5x, `volume_24h` exato):** "
        f"`{c['phase2_candidates_count']}` candidatos, `{c['phase2_portfolio_simulations']}` sims, "
        f"`{c['phase2_liquidations']}` liquidações.",
        "",
        "## 1. Moedas Curtas para Warmup de EMA100 / EMA200 4H (`W2_2024`)",
        "",
    ]
    for sline in short_warmup_summary:
        lines.append(f"- {sline}")

    def _tbl_p1(title: str, rows: list[dict[str, Any]]) -> None:
        lines.extend(
            [
                "",
                f"## {title}",
                "",
                "| TF | Estrat. | Saída | Filtro | Gate | W1 tr | W1 %pos | W1 PF | W1 E[R] "
                "| W1 St03 | W2 tr | W2 %pos | W2 PF | W2 E[R] | W2 St03 |",
                "|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        if not rows:
            lines.append(
                "| _Nenhum sobrevivente._ | — | — | — | — | — | — | — | — | — | — | — | — | — | — |"
            )
            return
        for r in rows[:15]:
            gate = "n>=30" if r["passes_n30_gate"] else "n>=20 (IE)"
            lines.append(
                f"| `{r['timeframe']}` | `{r['strategy_id']}` | `{r['exit_mode']}` "
                f"| `{r['filter_mode']}` | `{gate}` "
                f"| {r['w1_trades']} | {r['w1_pct_coins_pos']}% | {r['w1_pf']} "
                f"| {r['w1_er']:+.4f} | {r['w1_st03_usdt']:+.1f} "
                f"| {r['w2_trades']} | {r['w2_pct_coins_pos']}% | {r['w2_pf']} "
                f"| {r['w2_er']:+.4f} | {r['w2_st03_usdt']:+.1f} |"
            )

    _tbl_p1("2. Fase 1 — Sobreviventes `taker_taker` | `LONG` (Top 15)", tt_long)
    _tbl_p1("3. Fase 1 — Sobreviventes `taker_taker` | `SHORT` (Top 15)", tt_short)

    lines += [
        "",
        "## 4. Fase 2 — Carteira Multi-Ativo (`reference_50_5x`, `taker_taker`)",
        "",
        "| TF | Lado | Estrat. | Saída | Filtro | W1 tr | W1 Ret% | W1 PF | W1 E[R] | W1 DD% "
        "| W1 St03% | W2 tr | W2 Ret% | W2 PF | W2 E[R] | W2 DD% | W2 St03% | Liq |",
        "|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    by_cfg: dict[tuple[str, str, str, str, str], dict[str, dict[str, Any]]] = {}
    for r in phase2_rows:
        if r["profile_id"] != "reference_50_5x":
            continue
        k = (r["timeframe"], r["side"], r["strategy_id"], r["exit_mode"], r["filter_mode"])
        by_cfg.setdefault(k, {})[r["window_id"]] = r

    for (tf, side, sid, ex_id, fm), wm in sorted(
        by_cfg.items(),
        key=lambda kv: -min(
            float(kv[1].get(W1_ID, {}).get("net_return_pct", -999)),
            float(kv[1].get(W2_ID, {}).get("net_return_pct", -999)),
        ),
    ):
        w1 = wm.get(W1_ID, {})
        w2 = wm.get(W2_ID, {})
        liqs = int(w1.get("liquidations", 0)) + int(w2.get("liquidations", 0))
        w1_tr = f"{w1.get('trades_closed', 0)}{'*' if w1.get('insufficient_evidence') else ''}"
        w2_tr = f"{w2.get('trades_closed', 0)}{'*' if w2.get('insufficient_evidence') else ''}"
        lines.append(
            f"| `{tf}` | `{side}` | `{sid}` | `{ex_id}` | `{fm}` "
            f"| {w1_tr} | {w1.get('net_return_pct', 0)}% | {w1.get('profit_factor')} "
            f"| {w1.get('expectancy_r')} | {w1.get('max_drawdown_pct')}% "
            f"| {w1.get('stress_003_net_pct', 0)}% "
            f"| {w2_tr} | {w2.get('net_return_pct', 0)}% | {w2.get('profit_factor')} "
            f"| {w2.get('expectancy_r')} | {w2.get('max_drawdown_pct')}% "
            f"| {w2.get('stress_003_net_pct', 0)}% | {liqs} |"
        )

    lines += [
        "",
        "## 5. Baselines Ativos HTF (`LONG_AND_SHORT`, `taker_taker`)",
        "",
        "| Baseline | Janela | Perfil | Trades | WR% | Ret% | PF | E[R] | DD% | St03% | Liq |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for b in baseline_rows:
        bt = f"{b['trades_closed']}{'*' if b['insufficient_evidence'] else ''}"
        lines.append(
            f"| `{b['baseline_id']}` | `{b['window_id']}` | `{b['profile_id']}` "
            f"| {bt} | {b['win_rate_pct']}% | {b['net_return_pct']}% "
            f"| {b['profit_factor']} | {b['expectancy_r']} | {b['max_drawdown_pct']}% "
            f"| {b['stress_003_net_pct']}% | {b['liquidations']} |"
        )

    lines += ["", "_`*` indica `insufficient_evidence` (`< 30` trades fechados)._", ""]
    lines += ["## 6. Ressalvas", ""]
    for c_txt in BATCH22_CAVEATS:
        lines.append(f"- {c_txt}")
    (output_dir / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_batch22_htf_full_catalog_study(
    *,
    cache_dir: Path,
    output_dir: Path,
    max_workers: int | None = None,
    per_bucket_phase2: int = 3,
    max_total_phase2: int = 16,
    checkpoint_dir: Path | None = None,
    cache_source_label: str = "batch13-shard-0..4 (Run 52400568469)",
) -> dict[str, Any]:
    """Executa Lote 22 offline em `6H`, `12H` e `1D` (117 não-MTF × LONG/SHORT)."""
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

    strategy_ids, skipped_mtf = get_htf_strategies()
    ckpt_str = str(checkpoint_dir) if checkpoint_dir else None
    tasks = [
        (str(cache_dir), win.window_id, sym, strategy_ids, ckpt_str)
        for win in BATCH13_WINDOWS
        for sym in BATCH12_SYMBOLS
        if sym in contracts
    ]

    workers = max_workers or min(4, os.cpu_count() or 1)
    print(
        f"[Lote 22 Fase 1] tasks={len(tasks)} workers={workers} "
        f"templates={len(strategy_ids)} (skip_mtf={list(skipped_mtf)})",
        flush=True,
    )
    per_symbol_rows: list[dict[str, Any]] = []
    avail_rows: list[dict[str, Any]] = []
    avail_syms: dict[str, dict[str, set[str]]] = {
        tf: {w.window_id: set() for w in BATCH13_WINDOWS} for tf in HTF_TIMEFRAMES
    }
    done = 0

    def _consume(
        wid: str, sym: str, chunk: list[dict[str, Any]], avs: list[dict[str, Any]]
    ) -> None:
        nonlocal done
        done += 1
        per_symbol_rows.extend(chunk)
        avail_rows.extend(avs)
        for ar in avs:
            if ar["evaluated"]:
                avail_syms[ar["timeframe"]][wid].add(sym)
        if done % 10 == 0 or done == len(tasks):
            print(f"[Fase 1 {done}/{len(tasks)}] last={wid} {sym}: rows={len(chunk)}", flush=True)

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
        for tf in HTF_TIMEFRAMES
    }
    all_summary = aggregate_phase1_htf(
        per_symbol_rows=per_symbol_rows,
        strategy_ids=strategy_ids,
        avail_counts_tf=avail_counts_tf,
    )
    tt_rows = [r for r in all_summary if r["exec_mode"] == "taker_taker"]
    mt_rows = [r for r in all_summary if r["exec_mode"] == "maker_taker"]
    tt_long_surv = [r for r in tt_rows if r["side"] == "LONG" and r["passes_n20_gate"]]
    tt_short_surv = [r for r in tt_rows if r["side"] == "SHORT" and r["passes_n20_gate"]]
    mt_ref_surv = [r for r in mt_rows if r["passes_n20_gate"]]

    selected = select_balanced_htf_survivors(
        tt_rows, per_bucket=per_bucket_phase2, max_total=max_total_phase2
    )
    exit_map = {e.mode_id: e for e in BATCH12_EXIT_MODES}
    print(
        f"[Lote 22 Fase 2] avail={avail_counts_tf} tt_n20(L/S)="
        f"{len(tt_long_surv)}/{len(tt_short_surv)} selected={len(selected)}",
        flush=True,
    )

    baseline_specs: tuple[tuple[str, HtfTimeframe, str, str, FilterMode], ...] = (
        ("S32_LS_HYBRID", "6H", "S32", "hybrid_p50_2_0r_be_trail", "4H_EMA200_CAUSAL"),
        ("S14_LS_2R", "6H", "S14", "fixed_2_0r", "4H_EMA200_CAUSAL"),
        ("C43_LS_3_5R", "12H", "C43", "fixed_3_5r", "4H_EMA200_CAUSAL"),
    )
    baseline_rows: list[dict[str, Any]] = []
    baseline_lookup: dict[tuple[str, str, str], dict[str, Any]] = {}
    phase2_rows: list[dict[str, Any]] = []

    for win in BATCH13_WINDOWS:
        assets_tf: dict[HtfTimeframe, dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]]] = {
            tf: {} for tf in HTF_TIMEFRAMES
        }
        macro_map: dict[str, tuple[OHLCVBar, ...]] = {}
        atr_tf: dict[HtfTimeframe, dict[str, list[float]]] = {tf: {} for tf in HTF_TIMEFRAMES}
        qvol_tf: dict[HtfTimeframe, dict[str, list[float]]] = {tf: {} for tf in HTF_TIMEFRAMES}

        for sym in BATCH12_SYMBOLS:
            if sym not in contracts:
                continue
            htf_map, m4h, _, _ = _load_1h_and_htf_series(api, sym, win.start_ms, win.end_ms)
            ct = contracts[sym]
            macro_map[sym] = m4h
            for tf in HTF_TIMEFRAMES:
                bars = htf_map[tf]
                if len(bars) < MIN_BARS_EVAL:
                    continue
                assets_tf[tf][sym] = (ct, bars)
                atr_tf[tf][sym] = _compute_atr_filled(bars, ct.tick_size, 14)
                pq = [0.0] * (len(bars) + 1)
                for bi, b in enumerate(bars):
                    pq[bi + 1] = pq[bi] + max(0.0, b.volume * b.close)
                qvol_tf[tf][sym] = pq

        # Baselines ativos HTF (LONG_AND_SHORT, taker_taker)
        for bl_id, tf, sid, ex_id, fmode in baseline_specs:
            filt_by_sym: dict[str, list[EntrySignal]] = {}
            for sym, (_, bars) in assets_tf[tf].items():
                raw_e, _ = generate_strategy_signals(
                    strategy_id=sid,
                    bars=bars,
                    side_mode="LONG_AND_SHORT",
                    stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                    exit_config=ExitManagementConfig(
                        target_r_multiple=2.0, allow_signal_exit=False
                    ),
                )
                filt_by_sym[sym] = apply_causal_filter(raw_e, bars, macro_map[sym], fmode)
            for prof in (p50, p20):
                sim = simulate_htf_bidirectional_portfolio(
                    assets_data=assets_tf[tf],
                    signals_by_sym=filt_by_sym,
                    atr_by_sym=atr_tf[tf],
                    qvol_by_sym=qvol_tf[tf],
                    exit_mode=exit_map[ex_id],
                    timeframe=tf,
                    profile=prof,
                )
                tot = next(x for x in sim["rows"] if x["side_slice"] == "TOTAL")
                rec = {
                    "baseline_id": bl_id,
                    "window_id": win.window_id,
                    "symbols_count": len(assets_tf[tf]),
                    "timeframe": tf,
                    "strategy_id": sid,
                    "exit_mode": ex_id,
                    "filter_mode": fmode,
                    "profile_id": prof.id,
                    **tot,
                }
                baseline_rows.append(rec)
                baseline_lookup[(bl_id, win.window_id, prof.id)] = rec

        # Candidatos selecionados (taker_taker)
        raw_cache: dict[tuple[HtfTimeframe, SideDir, str], dict[str, list[EntrySignal]]] = {}
        for tf, side, sid, ex_id, fmode, origin in selected:
            ck = (tf, side, sid)
            if ck not in raw_cache:
                d: dict[str, list[EntrySignal]] = {}
                for sym, (_, bars) in assets_tf[tf].items():
                    re_e, _ = generate_strategy_signals(
                        strategy_id=sid,
                        bars=bars,
                        side_mode=side,
                        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                        exit_config=ExitManagementConfig(
                            target_r_multiple=2.0, allow_signal_exit=False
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
            for prof in (p50, p20):
                sim = simulate_htf_bidirectional_portfolio(
                    assets_data=assets_tf[tf],
                    signals_by_sym=filt_by_sym,
                    atr_by_sym=atr_tf[tf],
                    qvol_by_sym=qvol_tf[tf],
                    exit_mode=exit_map[ex_id],
                    timeframe=tf,
                    profile=prof,
                )
                tot = next(x for x in sim["rows"] if x["side_slice"] == "TOTAL")
                b_s32 = baseline_lookup.get(("S32_LS_HYBRID", win.window_id, prof.id))
                b_s14 = baseline_lookup.get(("S14_LS_2R", win.window_id, prof.id))
                b_c43 = baseline_lookup.get(("C43_LS_3_5R", win.window_id, prof.id))
                phase2_rows.append(
                    {
                        "window_id": win.window_id,
                        "symbols_count": len(assets_tf[tf]),
                        "timeframe": tf,
                        "side": side,
                        "strategy_id": sid,
                        "exit_mode": ex_id,
                        "filter_mode": fmode,
                        "exec_mode": "taker_taker",
                        "profile_id": prof.id,
                        "selected_from": origin,
                        **tot,
                        "delta_ret_pct_vs_s32_6h": (
                            round(float(tot["net_return_pct"]) - float(b_s32["net_return_pct"]), 2)
                            if b_s32
                            else None
                        ),
                        "delta_ret_pct_vs_s14_6h": (
                            round(float(tot["net_return_pct"]) - float(b_s14["net_return_pct"]), 2)
                            if b_s14
                            else None
                        ),
                        "delta_ret_pct_vs_c43_12h": (
                            round(float(tot["net_return_pct"]) - float(b_c43["net_return_pct"]), 2)
                            if b_c43
                            else None
                        ),
                    }
                )

    short_warmup_summary: list[str] = []
    for tf in HTF_TIMEFRAMES:
        short_local = sorted(
            f"{r['symbol']}({r['bars_htf_agg']})"
            for r in avail_rows
            if r["window_id"] == W2_ID and r["timeframe"] == tf and r["short_for_local_ema100"]
        )
        short_4h = sorted(
            f"{r['symbol']}({r['macro_4h_warmup']})"
            for r in avail_rows
            if r["window_id"] == W2_ID and r["timeframe"] == tf and r["short_for_macro_ema200_4h"]
        )
        short_warmup_summary.append(
            f"`{tf}` `LOCAL_EMA100_CAUSAL` (<100 barras): "
            + (", ".join(short_local) if short_local else "nenhuma")
            + " · `4H_EMA200_CAUSAL` (<200 barras 4H): "
            + (", ".join(short_4h) if short_4h else "nenhuma")
        )

    skipped_rows = [
        {
            "timeframe": tf,
            "strategy_id": s,
            "reason": "MTF strategy requires closed HTF > 4H series (not in Lote 13 cache)",
        }
        for tf in HTF_TIMEFRAMES
        for s in skipped_mtf
    ]
    avail_rows.sort(key=lambda r: (r["timeframe"], r["window_id"], r["symbol"]))
    write_csv(output_dir / "skipped_mtf_htf.csv", skipped_rows)
    write_csv(output_dir / "availability_and_warmup.csv", avail_rows)
    write_csv(output_dir / "phase1_summary.csv", all_summary)
    write_csv(output_dir / "phase1_survivors_taker_taker_long.csv", tt_long_surv)
    write_csv(output_dir / "phase1_survivors_taker_taker_short.csv", tt_short_surv)
    write_csv(output_dir / "phase1_survivors_maker_taker_ref.csv", mt_ref_surv)
    write_csv(output_dir / "phase2_baselines.csv", baseline_rows)
    write_csv(output_dir / "phase2_portfolio_results.csv", phase2_rows)
    (output_dir / "phase2_portfolio_results.json").write_text(
        json.dumps(phase2_rows, indent=2), encoding="utf-8"
    )

    manifest = {
        "batch": "lote_empirico_22_htf_6h_12h_1d_full_catalog",
        "git_commit_sha": resolve_git_commit_sha(),
        "generated_at_utc": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "bitget_api_calls": 0,
        "cache_source": cache_source_label,
        "holdout_unlocked": False,
        "timeframes": list(HTF_TIMEFRAMES),
        "sides": list(BATCH22_SIDES),
        "skipped_mtf_htf": list(skipped_mtf),
        "symbols_available_by_tf_window": avail_counts_tf,
        "filters": list(BATCH16_FILTERS),
        "exit_modes": [e.mode_id for e in BATCH12_EXIT_MODES],
        "exec_modes_phase1": list(BATCH12_EXEC_MODES),
        "exec_mode_phase2": "taker_taker",
        "phase2_selected": [list(k) for k in selected],
        "caveats": list(BATCH22_CAVEATS),
        "counts": {
            "templates_evaluated_per_tf_side": len(strategy_ids),
            "skipped_mtf_per_tf": len(skipped_mtf),
            "agg_discarded_incomplete_windows": sum(
                int(r["discarded_incomplete_windows"]) for r in avail_rows
            ),
            "agg_discarded_misaligned_1h": sum(
                int(r["discarded_misaligned_1h"]) for r in avail_rows
            ),
            "phase1_configs_evaluated": len(all_summary),
            "phase1_per_symbol_rows": len(per_symbol_rows),
            "tt_n30_long": sum(1 for r in tt_long_surv if r["passes_n30_gate"]),
            "tt_n30_short": sum(1 for r in tt_short_surv if r["passes_n30_gate"]),
            "tt_n20_long": len(tt_long_surv),
            "tt_n20_short": len(tt_short_surv),
            "mt_n30_total": sum(1 for r in mt_ref_surv if r["passes_n30_gate"]),
            "mt_n20_total": len(mt_ref_surv),
            "phase2_candidates_count": len(selected),
            "phase2_portfolio_simulations": len(phase2_rows),
            "phase2_liquidations": sum(int(r["liquidations"]) for r in phase2_rows),
        },
        "top_10_tt_long": tt_long_surv[:10],
        "top_10_tt_short": tt_short_surv[:10],
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    _write_readme(
        output_dir,
        manifest,
        tt_long_surv,
        tt_short_surv,
        phase2_rows,
        baseline_rows,
        short_warmup_summary,
    )
    return manifest
