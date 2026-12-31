"""Lote Empírico 21 — Varredura Sistemática EXCLUSIVA de SHORT em `1H` e `4H` (Offline).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; zero API keys; zero chamadas à API Bitget.
- Reaproveita 100% o cache local do Lote 13 (trava `_forbid_http`, nenhum holdout novo).
- Sem alterações nos 15 workflows de paper trading, painel unificado ou paper-state/*.
- Duas janelas opostas:
  * W1_2025_2026_BEAR_MIX: 2025-07-01..2026-12-25 UTC (20 moedas)
  * W2_2024_BULL_MIX: 2024-01-01..2025-01-01 UTC (17 moedas reais; zero imputação para
    INITUSDT, HOMEUSDT e SKYAIUSDT; HYPEUSDT reportada explicitamente em 4H).
- Catálogo completo:
  * `1H`: todos os 122 templates SHORT (estratégias MTF S67..S71 recebem `htf_bars=macro_4h`).
  * `4H`: 117 templates SHORT não-MTF (S67..S71 explicitamente puladas e salvas em
    `skipped_mtf_4h.csv` por incompatibilidade MTF / risco de look-ahead).
- Saídas: fixed_2_0r, fixed_3_5r, hybrid_p50_2_0r_be_trail (stop inicial ATR 2.0x).
- Filtros causais: 4H_EMA200_CAUSAL e LOCAL_EMA100_CAUSAL (estritamente SHORT: close < EMA).
- Execução: taker_taker e maker_taker realista (todas as saídas sempre taker).
- Peso especial à janela oposta W2_2024_BULL_MIX (viés vendedor de W1_2025_2026).
- Fase 2 prioriza sobreviventes `taker_taker` (sem muleta maker) + comparação direta com
  baselines puros `SHORT`: `C51_SHORT_3_5R | 30m` e `C43_SHORT_2R | 2H`.
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import load_lab_config
from bitget_lab.data import BitgetPublicClient, MarketDataCache, align_htf_to_ltf
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.indicators import ema
from bitget_lab.metrics import resolve_git_commit_sha
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch4_market_wide import _MTF_STRATEGY_IDS
from bitget_lab.research.batch5_maker_taker import _merge_mark_bars
from bitget_lab.research.batch11_exits import _compute_atr_filled, write_csv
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
from bitget_lab.research.batch15_htf import aggregate_1h_to_htf
from bitget_lab.research.batch16_long_ltf import (
    BATCH16_FILTERS,
    aggregate_phase1_and_select_survivors,
)
from bitget_lab.research.batch18_long_1h_4h import _load_1h_4h_series, select_phase2_tt_first
from bitget_lab.risk import ContractSpec, ExitManagementConfig, StopModelConfig
from bitget_lab.strategies import generate_strategy_signals

Batch21Tf = Literal["1H", "4H"]
BATCH21_TIMEFRAMES: tuple[Batch21Tf, ...] = ("1H", "4H")
W1_ID = "W1_2025_2026_BEAR_MIX"
W2_ID = "W2_2024_BULL_MIX"
W2_ER_WEIGHT = 0.65
W1_ER_WEIGHT = 0.35

BATCH21_CAVEATS: tuple[str, ...] = (
    "offline_cache_only: zero chamadas à API pública da Bitget; dados carregados "
    "exclusivamente do cache local do Lote 13 (batch13-shard-0..4, Run 52400568469).",
    "no_new_holdout_unlocked: estudo multi-regime sobre W1_2025_2026_BEAR_MIX (20 moedas) "
    "e W2_2024_BULL_MIX (17 moedas reais) sem desbloquear nenhum holdout novo.",
    "w2_bull_weight_alert: como W1 (2025-2026) foi mais vendedora, estratégias SHORT tendem a "
    "parecer infladas em W1; o ranking dá peso especial (65% W2 / 35% W1) à janela oposta "
    "W2_2024_BULL_MIX.",
    "mtf_4h_skipped: as 5 estratégias MTF (S67, S68, S69, S70, S71) foram executadas "
    "normalmente em 1H com `htf_bars=macro_4h` fechado e explicitamente puladas em 4H "
    "por ausência de série HTF superior no cache (evitando look-ahead/auto-referência).",
    "maker_taker_ohlcv: simulação em barras OHLCV não modela fila do livro de ofertas, "
    "execução parcial nem não-preenchimento (non-fill) de ordens limite maker; "
    "stop-loss, trailing e breakeven são sempre executados como taker (0,06% / 3 bps).",
    "4h_mark_aggregation: barras 4H simuladas são agregadas causalmente de 1H (market+mark) "
    "para preservar preço de marca real na checagem de liquidação; o filtro 4H_EMA200_CAUSAL "
    "usa a série 4H do cache com warmup pré-janela de 45 dias.",
    "availability_2024: INITUSDT, HOMEUSDT e SKYAIUSDT inexistem em W2_2024 (zero imputação); "
    "HYPEUSDT possui histórico curto em dez/2024 (304 barras 1H / 76 barras 4H, abaixo do "
    "warmup de EMA200 4H).",
)


def _forbid_http(url: str, params: dict[str, Any]) -> dict[str, Any]:
    raise RuntimeError(f"OFFLINE_CACHE_ONLY: HTTP call forbidden ({url}, {params})")


def _load_short_strategy_ids() -> tuple[str, ...]:
    arms = [a for a in load_all_batch12_arms() if a.side == "SHORT"]
    seen: list[str] = []
    for a in arms:
        if a.strategy_id not in seen:
            seen.append(a.strategy_id)
    if len(seen) != 122:
        raise RuntimeError(f"Expected 122 SHORT templates, got {len(seen)}")
    return tuple(seen)


def get_short_strategies_for_tf(timeframe: Batch21Tf) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Retorna `(avaliáveis, puladas_mtf)` SHORT para o timeframe."""
    all_ids = _load_short_strategy_ids()
    if timeframe == "1H":
        return all_ids, ()
    kept = tuple(s for s in all_ids if s not in _MTF_STRATEGY_IDS)
    skipped = tuple(s for s in all_ids if s in _MTF_STRATEGY_IDS)
    return kept, skipped


def _build_short_filter_masks(
    bars: Sequence[OHLCVBar], macro_4h: Sequence[OHLCVBar]
) -> dict[FilterMode, list[bool]]:
    """Pré-calcula máscaras booleanas 100% causais para filtros SHORT (`close < EMA`)."""
    n = len(bars)
    closes = [b.close for b in bars]
    ema100 = ema(closes, 100)
    local_mask = [math.isfinite(ema100[i]) and closes[i] < ema100[i] for i in range(n)]

    macro_mask = [False] * n
    if macro_4h and n > 0:
        htf_ema = ema([hb.close for hb in macro_4h], 200)
        ema_by_ts = {hb.timestamp_ms: ev for hb, ev in zip(macro_4h, htf_ema, strict=True)}
        aligned = align_htf_to_ltf(bars, macro_4h)
        for i, hb in enumerate(aligned):
            if hb is None:
                continue
            ev = ema_by_ts.get(hb.timestamp_ms, float("nan"))
            if math.isfinite(ev) and hb.close < ev:
                macro_mask[i] = True

    return {
        "4H_EMA200_CAUSAL": macro_mask,
        "LOCAL_EMA100_CAUSAL": local_mask,
    }


def _rank_short_rows_w2_weighted(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Adiciona `weighted_er_w2_65` e ordena dando peso especial à janela oposta W2_2024."""
    for r in rows:
        w1_er = float(r.get("w1_er", 0.0))
        w2_er = float(r.get("w2_er", 0.0))
        r["weighted_er_w2_65"] = round(W2_ER_WEIGHT * w2_er + W1_ER_WEIGHT * w1_er, 4)
    rows.sort(
        key=lambda x: (
            not bool(x.get("passes_phase1_gate", False)),
            not bool(x.get("both_st03_positive", False)),
            -float(x["weighted_er_w2_65"]),
            -float(x.get("min_er", 0.0)),
            -float(x.get("w2_pf", 0.0)),
        )
    )
    return rows


def _eval_worker(
    args: tuple[str, str, str, Batch21Tf, tuple[str, ...], str | None],
) -> tuple[str, str, Batch21Tf, list[dict[str, Any]], int, int, dict[str, int]]:
    """Worker paralelo: avalia um `(window, symbol, timeframe)` SHORT com checkpoint em disco."""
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
                dict(saved.get("bar_counts", {})),
            )

    win = next(w for w in BATCH13_WINDOWS if w.window_id == window_id)
    api = BitgetPublicClient(
        cache=MarketDataCache(Path(cache_dir_str)),
        http_get=_forbid_http,
        request_interval_seconds=0.0,
    )
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    if symbol not in contracts:
        return (
            window_id,
            symbol,
            tf,
            [],
            0,
            0,
            {"bars_1h": 0, "bars_4h_agg": 0, "macro_4h_warmup": 0},
        )

    bars_1h, bars_4h_agg, macro_4h, inc_4h, mis_1h = _load_1h_4h_series(
        api, symbol, win.start_ms, win.end_ms
    )
    bar_counts = {
        "bars_1h": len(bars_1h),
        "bars_4h_agg": len(bars_4h_agg),
        "macro_4h_warmup": len(macro_4h),
    }
    bars = bars_1h if tf == "1H" else bars_4h_agg
    if len(bars) < 50:
        if ckpt_path is not None:
            ckpt_path.parent.mkdir(parents=True, exist_ok=True)
            ckpt_path.write_text(
                json.dumps(
                    {
                        "rows": [],
                        "inc_4h": inc_4h,
                        "mis_1h": mis_1h,
                        "bar_counts": bar_counts,
                    }
                ),
                encoding="utf-8",
            )
        return window_id, symbol, tf, [], inc_4h, mis_1h, bar_counts

    ct = contracts[symbol]
    atr14 = _compute_atr_filled(bars, ct.tick_size, 14)
    masks = _build_short_filter_masks(bars, macro_4h)

    stop_cfg = StopModelConfig(mode="atr", atr_multiplier=2.0)
    exit_stub = ExitManagementConfig(target_r_multiple=2.0, allow_signal_exit=False)
    out_rows: list[dict[str, Any]] = []

    for sid in strategy_ids:
        raw_e, _ = generate_strategy_signals(
            strategy_id=sid,
            bars=bars,
            side_mode="SHORT",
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
            json.dumps(
                {
                    "rows": out_rows,
                    "inc_4h": inc_4h,
                    "mis_1h": mis_1h,
                    "bar_counts": bar_counts,
                }
            ),
            encoding="utf-8",
        )
    return window_id, symbol, tf, out_rows, inc_4h, mis_1h, bar_counts


def _compute_pure_short_baselines(
    api: BitgetPublicClient,
    contracts: dict[str, ContractSpec],
    p50: Any,
    p20: Any,
) -> tuple[list[dict[str, Any]], dict[tuple[str, str, str, str], dict[str, Any]]]:
    """Simula os baselines puros SHORT (`C51_SHORT_3_5R | 30m` e `C43_SHORT_2R | 2H`)."""
    exit_map = {e.mode_id: e for e in BATCH12_EXIT_MODES}
    baseline_specs = (
        ("C51_SHORT_3_5R", "30m", "C51", "fixed_3_5r", "4H_EMA200_CAUSAL"),
        ("C43_SHORT_2R", "2H", "C43", "fixed_2_0r", "4H_EMA200_CAUSAL"),
    )
    rows: list[dict[str, Any]] = []
    lookup: dict[tuple[str, str, str, str], dict[str, Any]] = {}

    for win in BATCH13_WINDOWS:
        assets_tf: dict[str, dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]]] = {
            "30m": {},
            "2H": {},
        }
        macro_map: dict[str, tuple[OHLCVBar, ...]] = {}
        atr_tf: dict[str, dict[str, list[float]]] = {"30m": {}, "2H": {}}
        qvol_tf: dict[str, dict[str, list[float]]] = {"30m": {}, "2H": {}}

        for sym in BATCH12_SYMBOLS:
            if sym not in contracts:
                continue
            ct = contracts[sym]
            start_4h = win.start_ms - 45 * 24 * 3_600_000
            m4h, _ = api.fetch_candles(
                symbol=sym,
                timeframe="4H",
                start_ms=start_4h,
                end_ms=win.end_ms,
                is_mark_price=False,
            )
            macro_map[sym] = m4h

            mkt_30, _ = api.fetch_candles(
                symbol=sym,
                timeframe="30m",
                start_ms=win.start_ms,
                end_ms=win.end_ms,
                is_mark_price=False,
            )
            mark_30, _ = api.fetch_candles(
                symbol=sym,
                timeframe="30m",
                start_ms=win.start_ms,
                end_ms=win.end_ms,
                is_mark_price=True,
            )
            bars_30 = _merge_mark_bars(mkt_30, mark_30)

            mkt_1h, _ = api.fetch_candles(
                symbol=sym,
                timeframe="1H",
                start_ms=win.start_ms,
                end_ms=win.end_ms,
                is_mark_price=False,
            )
            mark_1h, _ = api.fetch_candles(
                symbol=sym,
                timeframe="1H",
                start_ms=win.start_ms,
                end_ms=win.end_ms,
                is_mark_price=True,
            )
            bars_2h, _ = aggregate_1h_to_htf(_merge_mark_bars(mkt_1h, mark_1h), hours=2)

            for tf, bars in (("30m", bars_30), ("2H", bars_2h)):
                if len(bars) < 50:
                    continue
                assets_tf[tf][sym] = (ct, bars)
                atr_tf[tf][sym] = _compute_atr_filled(bars, ct.tick_size, 14)
                pq = [0.0] * (len(bars) + 1)
                for bi, b in enumerate(bars):
                    pq[bi + 1] = pq[bi] + max(0.0, b.volume * b.close)
                qvol_tf[tf][sym] = pq

        for label, tf, sid, ex_id, fmode in baseline_specs:
            filt_by_sym: dict[str, list[EntrySignal]] = {}
            for sym, (_, bars) in assets_tf[tf].items():
                raw_e, _ = generate_strategy_signals(
                    strategy_id=sid,
                    bars=bars,
                    side_mode="SHORT",
                    stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                    exit_config=ExitManagementConfig(
                        target_r_multiple=2.0, allow_signal_exit=False
                    ),
                    htf_bars=macro_map[sym] if sid in _MTF_STRATEGY_IDS else None,
                )
                filt_by_sym[sym] = apply_causal_filter(raw_e, bars, macro_map[sym], fmode)

            for prof in (p50, p20):
                for em in BATCH12_EXEC_MODES:
                    sim = simulate_bidirectional_portfolio(
                        assets_data=assets_tf[tf],
                        signals_by_sym=filt_by_sym,
                        atr_by_sym=atr_tf[tf],
                        qvol_by_sym=qvol_tf[tf],
                        exit_mode=exit_map[ex_id],
                        timeframe=tf,
                        profile=prof,
                        exec_mode=em,
                        tie_breaker="volume_24h",
                    )
                    tot = next(x for x in sim["rows"] if x["side_slice"] == "TOTAL")
                    cap = prof.capital_usdt
                    rec = {
                        "baseline_id": label,
                        "window_id": win.window_id,
                        "symbols_count": len(assets_tf[tf]),
                        "timeframe": tf,
                        "strategy_id": sid,
                        "exit_mode": ex_id,
                        "filter_mode": fmode,
                        "exec_mode": em,
                        "profile_id": prof.id,
                        "trades_closed": tot["trades_closed"],
                        "insufficient_evidence": tot["insufficient_evidence"],
                        "win_rate_pct": tot["win_rate_pct"],
                        "net_return_usdt": tot["net_return_usdt"],
                        "net_return_pct": tot["net_return_pct"],
                        "profit_factor": tot["profit_factor"],
                        "expectancy_r": tot["expectancy_r"],
                        "max_drawdown_pct": tot["max_drawdown_pct"],
                        "liquidations": tot["liquidations"],
                        "stress_001_net_pct": round(
                            100.0 * float(tot["stress_001_net_usdt"]) / cap, 2
                        ),
                        "stress_003_net_pct": round(
                            100.0 * float(tot["stress_003_net_usdt"]) / cap, 2
                        ),
                        "rej_maxP": tot["rej_maxP"],
                        "rej_minQ": tot["rej_minQ"],
                        "rej_minN": tot["rej_minN"],
                        "rej_liqS": tot["rej_liqS"],
                        "rej_noM": tot["rej_noM"],
                    }
                    rows.append(rec)
                    lookup[(label, win.window_id, prof.id, em)] = rec
    return rows, lookup


def _write_readme(
    output_dir: Path,
    manifest: dict[str, Any],
    tt_surv: list[dict[str, Any]],
    mt_surv: list[dict[str, Any]],
    phase2_rows: list[dict[str, Any]],
    baseline_rows: list[dict[str, Any]],
    hype_note: str,
) -> None:
    c = manifest["counts"]
    av = manifest["symbols_available_by_tf_window"]
    lines = [
        "# Lote Empírico 21 — Varredura Sistemática EXCLUSIVA de `SHORT` em `1H` e `4H`",
        "",
        f"- **Fonte de dados:** `{manifest['cache_source']}` — **zero chamadas à API Bitget**.",
        "- **Travas:** `LIVE_TRADING_ENABLED = False`, zero API keys, nenhum holdout novo.",
        f"- **Cobertura:** `1H` ({av['1H'][W1_ID]}/{av['1H'][W2_ID]} moedas, `122` templates) · "
        f"`4H` ({av['4H'][W1_ID]}/{av['4H'][W2_ID]} moedas, `117` não-MTF; puladas: "
        + ", ".join(f"`{s}`" for s in manifest["skipped_mtf_4h"])
        + ").",
        f"- **Disponibilidade 2024 (`HYPEUSDT`):** {hype_note}",
        f"- **Fase 1:** `{c['phase1_configs_evaluated']}` configs "
        f"(`{c['phase1_per_symbol_rows']}` linhas por moeda/TF).",
        "- **Sobreviventes do gate (`net > 0`, `n >= 30`, `>= 55%` moedas pos. em W1 e W2):** "
        f"**`{c['phase1_survivors_taker_taker']}` em `taker_taker`** · "
        f"`{c['phase1_survivors_maker_taker']}` em `maker_taker`.",
        "- **Alerta W2_2024 (peso 65% W2 / 35% W1):** como W1 (2025-2026) foi mais vendedora, "
        "o ranking prioriza sobrevivência e expectativa na janela oposta `W2_2024_BULL_MIX`.",
        f"- **Fase 2 (carteira 2 slots, 5x, `volume_24h`, prioridade TT):** "
        f"`{c['phase2_candidates_count']}` candidatos únicos, "
        f"`{c['phase2_portfolio_simulations']}` sims, "
        f"`{c['phase2_liquidations']}` liquidações.",
        "",
        "## 1. Sobreviventes Fase 1 — `taker_taker` (Top 15, peso W2 65% / W1 35%)",
        "",
        "| TF | Estrat. | Saída | Filtro | E[R] W2×65% | W1 tr | W1 %pos | W1 PF | W1 E[R] "
        "| W1 St03 | W2 tr | W2 %pos | W2 PF | W2 E[R] | W2 St03 |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    if tt_surv:
        for r in tt_surv[:15]:
            lines.append(
                f"| `{r['timeframe']}` | `{r['strategy_id']}` | `{r['exit_mode']}` "
                f"| `{r['filter_mode']}` | {r['weighted_er_w2_65']:+.4f} "
                f"| {r['w1_trades']} | {r['w1_pct_coins_pos']}% | {r['w1_pf']} "
                f"| {r['w1_er']:+.4f} | {r['w1_st03_usdt']:+.1f} "
                f"| {r['w2_trades']} | {r['w2_pct_coins_pos']}% | {r['w2_pf']} "
                f"| {r['w2_er']:+.4f} | {r['w2_st03_usdt']:+.1f} |"
            )
    else:
        lines.append(
            "| _Nenhum sobrevivente em `taker_taker`._ | — | — | — | — | — | — | — | — | — "
            "| — | — | — | — | — |"
        )

    lines += [
        "",
        "## 2. Sobreviventes Fase 1 — `maker_taker` realista (Top 15, peso W2 65% / W1 35%)",
        "",
        "| TF | Estrat. | Saída | Filtro | E[R] W2×65% | W1 tr | W1 %pos | W1 PF | W1 E[R] "
        "| W1 St03 | W2 tr | W2 %pos | W2 PF | W2 E[R] | W2 St03 |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    if mt_surv:
        for r in mt_surv[:15]:
            lines.append(
                f"| `{r['timeframe']}` | `{r['strategy_id']}` | `{r['exit_mode']}` "
                f"| `{r['filter_mode']}` | {r['weighted_er_w2_65']:+.4f} "
                f"| {r['w1_trades']} | {r['w1_pct_coins_pos']}% | {r['w1_pf']} "
                f"| {r['w1_er']:+.4f} | {r['w1_st03_usdt']:+.1f} "
                f"| {r['w2_trades']} | {r['w2_pct_coins_pos']}% | {r['w2_pf']} "
                f"| {r['w2_er']:+.4f} | {r['w2_st03_usdt']:+.1f} |"
            )
    else:
        lines.append(
            "| _Nenhum sobrevivente em `maker_taker`._ | — | — | — | — | — | — | — | — | — "
            "| — | — | — | — | — |"
        )

    lines += [
        "",
        "## 3. Fase 2 — Carteira Multi-Ativo (`reference_50_5x`, `taker_taker`, sem muleta maker)",
        "",
        "| TF | Estrat. | Saída | Filtro | W1 tr | W1 Ret% | W1 PF | W1 E[R] | W1 DD% "
        "| W1 St03% | W2 tr | W2 Ret% | W2 PF | W2 E[R] | W2 DD% | W2 St03% | Liq |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    by_cfg: dict[tuple[str, str, str, str], dict[str, dict[str, Any]]] = {}
    for r in phase2_rows:
        if r["profile_id"] != "reference_50_5x" or r["exec_mode"] != "taker_taker":
            continue
        k = (r["timeframe"], r["strategy_id"], r["exit_mode"], r["filter_mode"])
        by_cfg.setdefault(k, {})[r["window_id"]] = r

    for (tf, sid, ex_id, fm), wm in sorted(
        by_cfg.items(),
        key=lambda kv: (
            -float(kv[1].get(W2_ID, {}).get("expectancy_r", -999)),
            -float(kv[1].get(W2_ID, {}).get("net_return_pct", -999)),
        ),
    ):
        w1 = wm.get(W1_ID, {})
        w2 = wm.get(W2_ID, {})
        liqs = int(w1.get("liquidations", 0)) + int(w2.get("liquidations", 0))
        lines.append(
            f"| `{tf}` | `{sid}` | `{ex_id}` | `{fm}` "
            f"| {w1.get('trades_closed', 0)} | {w1.get('net_return_pct', 0)}% "
            f"| {w1.get('profit_factor')} | {w1.get('expectancy_r')} "
            f"| {w1.get('max_drawdown_pct')}% | {w1.get('stress_003_net_pct', 0)}% "
            f"| {w2.get('trades_closed', 0)} | {w2.get('net_return_pct', 0)}% "
            f"| {w2.get('profit_factor')} | {w2.get('expectancy_r')} "
            f"| {w2.get('max_drawdown_pct')}% | {w2.get('stress_003_net_pct', 0)}% | {liqs} |"
        )

    lines += [
        "",
        "## 4. Baselines Puros `SHORT` de Referência (`reference_50_5x` e `reference_20_5x`)",
        "",
        "| Baseline | Janela | Perfil | Exec | Trades | WR% | Ret% | PF | E[R] | DD% | St03% |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for b in baseline_rows:
        lines.append(
            f"| `{b['baseline_id']}` | `{b['window_id']}` | `{b['profile_id']}` "
            f"| `{b['exec_mode']}` | {b['trades_closed']} | {b['win_rate_pct']}% "
            f"| {b['net_return_pct']}% | {b['profit_factor']} | {b['expectancy_r']} "
            f"| {b['max_drawdown_pct']}% | {b['stress_003_net_pct']}% |"
        )

    lines += ["", "## 5. Ressalvas", ""]
    for c_txt in BATCH21_CAVEATS:
        lines.append(f"- {c_txt}")
    (output_dir / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_batch21_short_1h_4h_study(
    *,
    cache_dir: Path,
    output_dir: Path,
    max_workers: int | None = None,
    top_k_phase2: int = 12,
    checkpoint_dir: Path | None = None,
    cache_source_label: str = "batch13-shard-0..4 (Run 52400568469)",
) -> dict[str, Any]:
    """Executa Lote 21 offline em `1H` e `4H` (SHORT-only, Fase 1 + Fase 2 TT-first)."""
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

    ids_by_tf: dict[Batch21Tf, tuple[str, ...]] = {}
    skipped_mtf_4h: tuple[str, ...] = ()
    for tf in BATCH21_TIMEFRAMES:
        kept, skipped = get_short_strategies_for_tf(tf)
        ids_by_tf[tf] = kept
        if tf == "4H":
            skipped_mtf_4h = skipped

    ckpt_str = str(checkpoint_dir) if checkpoint_dir else None
    tasks: list[tuple[str, str, str, Batch21Tf, tuple[str, ...], str | None]] = [
        (str(cache_dir), win.window_id, sym, tf, ids_by_tf[tf], ckpt_str)
        for tf in BATCH21_TIMEFRAMES
        for win in BATCH13_WINDOWS
        for sym in BATCH12_SYMBOLS
        if sym in contracts
    ]

    workers = max_workers or min(4, os.cpu_count() or 1)
    print(
        f"[Lote 21 Fase 1] tasks={len(tasks)} workers={workers} "
        f"1H={len(ids_by_tf['1H'])} 4H={len(ids_by_tf['4H'])} (skip={list(skipped_mtf_4h)})",
        flush=True,
    )
    per_symbol_rows: list[dict[str, Any]] = []
    avail_rows: list[dict[str, Any]] = []
    avail_syms: dict[str, dict[str, set[str]]] = {
        tf: {w.window_id: set() for w in BATCH13_WINDOWS} for tf in BATCH21_TIMEFRAMES
    }
    agg_4h_inc = 0
    agg_1h_mis = 0
    done = 0

    def _consume(
        wid: str,
        sym: str,
        tf: Batch21Tf,
        chunk: list[dict[str, Any]],
        inc: int,
        mis: int,
        bar_counts: dict[str, int],
    ) -> None:
        nonlocal done, agg_4h_inc, agg_1h_mis
        done += 1
        has_bars = bar_counts.get("bars_1h" if tf == "1H" else "bars_4h_agg", 0) >= 50
        if has_bars:
            avail_syms[tf][wid].add(sym)
        if tf == "4H":
            agg_4h_inc += inc
            agg_1h_mis += mis
        avail_rows.append(
            {
                "window_id": wid,
                "timeframe": tf,
                "symbol": sym,
                "bars_1h": bar_counts.get("bars_1h", 0),
                "bars_4h_agg": bar_counts.get("bars_4h_agg", 0),
                "macro_4h_warmup": bar_counts.get("macro_4h_warmup", 0),
                "evaluated": has_bars,
                "phase1_rows": len(chunk),
            }
        )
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
        for tf in BATCH21_TIMEFRAMES
    }
    hype_4h = next(
        (r for r in avail_rows if r["window_id"] == W2_ID and r["timeframe"] == "4H"
         and r["symbol"] == "HYPEUSDT"),
        None,
    )
    hype_note = (
        f"bars_1h={hype_4h['bars_1h']}, bars_4h_agg={hype_4h['bars_4h_agg']}, "
        f"macro_4h_warmup={hype_4h['macro_4h_warmup']}, evaluated={hype_4h['evaluated']} "
        "(curta demais para warmup EMA200 4H)."
        if hype_4h
        else "ausente no cache de W2_2024."
    )

    all_summary: list[dict[str, Any]] = []
    all_survivors: list[dict[str, Any]] = []
    for tf in BATCH21_TIMEFRAMES:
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

    _rank_short_rows_w2_weighted(all_summary)
    _rank_short_rows_w2_weighted(all_survivors)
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
        f"[Lote 21 Fase 2] avail={avail_counts_tf} tt_surv={len(tt_surv)} "
        f"mt_surv={len(mt_surv)} selected={len(selected)}",
        flush=True,
    )

    baseline_rows, baseline_lookup = _compute_pure_short_baselines(api, contracts, p50, p20)

    phase2_rows: list[dict[str, Any]] = []
    for win in BATCH13_WINDOWS:
        assets_tf: dict[Batch21Tf, dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]]] = {
            "1H": {},
            "4H": {},
        }
        macro_map: dict[str, tuple[OHLCVBar, ...]] = {}
        atr_tf: dict[Batch21Tf, dict[str, list[float]]] = {"1H": {}, "4H": {}}
        qvol_tf: dict[Batch21Tf, dict[str, list[float]]] = {"1H": {}, "4H": {}}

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

        raw_cache: dict[tuple[Batch21Tf, str], dict[str, list[EntrySignal]]] = {}
        for tf, sid, ex_id, fmode, origin in selected:
            ck = (tf, sid)
            if ck not in raw_cache:
                d: dict[str, list[EntrySignal]] = {}
                for sym, (_, bars) in assets_tf[tf].items():
                    re_e, _ = generate_strategy_signals(
                        strategy_id=sid,
                        bars=bars,
                        side_mode="SHORT",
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
                    c51 = baseline_lookup.get(("C51_SHORT_3_5R", win.window_id, prof.id, em))
                    c43 = baseline_lookup.get(("C43_SHORT_2R", win.window_id, prof.id, em))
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
                            "delta_ret_pct_vs_c51_30m": (
                                round(
                                    float(tot_row["net_return_pct"]) - float(c51["net_return_pct"]),
                                    2,
                                )
                                if c51
                                else None
                            ),
                            "delta_er_vs_c51_30m": (
                                round(
                                    float(tot_row["expectancy_r"]) - float(c51["expectancy_r"]),
                                    4,
                                )
                                if c51
                                else None
                            ),
                            "delta_ret_pct_vs_c43_2h": (
                                round(
                                    float(tot_row["net_return_pct"]) - float(c43["net_return_pct"]),
                                    2,
                                )
                                if c43
                                else None
                            ),
                            "delta_er_vs_c43_2h": (
                                round(
                                    float(tot_row["expectancy_r"]) - float(c43["expectancy_r"]),
                                    4,
                                )
                                if c43
                                else None
                            ),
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
    avail_rows.sort(key=lambda r: (r["timeframe"], r["window_id"], r["symbol"]))
    write_csv(output_dir / "skipped_mtf_4h.csv", skipped_rows)
    write_csv(output_dir / "availability_by_tf_window.csv", avail_rows)
    write_csv(output_dir / "phase1_summary.csv", all_summary)
    write_csv(output_dir / "phase1_survivors.csv", all_survivors)
    write_csv(output_dir / "phase1_survivors_taker_taker.csv", tt_surv)
    write_csv(output_dir / "phase1_survivors_maker_taker.csv", mt_surv)
    write_csv(output_dir / "phase2_baselines.csv", baseline_rows)
    write_csv(output_dir / "phase2_portfolio_results.csv", phase2_rows)
    (output_dir / "phase2_portfolio_results.json").write_text(
        json.dumps(phase2_rows, indent=2), encoding="utf-8"
    )

    manifest = {
        "batch": "lote_empirico_21_short_1h_4h_offline",
        "git_commit_sha": resolve_git_commit_sha(),
        "generated_at_utc": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "bitget_api_calls": 0,
        "cache_source": cache_source_label,
        "holdout_unlocked": False,
        "timeframes": list(BATCH21_TIMEFRAMES),
        "side_mode": "SHORT",
        "ranking_weights": {
            "W2_2024_BULL_MIX": W2_ER_WEIGHT,
            "W1_2025_2026_BEAR_MIX": W1_ER_WEIGHT,
        },
        "skipped_mtf_4h": list(skipped_mtf_4h),
        "hype_2024_4h_note": hype_note,
        "agg_4h_discarded_incomplete_windows": agg_4h_inc,
        "agg_1h_misaligned_bars": agg_1h_mis,
        "symbols_available_by_tf_window": avail_counts_tf,
        "filters": list(BATCH16_FILTERS),
        "exit_modes": [e.mode_id for e in BATCH12_EXIT_MODES],
        "exec_modes": list(BATCH12_EXEC_MODES),
        "phase2_selected": [list(k) for k in selected],
        "caveats": list(BATCH21_CAVEATS),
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
    _write_readme(output_dir, manifest, tt_surv, mt_surv, phase2_rows, baseline_rows, hype_note)
    return manifest
