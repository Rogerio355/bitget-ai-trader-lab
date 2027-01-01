"""Coletor contínuo read-only de Funding Rate e Open Interest públicos da Bitget.

Armazenamento incremental particionado por mês UTC (`YYYY-MM.csv`), deduplicado por
`(symbol, metric_ts_utc)` e protegido por hash SHA-256 em `manifest.json` / `manifest.sha256`.

Regras invioláveis:
- `LIVE_TRADING_ENABLED = False`; zero API keys; zero ordens reais.
- Apenas endpoints públicos read-only:
  - `/api/v2/mix/market/contracts`
  - `/api/v2/mix/market/tickers`
  - `/api/v2/mix/market/history-fund-rate` (último evento fechado)
  - `/api/v2/mix/market/open-interest` (snapshot atual)
- Zero imputação: campos ausentes/inválidos permanecem vazios (`None` / `""`), nunca `0.0`.
- Totalmente isolado dos 16 scanners de paper trading e das branches `paper-state/*`.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.data.bitget_client import (
    CONTRACTS_ENDPOINT,
    FUNDING_HISTORY_ENDPOINT,
    BitgetPublicClient,
)

TICKERS_ENDPOINT = "/api/v2/mix/market/tickers"
OPEN_INTEREST_ENDPOINT = "/api/v2/mix/market/open-interest"
DATA_SOURCE_TAG = "bitget_real"
DEFAULT_STATE_BRANCH = "data-state/bitget-funding-oi"
DEFAULT_MIN_VOLUME_24H_USDT = 1_000_000.0
DEFAULT_DATA_DIR = Path("data/bitget_funding_oi")

FUNDING_COLUMNS: tuple[str, ...] = (
    "symbol",
    "metric_ts_utc",
    "funding_rate",
    "volume_24h_usdt",
    "mark_price",
    "collected_at_utc",
    "data_source",
)
OI_COLUMNS: tuple[str, ...] = (
    "symbol",
    "metric_ts_utc",
    "open_interest_qty",
    "open_interest_usdt",
    "volume_24h_usdt",
    "mark_price",
    "collected_at_utc",
    "data_source",
)


@dataclass(frozen=True)
class CollectorSettings:
    """Configurações do ciclo de coleta pública read-only."""

    data_dir: Path = DEFAULT_DATA_DIR
    min_volume_24h_usdt: float = DEFAULT_MIN_VOLUME_24H_USDT
    request_interval_seconds: float = 0.15
    max_symbols_override: int | None = None
    funding_page_size: int = 5


def _iso_utc(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000.0, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_optional_float(value: Any, *, positive_only: bool = False) -> float | None:
    if value is None or value == "":
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(parsed):
        return None
    if positive_only and parsed <= 0.0:
        return None
    return parsed


def _parse_optional_ts_ms(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        parsed = int(float(value))
    except (TypeError, ValueError):
        return None
    if parsed <= 0:
        return None
    return parsed


def _fmt_num(value: float | None, precision: int = 10) -> str:
    if value is None:
        return ""
    text = f"{value:.{precision}f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        for chunk in iter(lambda: fp.read(65_536), b""):
            h.update(chunk)
    return h.hexdigest()


def _canonical_manifest_sha256(payload: dict[str, Any]) -> str:
    stripped = {k: v for k, v in payload.items() if k != "manifest_sha256"}
    canonical = json.dumps(stripped, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _load_existing_partition(
    path: Path,
    columns: tuple[str, ...],
) -> dict[tuple[str, str], dict[str, str]]:
    if not path.exists():
        return {}
    rows: dict[tuple[str, str], dict[str, str]] = {}
    with path.open("r", encoding="utf-8", newline="") as fp:
        for row in csv.DictReader(fp):
            sym = str(row.get("symbol", "")).strip().upper()
            ts_utc = str(row.get("metric_ts_utc", "")).strip()
            if not sym or not ts_utc:
                continue
            rows[(sym, ts_utc)] = {col: str(row.get(col, "")) for col in columns}
    return rows


def _write_partition(
    path: Path,
    columns: tuple[str, ...],
    rows: dict[tuple[str, str], dict[str, str]],
) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(rows.values(), key=lambda r: (r["metric_ts_utc"], r["symbol"]))
    with path.open("w", encoding="utf-8", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=list(columns))
        writer.writeheader()
        for row in ordered:
            writer.writerow(row)
    return len(ordered)


def _merge_partition_rows(
    base_dir: Path,
    subdir: str,
    columns: tuple[str, ...],
    new_rows: list[dict[str, str]],
) -> tuple[int, int]:
    """Mescla novas linhas em partições `YYYY-MM.csv` deduplicadas por `(symbol, metric_ts_utc)`.

    Retorna `(new_rows_inserted, total_rows_across_all_partitions)`.
    """
    part_dir = base_dir / subdir
    part_dir.mkdir(parents=True, exist_ok=True)

    grouped: dict[str, list[dict[str, str]]] = {}
    for row in new_rows:
        month_key = row["metric_ts_utc"][:7]
        grouped.setdefault(month_key, []).append(row)

    inserted = 0
    for month_key, batch in sorted(grouped.items()):
        path = part_dir / f"{month_key}.csv"
        existing = _load_existing_partition(path, columns)
        for row in batch:
            key = (row["symbol"], row["metric_ts_utc"])
            if key not in existing:
                existing[key] = row
                inserted += 1
        _write_partition(path, columns, existing)

    total = 0
    for csv_path in sorted(part_dir.glob("*.csv")):
        total += len(_load_existing_partition(csv_path, columns))
    return inserted, total


def _build_files_index(data_dir: Path) -> dict[str, dict[str, Any]]:
    files_info: dict[str, dict[str, Any]] = {}
    for subdir, cols in (("funding", FUNDING_COLUMNS), ("open_interest", OI_COLUMNS)):
        pdir = data_dir / subdir
        if not pdir.exists():
            continue
        for csv_path in sorted(pdir.glob("*.csv")):
            rel = csv_path.relative_to(data_dir).as_posix()
            files_info[rel] = {
                "rows": len(_load_existing_partition(csv_path, cols)),
                "sha256": _sha256_file(csv_path),
            }
    return files_info


def verify_collector_manifest(data_dir: Path) -> bool:
    """Verifica SHA-256 canônico do manifesto, sidecar e de todos os CSVs particionados."""
    manifest_path = data_dir / "manifest.json"
    sha_path = data_dir / "manifest.sha256"
    if not manifest_path.exists() or not sha_path.exists():
        return False

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("live_trading_enabled") is not False:
        return False

    expected = _canonical_manifest_sha256(manifest)
    recorded = str(manifest.get("manifest_sha256", ""))
    sidecar = sha_path.read_text(encoding="utf-8").strip().split()[0]
    if recorded != expected or sidecar != expected:
        return False

    files_meta = manifest.get("files", {})
    if not isinstance(files_meta, dict):
        return False
    for rel_path, meta in files_meta.items():
        fp = data_dir / rel_path
        if not fp.exists():
            return False
        if _sha256_file(fp) != str(meta.get("sha256", "")):
            return False
    return True


def _discover_usdt_perpetuals(
    client: BitgetPublicClient,
    *,
    min_volume_24h_usdt: float,
    max_symbols_override: int | None = None,
) -> tuple[list[tuple[str, float, float | None]], dict[str, int]]:
    """Lista perpétuos USDT-FUTURES ativos com `volume_24h_usdt >= min_volume_24h_usdt`."""
    raw_contracts = client._get_with_retry(CONTRACTS_ENDPOINT, {"productType": client.product_type})
    raw_tickers = client._get_with_retry(TICKERS_ENDPOINT, {"productType": client.product_type})

    tickers_by_sym: dict[str, dict[str, Any]] = {
        str(t.get("symbol", "")).upper(): t for t in (raw_tickers or []) if t.get("symbol")
    }

    active_usdt = 0
    missing_volume = 0
    eligible: list[tuple[str, float, float | None]] = []

    for row in raw_contracts or []:
        sym = str(row.get("symbol", "")).upper()
        if not sym or not sym.endswith("USDT"):
            continue
        status = str(row.get("symbolStatus", "normal")).lower()
        if status not in ("normal", "listed", ""):
            continue
        active_usdt += 1

        tk = tickers_by_sym.get(sym)
        if not isinstance(tk, dict):
            missing_volume += 1
            continue
        vol_24h = _parse_optional_float(tk.get("usdtVolume"))
        if vol_24h is None:
            missing_volume += 1
            continue
        if vol_24h < min_volume_24h_usdt:
            continue
        mark_px = _parse_optional_float(tk.get("markPrice"), positive_only=True)
        eligible.append((sym, vol_24h, mark_px))

    eligible.sort(key=lambda item: (-item[1], item[0]))
    if max_symbols_override is not None:
        eligible = eligible[: max(0, max_symbols_override)]

    funnel = {
        "active_usdt_perpetuals": active_usdt,
        "missing_ticker_volume": missing_volume,
        "eligible_vol_ge_threshold": len(eligible),
    }
    return eligible, funnel


def _fetch_latest_closed_funding(
    client: BitgetPublicClient,
    symbol: str,
    *,
    now_ms: int,
    page_size: int = 5,
) -> tuple[int, float] | None:
    """Retorna `(funding_time_ms, funding_rate)` do último evento fechado (`<= now_ms`)."""
    data = client._get_with_retry(
        FUNDING_HISTORY_ENDPOINT,
        {
            "symbol": symbol,
            "productType": client.product_type,
            "pageSize": str(max(1, page_size)),
        },
    )
    if not isinstance(data, list) or not data:
        return None
    closed: list[tuple[int, float]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        ts_ms = _parse_optional_ts_ms(item.get("fundingTime"))
        rate = _parse_optional_float(item.get("fundingRate"))
        if ts_ms is None or rate is None or ts_ms > now_ms:
            continue
        closed.append((ts_ms, rate))
    if not closed:
        return None
    closed.sort(key=lambda pair: pair[0])
    return closed[-1]


def _fetch_current_open_interest(
    client: BitgetPublicClient,
    symbol: str,
) -> tuple[int, float] | None:
    """Retorna `(ts_ms, open_interest_qty)` do snapshot atual público de OI na Bitget."""
    data = client._get_with_retry(
        OPEN_INTEREST_ENDPOINT,
        {
            "symbol": symbol,
            "productType": client.product_type,
        },
    )
    if not isinstance(data, dict):
        return None
    ts_ms = _parse_optional_ts_ms(data.get("ts"))
    oi_list = data.get("openInterestList")
    if ts_ms is None or not isinstance(oi_list, list) or not oi_list:
        return None
    first = oi_list[0]
    if not isinstance(first, dict):
        return None
    qty = _parse_optional_float(first.get("size"), positive_only=False)
    if qty is None or qty < 0.0:
        return None
    return ts_ms, qty


def collect_bitget_funding_oi_snapshot(
    *,
    settings: CollectorSettings | None = None,
    client: BitgetPublicClient | None = None,
    now_utc_ms: int | None = None,
) -> dict[str, Any]:
    """Executa 1 ciclo incremental read-only de Funding Rate e Open Interest da Bitget."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False (collector is read-only).")

    cfg = settings or CollectorSettings()
    api = client or BitgetPublicClient(request_interval_seconds=cfg.request_interval_seconds)
    now_ms = now_utc_ms if now_utc_ms is not None else int(datetime.now(tz=UTC).timestamp() * 1000)
    collected_utc = _iso_utc(now_ms)

    eligible, funnel = _discover_usdt_perpetuals(
        api,
        min_volume_24h_usdt=cfg.min_volume_24h_usdt,
        max_symbols_override=cfg.max_symbols_override,
    )

    funding_batch: list[dict[str, str]] = []
    oi_batch: list[dict[str, str]] = []
    missing_funding = 0
    missing_oi = 0
    errors_count = 0

    for idx, (sym, vol_24h, mark_px) in enumerate(eligible):
        if idx > 0 and cfg.request_interval_seconds > 0.0:
            api._sleep(cfg.request_interval_seconds)
        try:
            f_res = _fetch_latest_closed_funding(
                api,
                sym,
                now_ms=now_ms,
                page_size=cfg.funding_page_size,
            )
            if f_res is None:
                missing_funding += 1
            else:
                f_ts_ms, f_rate = f_res
                funding_batch.append(
                    {
                        "symbol": sym,
                        "metric_ts_utc": _iso_utc(f_ts_ms),
                        "funding_rate": _fmt_num(f_rate, precision=10),
                        "volume_24h_usdt": _fmt_num(vol_24h, precision=2),
                        "mark_price": _fmt_num(mark_px, precision=8),
                        "collected_at_utc": collected_utc,
                        "data_source": DATA_SOURCE_TAG,
                    }
                )
        except Exception:
            errors_count += 1
            missing_funding += 1

        if cfg.request_interval_seconds > 0.0:
            api._sleep(cfg.request_interval_seconds)
        try:
            oi_res = _fetch_current_open_interest(api, sym)
            if oi_res is None:
                missing_oi += 1
            else:
                oi_ts_ms, oi_qty = oi_res
                oi_usdt = (oi_qty * mark_px) if mark_px is not None else None
                oi_batch.append(
                    {
                        "symbol": sym,
                        "metric_ts_utc": _iso_utc(oi_ts_ms),
                        "open_interest_qty": _fmt_num(oi_qty, precision=8),
                        "open_interest_usdt": _fmt_num(oi_usdt, precision=2),
                        "volume_24h_usdt": _fmt_num(vol_24h, precision=2),
                        "mark_price": _fmt_num(mark_px, precision=8),
                        "collected_at_utc": collected_utc,
                        "data_source": DATA_SOURCE_TAG,
                    }
                )
        except Exception:
            errors_count += 1
            missing_oi += 1

    data_dir = cfg.data_dir
    data_dir.mkdir(parents=True, exist_ok=True)
    funding_new, funding_total = _merge_partition_rows(
        data_dir, "funding", FUNDING_COLUMNS, funding_batch
    )
    oi_new, oi_total = _merge_partition_rows(data_dir, "open_interest", OI_COLUMNS, oi_batch)

    prev_cycles = 0
    manifest_path = data_dir / "manifest.json"
    if manifest_path.exists():
        prev_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        prev_cycles = int(prev_manifest.get("cycles_completed", 0))

    cycles_completed = prev_cycles + 1
    files_index = _build_files_index(data_dir)
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "data_source": DATA_SOURCE_TAG,
        "state_branch": DEFAULT_STATE_BRANCH,
        "live_trading_enabled": False,
        "min_volume_24h_usdt": cfg.min_volume_24h_usdt,
        "last_collected_at_utc": collected_utc,
        "cycles_completed": cycles_completed,
        "funding_total_rows": funding_total,
        "oi_total_rows": oi_total,
        "files": files_index,
    }
    digest = _canonical_manifest_sha256(manifest)
    manifest["manifest_sha256"] = digest
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    (data_dir / "manifest.sha256").write_text(f"{digest}  manifest.json\n", encoding="utf-8")

    status = {
        "collected_at_utc": collected_utc,
        "live_trading_enabled": False,
        "data_source": DATA_SOURCE_TAG,
        "state_branch": DEFAULT_STATE_BRANCH,
        "min_volume_24h_usdt": cfg.min_volume_24h_usdt,
        "universe_funnel": funnel,
        "funding_new_rows": funding_new,
        "funding_total_rows": funding_total,
        "oi_new_rows": oi_new,
        "oi_total_rows": oi_total,
        "missing_funding_count": missing_funding,
        "missing_oi_count": missing_oi,
        "errors_count": errors_count,
        "cycles_completed": cycles_completed,
        "partitions_count": len(files_index),
        "manifest_sha256": digest,
    }
    (data_dir / "latest_status.json").write_text(
        json.dumps(status, indent=2, sort_keys=True), encoding="utf-8"
    )
    return status
