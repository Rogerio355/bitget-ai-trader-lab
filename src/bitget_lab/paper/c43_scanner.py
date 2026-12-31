"""Scanner multi-ativo em Paper Trading (somente leitura) para C43_SHORT_2R | 2H.

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; zero API keys; zero envio de ordens reais.
- Usa apenas endpoints públicos read-only da Bitget (contratos, tickers, candles 1H/4H e funding).
- Processa estritamente candles FECHADOS (descarta qualquer barra em formação em relação a UTC).
- 2H é agregado exclusivamente a partir de candles 1H fechados em UTC (`aggregate_1h_to_2h`).
- Estratégia congelada do Lote 4: C43_SHORT_2R | 2H com filtro causal 4H_EMA200_CAUSAL e
  desempate causal `tie_breaker = "volume_24h"`.
- Mantém 3 perfis independentes de observação (máx. 2 posições simultâneas na carteira inteira):
  * `reference_50_5x`      (US$ 50, 5x, risco 2% / trade, 4% aberto)
  * `reference_20_5x`      (US$ 20, 5x, risco 2% / trade, 4% aberto)
  * `reference_50_5x_1pct` (US$ 50, 5x, risco 1% / trade, 2% aberto — guarda de cauda Monte Carlo)
- Persistência determinística de estado em JSON com verificação SHA-256 e log de reconciliação
  (last price, mark price e funding real).
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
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
from bitget_lab.research.batch4_market_wide import (
    BATCH4_FIXED_STRATEGIES,
    FixedStrategyArm,
    _generate_filtered_signals,
)
from bitget_lab.research.batch4_universe_probe import (
    CONTRACTS_ENDPOINT,
    TICKERS_ENDPOINT,
    _classify_exclusion,
    _safe_float,
)
from bitget_lab.research.batch6_new_templates import BATCH6_STRATEGIES
from bitget_lab.risk import (
    ContractSpec,
    CostModelConfig,
    compute_initial_stop_price,
    compute_r_target_price,
    size_position,
)

TWO_HOURS_MS = 2 * 3_600_000
ONE_HOUR_MS = 3_600_000
FOUR_HOURS_MS = 4 * 3_600_000
C43_ARM: FixedStrategyArm = next(a for a in BATCH4_FIXED_STRATEGIES if a.arm_id == "C43_SHORT_2R")
PAPER_2H_ARMS_BY_ID: dict[str, FixedStrategyArm] = {
    a.arm_id: a
    for a in (*BATCH4_FIXED_STRATEGIES, *BATCH6_STRATEGIES)
    if a.arm_id in ("C43_SHORT_2R", "C09_SHORT_2R", "S43_SHORT_ATR2R")
}


def resolve_paper_arm(arm_id: str) -> FixedStrategyArm:
    """Resolve um braço SHORT homologado para execução em paper trading 2H read-only."""
    if arm_id not in PAPER_2H_ARMS_BY_ID:
        raise ValueError(
            f"Unsupported paper 2H arm_id={arm_id!r}. Allowed: {sorted(PAPER_2H_ARMS_BY_ID)}"
        )
    arm = PAPER_2H_ARMS_BY_ID[arm_id]
    if arm.side_mode != "SHORT":
        raise ValueError(
            f"Paper 2H scanner currently supports SHORT arms only, got {arm.side_mode}"
        )
    return arm


def build_paper_observation_profiles() -> tuple[AccountProfile, ...]:
    """Retorna os 3 perfis independentes de observação em paper trading (máx. 2 posições)."""
    return (
        AccountProfile(
            id="reference_50_5x",
            label="Paper Observação US$ 50 (5x, risco 2%/trade)",
            purpose="realistic_validation",
            is_fictitious_sampling=False,
            capital_usdt=50.0,
            reference_margin_per_position_usdt=10.0,
            indicative_notional_per_position_usdt=50.0,
            initial_leverage=5.0,
            max_simultaneous_positions=2,
            max_risk_per_trade_pct=2.0,
            max_total_open_risk_pct=4.0,
        ),
        AccountProfile(
            id="reference_20_5x",
            label="Paper Observação US$ 20 (5x, risco 2%/trade)",
            purpose="realistic_validation",
            is_fictitious_sampling=False,
            capital_usdt=20.0,
            reference_margin_per_position_usdt=4.0,
            indicative_notional_per_position_usdt=20.0,
            initial_leverage=5.0,
            max_simultaneous_positions=2,
            max_risk_per_trade_pct=2.0,
            max_total_open_risk_pct=4.0,
        ),
        AccountProfile(
            id="reference_50_5x_1pct",
            label="Paper Observação US$ 50 (5x, risco reduzido 1%/trade)",
            purpose="realistic_validation",
            is_fictitious_sampling=False,
            capital_usdt=50.0,
            reference_margin_per_position_usdt=10.0,
            indicative_notional_per_position_usdt=50.0,
            initial_leverage=5.0,
            max_simultaneous_positions=2,
            max_risk_per_trade_pct=1.0,
            max_total_open_risk_pct=2.0,
        ),
    )


@dataclass(frozen=True)
class PaperC43ScannerSettings:
    """Configurações do scanner multi-ativo 2H (padrão C43_SHORT_2R) em paper trading."""

    state_dir: Path = Path("state/paper_c43_short_2h")
    reports_dir: Path = Path("reports/paper_c43_short_2h")
    arm_id: str = "C43_SHORT_2R"
    min_volume_24h_usdt: float = 1_000_000.0
    max_effective_min_notional_usdt: float = 5.0
    lookback_1h_hours: int = 96  # 48 candles 2H fechados (ATR14 + C43/C09 + vol 24h)
    lookback_4h_days: int = 45  # ~270 candles 4H fechados (EMA200 4H causal)
    request_interval_seconds: float = 0.08
    max_symbols_override: int | None = None


def _iso(ms: int | None) -> str:
    if ms is None:
        return ""
    return datetime.fromtimestamp(ms / 1000.0, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _canonical_sha256(payload: dict[str, Any]) -> str:
    clean = {k: v for k, v in payload.items() if k != "state_sha256"}
    blob = json.dumps(clean, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
        "utf-8"
    )
    return hashlib.sha256(blob).hexdigest()


def _initial_profile_state(profile: AccountProfile) -> dict[str, Any]:
    return {
        "profile_id": profile.id,
        "initial_capital_usdt": profile.capital_usdt,
        "cash_usdt": profile.capital_usdt,
        "peak_equity_usdt": profile.capital_usdt,
        "max_drawdown_pct": 0.0,
        "open_positions": [],
        "closed_trades_count": 0,
        "winning_trades_count": 0,
        "net_realized_pnl_usdt": 0.0,
        "total_fees_usdt": 0.0,
        "total_slippage_usdt": 0.0,
        "total_real_funding_usdt": 0.0,
        "real_funding_events_applied": 0,
        "liquidations_count": 0,
        "rejections": {},
        "recent_closed_trades": [],
    }


def load_or_init_scanner_state(
    state_dir: Path,
    profiles: Sequence[AccountProfile],
    strategy_id: str = "C43_SHORT_2R",
) -> dict[str, Any]:
    """Carrega estado determinístico do scanner verificando integridade SHA-256."""
    state_file = state_dir / "scanner_state.json"
    sha_file = state_dir / "scanner_state.sha256"
    if not state_file.exists():
        state: dict[str, Any] = {
            "schema_version": 1,
            "strategy": strategy_id,
            "timeframe": "2H",
            "macro_filter": "4H_EMA200_CAUSAL",
            "tie_breaker": "volume_24h",
            "live_trading_enabled": False,
            "cycles_completed": 0,
            "last_processed_2h_close_ms": None,
            "profiles": {p.id: _initial_profile_state(p) for p in profiles},
        }
        state["state_sha256"] = _canonical_sha256(state)
        return state

    state = json.loads(state_file.read_text(encoding="utf-8"))
    if state.get("live_trading_enabled") is not False:
        raise ValueError("State integrity error: live_trading_enabled must be False.")
    existing_strategy = state.get("strategy")
    if existing_strategy is not None and existing_strategy != strategy_id:
        raise ValueError(
            f"State strategy mismatch: recorded={existing_strategy!r} != expected={strategy_id!r}"
        )
    expected = _canonical_sha256(state)
    recorded = state.get("state_sha256", "")
    if recorded != expected:
        raise ValueError(f"State SHA-256 mismatch: recorded={recorded} != computed={expected}")
    if sha_file.exists():
        disk_sha = sha_file.read_text(encoding="utf-8").strip().split()[0]
        if disk_sha != expected:
            raise ValueError(f"Sidecar SHA-256 mismatch: disk={disk_sha} != computed={expected}")

    # Garante presença de todos os perfis configurados
    for p in profiles:
        state.setdefault("profiles", {}).setdefault(p.id, _initial_profile_state(p))
    return state


def save_scanner_state(state_dir: Path, state: dict[str, Any]) -> str:
    """Persiste estado determinístico em JSON + arquivo sidecar `.sha256`."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    state_dir.mkdir(parents=True, exist_ok=True)
    state["live_trading_enabled"] = False
    digest = _canonical_sha256(state)
    state["state_sha256"] = digest
    state_file = state_dir / "scanner_state.json"
    sha_file = state_dir / "scanner_state.sha256"
    state_file.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    sha_file.write_text(f"{digest}  scanner_state.json\n", encoding="utf-8")
    return digest


def _append_csv(path: Path, rows: Sequence[dict[str, Any]]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    file_exists = path.exists() and path.stat().st_size > 0
    fieldnames = list(rows[0].keys())
    with path.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not file_exists:
            writer.writeheader()
        for row in rows:
            writer.writerow(row)


def discover_eligible_universe(
    client: BitgetPublicClient,
    settings: PaperC43ScannerSettings,
) -> tuple[dict[str, ContractSpec], dict[str, dict[str, Any]], dict[str, int]]:
    """Descobre dinamicamente contratos USDT-FUTURES líquidos e elegíveis (filtros do Lote 4)."""
    raw_contracts = client._get_with_retry(CONTRACTS_ENDPOINT, {"productType": client.product_type})
    raw_tickers = client._get_with_retry(TICKERS_ENDPOINT, {"productType": client.product_type})
    tickers_by_sym = {
        str(t.get("symbol", "")).upper(): t for t in (raw_tickers or []) if t.get("symbol")
    }

    active_rows = [
        r
        for r in (raw_contracts or [])
        if str(r.get("symbol", "")).upper()
        and str(r.get("symbolStatus", "normal")).lower() in ("normal", "listed", "")
    ]
    all_active_bases = {
        str(r.get("baseCoin", str(r["symbol"]).removesuffix("USDT"))).upper() for r in active_rows
    }

    contracts_map: dict[str, ContractSpec] = {}
    step2_passed = 0
    step3_vol_passed = 0

    for row in active_rows:
        sym = str(row["symbol"]).upper()
        base = str(row.get("baseCoin", sym.removesuffix("USDT"))).upper()
        if _classify_exclusion(sym, base, all_active_bases, row) is not None:
            continue
        step2_passed += 1

        tk = tickers_by_sym.get(sym, {})
        vol_usdt = _safe_float(tk.get("usdtVolume"), 0.0)
        last_px = _safe_float(tk.get("lastPr"), 0.0)
        if vol_usdt < settings.min_volume_24h_usdt or last_px <= 0.0:
            continue
        step3_vol_passed += 1

        min_qty = max(1e-9, _safe_float(row.get("minTradeNum"), 0.0))
        min_usdt = max(0.0, _safe_float(row.get("minTradeUSDT"), 0.0))
        eff_min_notional = max(min_usdt, min_qty * last_px)
        if eff_min_notional > settings.max_effective_min_notional_usdt:
            continue

        price_place = int(_safe_float(row.get("pricePlace"), 4))
        price_end_step = max(1.0, _safe_float(row.get("priceEndStep"), 1.0))
        tick_size = max(1e-12, price_end_step * (10.0 ** (-price_place)))
        lot_size = max(1e-12, _safe_float(row.get("sizeMultiplier"), min_qty))
        max_lev = max(1.0, _safe_float(row.get("maxLever"), 20.0))
        maker_fee = _safe_float(row.get("makerFeeRate"), 0.0002)
        taker_fee = _safe_float(row.get("takerFeeRate"), 0.0006)

        contracts_map[sym] = ContractSpec(
            symbol=sym,
            tick_size=tick_size,
            lot_size=lot_size,
            min_qty=min_qty,
            min_notional_usdt=max(min_usdt, 1e-6),
            max_leverage=max_lev,
            maker_fee_rate=maker_fee,
            taker_fee_rate=taker_fee,
        )

    ordered_syms = sorted(contracts_map.keys())
    if settings.max_symbols_override is not None:
        ordered_syms = ordered_syms[: settings.max_symbols_override]
        contracts_map = {s: contracts_map[s] for s in ordered_syms}

    funnel = {
        "total_active_usdt_futures": len(active_rows),
        "clean_crypto_perpetuals": step2_passed,
        "vol_24h_ge_1m": step3_vol_passed,
        "eligible_dynamic_universe": len(contracts_map),
    }
    return contracts_map, tickers_by_sym, funnel


def _filter_strictly_closed(bars: Sequence[OHLCVBar], now_ms: int) -> tuple[OHLCVBar, ...]:
    """Descarta qualquer candle ainda em formação (`close_timestamp_ms > now_ms`)."""
    return tuple(b for b in bars if b.close_timestamp_ms <= now_ms)


def _merge_mark_into_2h(
    mkt_2h: Sequence[OHLCVBar], mark_2h: Sequence[OHLCVBar]
) -> tuple[OHLCVBar, ...]:
    mark_by_ts = {b.timestamp_ms: b for b in mark_2h}
    merged: list[OHLCVBar] = []
    for b in mkt_2h:
        mb = mark_by_ts.get(b.timestamp_ms)
        merged.append(
            OHLCVBar(
                timestamp_ms=b.timestamp_ms,
                close_timestamp_ms=b.close_timestamp_ms,
                open=b.open,
                high=b.high,
                low=b.low,
                close=b.close,
                volume=b.volume,
                mark_open=mb.open if mb else b.open,
                mark_high=mb.high if mb else b.high,
                mark_low=mb.low if mb else b.low,
                mark_close=mb.close if mb else b.close,
            )
        )
    return tuple(merged)


def _write_dashboard_markdown(
    *,
    path: Path,
    now_ms: int,
    last_closed_2h_close_ms: int,
    funnel: dict[str, int],
    state: dict[str, Any],
    latest_signals: Sequence[dict[str, Any]],
    profiles: Sequence[AccountProfile],
    strategy_id: str = "C43_SHORT_2R",
) -> None:
    lines: list[str] = [
        f"# Paper Trading Scanner — `{strategy_id} | 2H` (Read-Only)",
        "",
        f"- **Última atualização (UTC):** `{_iso(now_ms)}`",
        f"- **Último candle 2H fechado avaliado (UTC):** `{_iso(last_closed_2h_close_ms)}`",
        f"- **Ciclos concluídos:** `{state['cycles_completed']}`",
        (
            "- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` "
            "(somente leitura, zero ordens reais)"
        ),
        (
            f"- **Estratégia congelada:** `{strategy_id} | 2H` + "
            "`4H_EMA200_CAUSAL` + `tie_breaker = volume_24h`"
        ),
        (
            f"- **Universo dinâmico:** `{funnel['eligible_dynamic_universe']}` moedas elegíveis "
            f"(de `{funnel['total_active_usdt_futures']}` contratos ativos; "
            f"`vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)"
        ),
        f"- **State SHA-256:** `{state['state_sha256'][:16]}...`",
        "",
        "## Evolução das 3 Bancas Virtuais (Máx. 2 Posições Simultâneas)",
        "",
        (
            "| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades | Win Rate | "
            "Max DD | Posições Abertas | Funding Real | Taxas + Slip | Liq. |"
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
        lines.append(
            f"| `{p.id}` | US\\$ {p.capital_usdt:.2f} | US\\$ {equity:.2f} | "
            f"{ret_pct:+.2f}% | {n_tr} | {wr:.1f}% | {float(ps['max_drawdown_pct']):.2f}% | "
            f"{len(ps['open_positions'])}/{p.max_simultaneous_positions} | "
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
                f"- **`{p.id}`** | `{op['symbol']}` **SHORT** | entrada `{op['entry_price']:.6g}` "
                f"em `{_iso(op['entry_ts'])}` | qty `{op['qty']}` | "
                f"stop `{op['stop_price']:.6g}` | "
                f"alvo `{op['target_price']:.6g}` | liq `{op['liq_price']:.6g}`"
            )
    if not any_open:
        lines.append("- Nenhuma posição aberta neste fechamento 2H.")

    lines.extend(
        ["", f"## Sinais `{strategy_id}` Detectados Neste Candle 2H (Top 10 por `volume_24h`)", ""]
    )
    if latest_signals:
        lines.append(
            "| Rank | Símbolo | Volume 24h (US\\$) | Close 2H | ATR(14) | Last Pr | Mark Pr |"
        )
        lines.append("|---:|---|---:|---:|---:|---:|---:|")
        for idx, s in enumerate(latest_signals[:10], start=1):
            lines.append(
                f"| {idx} | `{s['symbol']}` | {s['volume_24h_usdt']:,.0f} | "
                f"{s['bar_close']:.6g} | {s['atr14']:.6g} | {s['observed_last_px']:.6g} | "
                f"{s['observed_mark_px']:.6g} |"
            )
    else:
        lines.append(
            f"- Nenhum sinal `{strategy_id}` (com `4H_EMA200_CAUSAL`) neste candle 2H fechado."
        )

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_paper_c43_scanner_cycle(
    *,
    settings: PaperC43ScannerSettings,
    now_utc_ms: int | None = None,
    client: BitgetPublicClient | None = None,
    cost_model: CostModelConfig | None = None,
) -> dict[str, Any]:
    """Executa um ciclo barra-a-barra do scanner C43_SHORT_2R | 2H em paper trading."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False (paper trading read-only).")

    arm = resolve_paper_arm(settings.arm_id)
    min_2h_bars = 201 if arm.strategy_id == "S43" else 16
    now_ms = now_utc_ms or int(datetime.now(tz=UTC).timestamp() * 1000)
    last_closed_2h_close_ms = (now_ms // TWO_HOURS_MS) * TWO_HOURS_MS
    profiles = build_paper_observation_profiles()
    costs = cost_model or CostModelConfig()
    slip_bps = costs.slippage_bps + 0.5 * costs.spread_bps

    state = load_or_init_scanner_state(settings.state_dir, profiles, strategy_id=arm.arm_id)
    api = client or BitgetPublicClient(request_interval_seconds=settings.request_interval_seconds)

    contracts_map, tickers_by_sym, funnel = discover_eligible_universe(api, settings)

    # Garante inclusão de símbolos com posições abertas mesmo se volume caiu temporariamente
    open_syms_needed: set[str] = set()
    for p in profiles:
        for op in state["profiles"][p.id]["open_positions"]:
            open_syms_needed.add(str(op["symbol"]).upper())
    all_symbols_to_scan = sorted(set(contracts_map.keys()) | open_syms_needed)

    # Janelas de coleta estritamente fechadas até `last_closed_2h_close_ms`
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
        if len(bars_2h) < min_2h_bars:
            continue

        entries, _ = _generate_filtered_signals(arm, bars_2h, closed_4h_mkt)
        last_idx = len(bars_2h) - 1
        matching = [e for e in entries if e.signal_bar_index == last_idx]
        if not matching:
            continue

        atr14_vals = atr(
            [b.high for b in bars_2h],
            [b.low for b in bars_2h],
            [b.close for b in bars_2h],
            14,
        )
        atr_val = atr14_vals[last_idx]
        if not math.isfinite(atr_val) or atr_val <= 0.0:
            continue

        # Score causal de desempate: volume nocional (USDT) nas últimas 12 barras 2H fechadas (24h)
        vol_24h = sum(max(0.0, b.volume * b.close) for b in bars_2h[-12:])
        tk = tickers_by_sym.get(sym, {})
        triggered_candidates.append(
            {
                "cycle_2h_close_utc": _iso(last_closed_2h_close_ms),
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

    # Ordenação causal por `volume_24h` decrescente (desempate determinístico por símbolo)
    triggered_candidates.sort(key=lambda x: (-float(x["volume_24h_usdt"]), str(x["symbol"])))

    # Idempotência: evita reprocessar o mesmo candle 2H fechado duas vezes
    prev_processed = state.get("last_processed_2h_close_ms")
    already_processed = (
        prev_processed is not None and int(prev_processed) >= last_closed_2h_close_ms
    )

    # Busca funding real da Bitget apenas para símbolos que têm posições abertas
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

                # Aplica funding real da Bitget desde o último timestamp aplicado
                last_f_ts = int(op.get("last_funding_ts_applied", op["entry_ts"]))
                f_delta = 0.0
                f_events_cnt = 0
                ref_px = bar.mark_close or bar.close
                for fev in real_funding_by_sym.get(sym, ()):
                    if last_f_ts < fev.timestamp_ms <= bar.close_timestamp_ms:
                        # SHORT recebe quando funding > 0, paga quando funding < 0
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

            # 2. Avalia novos sinais SHORT ordenados por `volume_24h` causal
            open_syms = {str(op["symbol"]) for op in ps["open_positions"]}
            for cand in triggered_candidates:
                sym = str(cand["symbol"])
                if len(ps["open_positions"]) >= p.max_simultaneous_positions:
                    ps["rejections"]["MAX_POSITIONS_REACHED"] = (
                        int(ps["rejections"].get("MAX_POSITIONS_REACHED", 0)) + 1
                    )
                    continue
                if sym in open_syms:
                    ps["rejections"]["ALREADY_OPEN_SYMBOL"] = (
                        int(ps["rejections"].get("ALREADY_OPEN_SYMBOL", 0)) + 1
                    )
                    continue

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

                obs_last = float(cand["observed_last_px"])
                div_bps = 10_000.0 * abs(raw_entry - obs_last) / obs_last if obs_last > 0.0 else 0.0
                reconciliation_rows.append(
                    {
                        "cycle_2h_close_utc": _iso(last_closed_2h_close_ms),
                        "profile_id": p.id,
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

            # 3. Atualiza Peak Equity e Max Drawdown da carteira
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

    # Persiste estado determinístico com SHA-256
    digest = save_scanner_state(settings.state_dir, state)

    # Exporta logs e dashboard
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
        "strategy": arm.arm_id,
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
                "net_realized_pnl_usdt": state["profiles"][p.id]["net_realized_pnl_usdt"],
                "max_drawdown_pct": state["profiles"][p.id]["max_drawdown_pct"],
                "total_real_funding_usdt": state["profiles"][p.id]["total_real_funding_usdt"],
            }
            for p in profiles
        },
    }
    (settings.reports_dir / "latest_status.json").write_text(
        json.dumps(latest_status, indent=2, sort_keys=True), encoding="utf-8"
    )
    _write_dashboard_markdown(
        path=settings.reports_dir / "DASHBOARD.md",
        now_ms=now_ms,
        last_closed_2h_close_ms=last_closed_2h_close_ms,
        funnel=funnel,
        state=state,
        latest_signals=triggered_candidates,
        profiles=profiles,
        strategy_id=arm.arm_id,
    )
    return latest_status


Paper2HScannerSettings = PaperC43ScannerSettings
run_paper_2h_scanner_cycle = run_paper_c43_scanner_cycle
