"""Sonda completa de universo elegível USDT-FUTURES da Bitget (Lote Empírico 4).

Somente endpoints públicos read-only (zero API keys; LIVE_TRADING_ENABLED = False).
Aplica filtros objetivos de operabilidade em TODOS os contratos ativos (~927) e registra o funil
exato de descarte por critério, sem limitar arbitrariamente a 25-30 pares.
"""

from __future__ import annotations

import csv
import json
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.data import BitgetPublicClient
from bitget_lab.data.bitget_client import parse_contract_spec
from bitget_lab.metrics import resolve_git_commit_sha

CONTRACTS_ENDPOINT = "/api/v2/mix/market/contracts"
TICKERS_ENDPOINT = "/api/v2/mix/market/tickers"
ONE_H_MS = 3_600_000

# Stablecoins, FX, commodities, índices e sintéticos/ações tokenizadas conhecidos
NON_CRYPTO_OR_STABLE_BASES: frozenset[str] = frozenset(
    {
        "USDC",
        "USDE",
        "FDUSD",
        "TUSD",
        "DAI",
        "PYUSD",
        "USDD",
        "USDT",
        "USD1",
        "USDP",
        "GUSD",
        "RLUSD",
        "EUR",
        "EURC",
        "EURT",
        "GBP",
        "JPY",
        "AUD",
        "CAD",
        "CHF",
        "XAU",
        "XAUT",
        "PAXG",
        "XAG",
        "WTI",
        "BRENT",
        "SPX500",
        "NAS100",
        "NDX",
        "DJI",
        "NVDA",
        "TSLA",
        "AAPL",
        "MSFT",
        "AMZN",
        "GOOG",
        "GOOGL",
        "META",
        "COIN",
        "MSTR",
        "NFLX",
        "AMD",
        "INTC",
        "PLTR",
        "HOOD",
        "SPY",
        "QQQ",
        "CRCL",
    }
)

SCALE_PREFIX_RE = re.compile(r"^(1000000|100000|10000|1000)(.+)$")


@dataclass(frozen=True)
class UniverseProbeSettings:
    """Critérios objetivos de operabilidade para o funil do universo inteiro."""

    now_ms: int
    min_volume_24h_usdt: float = 1_000_000.0
    max_effective_min_notional_usdt: float = 5.0
    history_18m_utc: str = "2025-07-01"
    history_12m_utc: str = "2026-01-01"
    output_dir: str = "reports/lote_empirico_4_probe"


def _iso(ms: int | None) -> str | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _date_ms(date_str: str) -> int:
    return int(datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=UTC).timestamp() * 1000)


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        x = float(val)
        return x if math.isfinite(x) else default
    except (TypeError, ValueError):
        return default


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


def _classify_exclusion(
    symbol: str, base_coin: str, all_active_bases: set[str], raw_row: dict[str, Any]
) -> str | None:
    """Retorna motivo objetivo de exclusão (stablecoin/sintético/duplicata) ou None."""
    base = base_coin.upper()
    sym = symbol.upper()
    if not sym.endswith("USDT"):
        return "NON_USDT_QUOTE"
    # Contratos com sufixo de ação/índice/entrega ou não-perpétuo
    sym_type = str(raw_row.get("symbolType", "perpetual")).lower()
    if sym_type not in ("perpetual", ""):
        return "NON_PERPETUAL"
    if (
        base in NON_CRYPTO_OR_STABLE_BASES
        or sym.endswith("XUSDT")
        and base[:-1] in NON_CRYPTO_OR_STABLE_BASES
    ):
        return "STABLECOIN_FX_COMMODITY_OR_STOCK"
    # Detecta duplicata de escala (ex.: 1000PEPEUSDT quando PEPEUSDT já existe ativo)
    m = SCALE_PREFIX_RE.match(base)
    if m and m.group(2) in all_active_bases:
        return "SCALED_DUPLICATE_OF_BASE"
    return None


def run_full_universe_probe(
    settings: UniverseProbeSettings,
    *,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Executa funil objetivo em TODOS os contratos USDT-FUTURES ativos da Bitget."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("Live trading is permanently disabled.")

    out = Path(settings.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    client = client or BitgetPublicClient(request_interval_seconds=0.10)

    raw_contracts = client._get_with_retry(CONTRACTS_ENDPOINT, {"productType": client.product_type})
    raw_tickers = client._get_with_retry(TICKERS_ENDPOINT, {"productType": client.product_type})
    tickers_by_sym = {
        str(t.get("symbol", "")).upper(): t for t in (raw_tickers or []) if t.get("symbol")
    }

    total_contracts = len(raw_contracts or [])
    active_rows: list[dict[str, Any]] = []
    dropped_inactive = 0

    for row in raw_contracts or []:
        status = str(row.get("symbolStatus", "normal")).lower()
        sym = str(row.get("symbol", "")).upper()
        if sym and status in ("normal", "listed", ""):
            active_rows.append(row)
        else:
            dropped_inactive += 1

    all_active_bases = {
        str(r.get("baseCoin", str(r["symbol"]).removesuffix("USDT"))).upper() for r in active_rows
    }

    # Passo 2: excluir stablecoins, sintéticos, não-perpétuos e duplicatas 1000X
    step2_passed: list[dict[str, Any]] = []
    dropped_step2: dict[str, int] = {}
    for row in active_rows:
        sym = str(row["symbol"]).upper()
        base = str(row.get("baseCoin", sym.removesuffix("USDT"))).upper()
        reason = _classify_exclusion(sym, base, all_active_bases, row)
        if reason is not None:
            dropped_step2[reason] = dropped_step2.get(reason, 0) + 1
            continue
        step2_passed.append(row)

    # Passo 3: liquidez mínima 24h (>= min_volume_24h_usdt)
    step3_passed: list[tuple[dict[str, Any], float, float]] = []
    dropped_low_volume = 0
    dropped_no_ticker = 0
    for row in step2_passed:
        sym = str(row["symbol"]).upper()
        tk = tickers_by_sym.get(sym)
        if tk is None:
            dropped_no_ticker += 1
            continue
        last_px = _safe_float(tk.get("lastPr"))
        vol_usdt = _safe_float(tk.get("usdtVolume"))
        if last_px <= 0.0 or vol_usdt < settings.min_volume_24h_usdt:
            dropped_low_volume += 1
            continue
        step3_passed.append((row, last_px, vol_usdt))

    # Passo 4: operabilidade em banca pequena (effective_min_notional <= 5.0 USDT)
    step4_passed: list[tuple[dict[str, Any], Any, float, float, float]] = []
    dropped_min_notional = 0
    for row, last_px, vol_usdt in step3_passed:
        spec = parse_contract_spec(row)
        eff_min = max(spec.min_notional_usdt, spec.min_qty * last_px)
        if eff_min > settings.max_effective_min_notional_usdt + 1e-9:
            dropped_min_notional += 1
            continue
        step4_passed.append((row, spec, last_px, vol_usdt, eff_min))

    # Passo 5: verificação real de histórico (18m: 2025-07-01 e 12m: 2026-01-01 em 1H)
    cp_18m = _date_ms(settings.history_18m_utc)
    cp_12m = _date_ms(settings.history_12m_utc)

    evaluated_rows: list[dict[str, Any]] = []
    count_18m = 0
    count_12m = 0
    dropped_lt_12m = 0

    for _row, spec, last_px, vol_usdt, eff_min in step4_passed:
        sym = spec.symbol
        h18, _ = client.fetch_candles(
            symbol=sym,
            timeframe="1H",
            start_ms=cp_18m,
            end_ms=cp_18m + 4 * ONE_H_MS,
            use_cache=False,
        )
        has_18m = len(h18) > 0
        if has_18m:
            has_12m = True
            count_18m += 1
            count_12m += 1
            tier = "GE_18M"
        else:
            h12, _ = client.fetch_candles(
                symbol=sym,
                timeframe="1H",
                start_ms=cp_12m,
                end_ms=cp_12m + 4 * ONE_H_MS,
                use_cache=False,
            )
            has_12m = len(h12) > 0
            if has_12m:
                count_12m += 1
                tier = "12M_TO_18M"
            else:
                dropped_lt_12m += 1
                tier = "LT_12M"

        evaluated_rows.append(
            {
                "symbol": sym,
                "last_price": round(last_px, 8),
                "volume_24h_usdt": round(vol_usdt, 2),
                "effective_min_notional_usdt": round(eff_min, 4),
                "min_qty": spec.min_qty,
                "lot_size": spec.lot_size,
                "tick_size": spec.tick_size,
                "max_leverage": spec.max_leverage,
                "maker_fee_rate": spec.maker_fee_rate,
                "taker_fee_rate": spec.taker_fee_rate,
                "has_18m_history": has_18m,
                "has_12m_history": has_12m,
                "history_tier": tier,
            }
        )

    evaluated_rows.sort(
        key=lambda r: (not r["has_18m_history"], not r["has_12m_history"], -r["volume_24h_usdt"])
    )
    eligible_12m = [r for r in evaluated_rows if r["has_12m_history"]]
    eligible_18m = [r for r in evaluated_rows if r["has_18m_history"]]

    _write_csv(out / "probe_step4_all_checked.csv", evaluated_rows)
    _write_csv(out / "eligible_universe_12m.csv", eligible_12m)
    _write_csv(out / "eligible_universe_18m.csv", eligible_18m)

    # Quebra por patamar de liquidez (1M / 2M / 5M) para decisão transparente
    liquidity_tiers = {}
    for thresh_m in (1, 2, 5, 10):
        t_val = thresh_m * 1_000_000.0
        liquidity_tiers[f"vol_ge_{thresh_m}M"] = {
            "eligible_12m": sum(1 for r in eligible_12m if r["volume_24h_usdt"] >= t_val),
            "eligible_18m": sum(1 for r in eligible_18m if r["volume_24h_usdt"] >= t_val),
        }

    funnel = {
        "git_commit_sha": resolve_git_commit_sha(),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "probe_timestamp_utc": _iso(settings.now_ms),
        "step_0_total_contracts_api": total_contracts,
        "dropped_inactive_or_delisting": dropped_inactive,
        "step_1_active_contracts": len(active_rows),
        "dropped_step2_by_reason": dropped_step2,
        "step_2_clean_crypto_perpetuals": len(step2_passed),
        "dropped_no_ticker": dropped_no_ticker,
        "dropped_volume_24h_lt_1M": dropped_low_volume,
        "step_3_volume_24h_ge_1M": len(step3_passed),
        "dropped_effective_min_notional_gt_5": dropped_min_notional,
        "step_4_operable_min_notional_le_5": len(step4_passed),
        "dropped_history_lt_12m": dropped_lt_12m,
        "step_5_eligible_ge_12m": count_12m,
        "step_5_eligible_ge_18m": count_18m,
        "liquidity_tiers_breakdown": liquidity_tiers,
        "sample_top20_18m_by_volume": [r["symbol"] for r in eligible_18m[:20]],
    }
    _write_json(out / "universe_funnel.json", funnel)
    return funnel
