"""Sonda pública de seleção de altcoins menores/médias e voláteis (Lote Empírico 3).

Somente endpoints públicos read-only da Bitget (zero API keys; LIVE_TRADING_ENABLED = False).
Avalia liquidez 24h, volatilidade real 30d (ATR14% e range diário), regras de contrato
(min_qty, min_notional, lot_size, tick_size, taxas) e profundidade histórica (12m e 24m)
com transparência explícita sobre listagens recentes / survivorship bias.
"""

from __future__ import annotations

import csv
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.data import BitgetPublicClient
from bitget_lab.data.bitget_client import parse_contract_spec
from bitget_lab.indicators import atr
from bitget_lab.metrics import resolve_git_commit_sha

TICKERS_ENDPOINT = "/api/v2/mix/market/tickers"
CONTRACTS_ENDPOINT = "/api/v2/mix/market/contracts"
DAY_MS = 86_400_000
ONE_H_MS = 3_600_000

EXCLUDED_SYMBOLS: frozenset[str] = frozenset(
    {
        "BTCUSDT",
        "ETHUSDT",
        "SOLUSDT",
        # Stablecoins / FX / commodities / índices não-altcoin
        "USDCUSDT",
        "USDEUSDT",
        "FDUSDUSDT",
        "TUSDUSDT",
        "DAIUSDT",
        "EURUSDT",
        "XAUUSDT",
        "XAUTUSDT",
        "PAXGUSDT",
    }
)


@dataclass(frozen=True)
class AltcoinProbeSettings:
    """Parâmetros objetivos da sonda de seleção de altcoins para o Lote 3."""

    now_ms: int
    min_volume_24h_usdt: float = 5_000_000.0
    max_volume_24h_usdt: float = 500_000_000.0
    max_effective_min_notional_usdt: float = 10.0
    preselect_top_k: int = 30
    target_selection_count: int = 10
    output_dir: str = "reports/lote_empirico_3_probe"


def _iso(ms: int | None) -> str | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True, default=str), encoding="utf-8")


def _write_csv(path: Path, rows: Sequence[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fields: list[str] = []
    for r in rows:
        for k in r:
            if k not in fields:
                fields.append(k)
    with path.open("w", encoding="utf-8", newline="") as fp:
        w = csv.DictWriter(fp, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        x = float(val)
        return x if math.isfinite(x) else default
    except (TypeError, ValueError):
        return default


def run_altcoin_universe_probe(
    settings: AltcoinProbeSettings,
    *,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Executa a sonda pública nos contratos USDT-FUTURES ativos e seleciona 8–10 altcoins."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("Live trading is permanently disabled.")

    out = Path(settings.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    client = client or BitgetPublicClient(request_interval_seconds=0.12)

    raw_contracts = client._get_with_retry(CONTRACTS_ENDPOINT, {"productType": client.product_type})
    raw_tickers = client._get_with_retry(TICKERS_ENDPOINT, {"productType": client.product_type})

    contracts_by_sym: dict[str, dict[str, Any]] = {}
    for row in raw_contracts or []:
        sym = str(row.get("symbol", "")).upper()
        status = str(row.get("symbolStatus", "normal")).lower()
        if sym and status in ("normal", "listed", ""):
            contracts_by_sym[sym] = row

    # Pré-filtragem por liquidez e exclusão de BTC/ETH/SOL e não-altcoins
    liquid_pool: list[dict[str, Any]] = []
    for t in raw_tickers or []:
        sym = str(t.get("symbol", "")).upper()
        if not sym.endswith("USDT") or sym in EXCLUDED_SYMBOLS:
            continue
        if sym not in contracts_by_sym:
            continue
        last_px = _safe_float(t.get("lastPr"))
        vol_usdt = _safe_float(t.get("usdtVolume"))
        hi24 = _safe_float(t.get("high24h"))
        lo24 = _safe_float(t.get("low24h"))
        if last_px <= 0.0:
            continue
        if not (settings.min_volume_24h_usdt <= vol_usdt <= settings.max_volume_24h_usdt):
            continue
        range_24h_pct = ((hi24 - lo24) / last_px * 100.0) if hi24 >= lo24 > 0.0 else 0.0
        liquid_pool.append(
            {
                "symbol": sym,
                "last_price": last_px,
                "volume_24h_usdt": vol_usdt,
                "range_24h_pct": range_24h_pct,
            }
        )

    # Ordena por range 24h descendente para aprofundar a sonda nos top K mais voláteis
    liquid_pool.sort(key=lambda x: (-x["range_24h_pct"], -x["volume_24h_usdt"]))
    preselected = liquid_pool[: settings.preselect_top_k]

    cp_24m = int(datetime(2025, 1, 1, tzinfo=UTC).timestamp() * 1000)
    cp_12m = int(datetime(2026, 1, 1, tzinfo=UTC).timestamp() * 1000)
    d1_start = settings.now_ms - 35 * DAY_MS

    evaluated: list[dict[str, Any]] = []
    recent_listings_count = 0

    for item in preselected:
        sym = item["symbol"]
        spec = parse_contract_spec(contracts_by_sym[sym])
        last_px = item["last_price"]
        eff_min_notional = max(spec.min_notional_usdt, spec.min_qty * last_px)

        # 1. Volatilidade real 30d (candles 1D)
        d1_bars, _ = client.fetch_candles(
            symbol=sym,
            timeframe="1D",
            start_ms=d1_start,
            end_ms=settings.now_ms,
            use_cache=False,
        )
        atr14_pct = 0.0
        avg_range_30d_pct = 0.0
        if len(d1_bars) >= 15:
            highs = [b.high for b in d1_bars]
            lows = [b.low for b in d1_bars]
            closes = [b.close for b in d1_bars]
            atr_vals = atr(highs, lows, closes, 14)
            valid_atr = [v for v in atr_vals if math.isfinite(v)]
            if valid_atr and closes[-1] > 0.0:
                atr14_pct = (valid_atr[-1] / closes[-1]) * 100.0
            recent_30 = d1_bars[-30:]
            avg_range_30d_pct = sum(
                ((b.high - b.low) / b.close * 100.0) for b in recent_30 if b.close > 0.0
            ) / len(recent_30)

        # 2. Profundidade histórica real (24m: 2025-01-01 e 12m: 2026-01-01 em 1H)
        h24, _ = client.fetch_candles(
            symbol=sym,
            timeframe="1H",
            start_ms=cp_24m,
            end_ms=cp_24m + 6 * ONE_H_MS,
            use_cache=False,
        )
        h12, _ = client.fetch_candles(
            symbol=sym,
            timeframe="1H",
            start_ms=cp_12m,
            end_ms=cp_12m + 6 * ONE_H_MS,
            use_cache=False,
        )
        has_24m = len(h24) > 0
        has_12m = len(h12) > 0
        if not has_12m:
            recent_listings_count += 1
            history_tier = "RECENT_LT_12M"
        elif has_24m:
            history_tier = "FULL_24M_PLUS"
        else:
            history_tier = "PARTIAL_12M_TO_24M"

        evaluated.append(
            {
                "symbol": sym,
                "last_price": round(last_px, 6),
                "volume_24h_usdt": round(item["volume_24h_usdt"], 2),
                "range_24h_pct": round(item["range_24h_pct"], 3),
                "atr14_1d_pct": round(atr14_pct, 3),
                "avg_daily_range_30d_pct": round(avg_range_30d_pct, 3),
                "has_24m_history_2025_01": has_24m,
                "has_12m_history_2026_01": has_12m,
                "history_tier": history_tier,
                "tick_size": spec.tick_size,
                "lot_size": spec.lot_size,
                "min_qty": spec.min_qty,
                "min_notional_usdt": spec.min_notional_usdt,
                "effective_min_notional_usdt": round(eff_min_notional, 4),
                "max_leverage": spec.max_leverage,
                "maker_fee_rate": spec.maker_fee_rate,
                "taker_fee_rate": spec.taker_fee_rate,
                "small_bankroll_friendly": eff_min_notional
                <= settings.max_effective_min_notional_usdt,
            }
        )

    # Seleção objetiva: prioriza 24m+ -> 12m+, small_bankroll_friendly, maior ATR14% 30d
    eligible_24m = [
        r
        for r in evaluated
        if r["has_24m_history_2025_01"] and r["small_bankroll_friendly"] and r["atr14_1d_pct"] > 0
    ]
    eligible_12m_only = [
        r
        for r in evaluated
        if (not r["has_24m_history_2025_01"])
        and r["has_12m_history_2026_01"]
        and r["small_bankroll_friendly"]
        and r["atr14_1d_pct"] > 0
    ]
    eligible_24m.sort(key=lambda r: (-r["atr14_1d_pct"], -r["avg_daily_range_30d_pct"]))
    eligible_12m_only.sort(key=lambda r: (-r["atr14_1d_pct"], -r["avg_daily_range_30d_pct"]))

    selected = (eligible_24m + eligible_12m_only)[: settings.target_selection_count]
    selected_syms = {r["symbol"] for r in selected}
    for r in evaluated:
        r["selected_for_batch3"] = r["symbol"] in selected_syms

    evaluated.sort(
        key=lambda r: (
            not r["selected_for_batch3"],
            not r["has_24m_history_2025_01"],
            -r["atr14_1d_pct"],
        )
    )

    _write_csv(out / "altcoins_probe_all_top30.csv", evaluated)
    _write_csv(out / "altcoins_selected_batch3.csv", selected)
    _write_json(out / "altcoins_selected_batch3.json", selected)

    summary = {
        "git_commit_sha": resolve_git_commit_sha(),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "probe_timestamp_utc": _iso(settings.now_ms),
        "total_active_usdt_contracts": len(contracts_by_sym),
        "liquid_mid_small_pool_count": len(liquid_pool),
        "deep_probed_top_k": len(evaluated),
        "excluded_recent_listings_lt_12m_in_top_k": recent_listings_count,
        "eligible_24m_plus_count": len(eligible_24m),
        "eligible_12m_to_24m_count": len(eligible_12m_only),
        "selected_count": len(selected),
        "selected_symbols": [r["symbol"] for r in selected],
        "survivorship_bias_note": (
            "Apenas contratos atualmente ativos na Bitget foram consultados; ativos deslistados "
            "em 2025-2026 não aparecem na listagem pública atual (survivorship bias estrutural). "
            f"Entre os top {len(evaluated)} voláteis líquidos, {recent_listings_count} tinham "
            "menos de 12 meses de histórico e foram excluídos da seleção principal."
        ),
    }
    _write_json(out / "probe_summary.json", summary)
    return summary
