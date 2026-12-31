"""Lote Empírico 24 — Funding Rate & Open Interest (Bitget Real + Proxy Binance Explícito).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; zero API keys reais; zero ordens reais.
- Apenas endpoints públicos read-only na etapa de coleta/sonda.
- Na etapa de simulação offline, usa trava `_forbid_http` (somente cache local SHA-256).
- Zero imputação de dados ausentes: ausência de funding/OI é marcada como `NO_DATA`.
- Nunca mistura dados Bitget com proxy Binance: toda saída carrega `data_source`
  (`bitget_real` vs `binance_proxy_rest` / `binance_proxy_vision`).
- Sem alterações nos 15 workflows ativos de paper trading, painel unificado ou `paper-state/*`.
- Backtest padrão idêntico ao Lote 23: `taker_taker`, 5x isolado, 2 slots globais,
  `tie_breaker="volume_24h"`, separação LONG/SHORT, estresse de funding 0,01%/0,03%/8h,
  rejeições `maxP`/`minQ`/`minN`/`liqS`/`noM` e flag `insufficient_evidence` se `< 30` trades.
"""

from __future__ import annotations

import bisect
import csv
import hashlib
import io
import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import load_lab_config
from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.engine import EntrySignal, FundingEvent, OHLCVBar
from bitget_lab.metrics import resolve_git_commit_sha
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch11_exits import write_csv
from bitget_lab.research.batch12_ltf_scan import BATCH12_SYMBOLS
from bitget_lab.research.batch13_bidirectional import BATCH13_WINDOWS, apply_causal_filter
from bitget_lab.research.batch23_confluences_exits import (
    _FIXED_2R,
    ACTIVE_CHAMPIONS,
    W1_ID,
    W2_ID,
    _forbid_http,
    simulate_batch23_portfolio,
)
from bitget_lab.risk import ContractSpec, ExitManagementConfig, StopModelConfig
from bitget_lab.strategies import generate_strategy_signals

BITGET_OI_ENDPOINT = "/api/v2/mix/market/open-interest"
BINANCE_FAPI_BASE = "https://fapi.binance.com"
BINANCE_VISION_BASE = "https://data.binance.vision"
EIGHT_HOURS_MS = 8 * 3_600_000
ONE_DAY_MS = 24 * 3_600_000

DataSourceTag = Literal["bitget_real", "binance_proxy"]
FilterId = Literal[
    "NONE",
    "FUNDING_ANTI_CROWD_FIXED",
    "FUNDING_ANTI_CROWD_STRICT",
    "OI_FILTER_EXPAND_24H",
]

BATCH24_FILTERS: tuple[FilterId, ...] = (
    "NONE",
    "FUNDING_ANTI_CROWD_FIXED",
    "FUNDING_ANTI_CROWD_STRICT",
    "OI_FILTER_EXPAND_24H",
)

# Candidatos explícitos de mapeamento Bitget -> Binance Futures (nunca silencioso)
BINANCE_SYMBOL_CANDIDATES: dict[str, tuple[str, ...]] = {
    sym: (
        ("PEPEUSDT", "1000PEPEUSDT")
        if sym == "PEPEUSDT"
        else ("BONKUSDT", "1000BONKUSDT")
        if sym == "BONKUSDT"
        else ("SHIBUSDT", "1000SHIBUSDT")
        if sym == "SHIBUSDT"
        else ("FLOKIUSDT", "1000FLOKIUSDT")
        if sym == "FLOKIUSDT"
        else (sym,)
    )
    for sym in BATCH12_SYMBOLS
}


@dataclass(frozen=True)
class OpenInterestPoint:
    """Observação causal de Open Interest (UTC ms) com unidade explícita."""

    timestamp_ms: int
    open_interest: float
    open_interest_value_usdt: float | None = None


@dataclass(frozen=True)
class RawHttpResponse:
    status_code: int
    body: bytes


RawGetFunc = Callable[[str, float], RawHttpResponse]


def _iso_utc(ts_ms: int | None) -> str:
    if ts_ms is None:
        return ""
    return datetime.fromtimestamp(ts_ms / 1000.0, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_any_ts_ms(raw: Any) -> int | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, (int, float)):
        v = int(raw)
        return v if v > 10_000_000_000 else v * 1000
    s = str(raw).strip()
    if not s:
        return None
    if s.isdigit():
        v = int(s)
        return v if v > 10_000_000_000 else v * 1000
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00").replace(" ", "T"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return int(dt.timestamp() * 1000.0)
    except ValueError:
        return None


def _default_raw_get(url: str, timeout: float = 20.0) -> RawHttpResponse:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "bitget-ai-trader-lab-research/1.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return RawHttpResponse(status_code=int(resp.status), body=resp.read())
    except urllib.error.HTTPError as exc:
        return RawHttpResponse(status_code=int(exc.code), body=exc.read() or b"")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _save_json_with_sha(path: Path, payload: Any) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    blob = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
    digest = _sha256_bytes(blob)
    path.write_bytes(blob)
    path.with_suffix(path.suffix + ".sha256").write_text(
        f"{digest}  {path.name}\n", encoding="utf-8"
    )
    return digest


def _load_json_if_valid(path: Path) -> Any | None:
    if not path.exists():
        return None
    blob = path.read_bytes()
    sha_path = path.with_suffix(path.suffix + ".sha256")
    if sha_path.exists():
        recorded = sha_path.read_text(encoding="utf-8").strip().split()[0]
        if recorded != _sha256_bytes(blob):
            raise ValueError(f"Cache SHA-256 mismatch for {path}")
    return json.loads(blob.decode("utf-8"))


def _funding_cache_path(cache_dir: Path, source: DataSourceTag, win_id: str, sym: str) -> Path:
    return cache_dir / "batch24_funding_oi" / source / "funding" / win_id / f"{sym}.json"


def _oi_cache_path(cache_dir: Path, source: DataSourceTag, win_id: str, sym: str) -> Path:
    return cache_dir / "batch24_funding_oi" / source / "oi" / win_id / f"{sym}.json"


def _avail_cache_path(cache_dir: Path, shard_index: int) -> Path:
    return cache_dir / "batch24_funding_oi" / "availability" / f"shard_{shard_index}.json"


def _iter_months_inclusive(start_ms: int, end_ms: int) -> list[tuple[int, int]]:
    s_dt = datetime.fromtimestamp(start_ms / 1000.0, tz=UTC)
    e_dt = datetime.fromtimestamp(max(start_ms, end_ms - 1) / 1000.0, tz=UTC)
    cur = date(s_dt.year, s_dt.month, 1)
    end_d = date(e_dt.year, e_dt.month, 1)
    out: list[tuple[int, int]] = []
    while cur <= end_d:
        out.append((cur.year, cur.month))
        if cur.month == 12:
            cur = date(cur.year + 1, 1, 1)
        else:
            cur = date(cur.year, cur.month + 1, 1)
    return out


def _iter_days_inclusive(start_ms: int, end_ms: int) -> list[date]:
    s_d = datetime.fromtimestamp(start_ms / 1000.0, tz=UTC).date()
    e_d = datetime.fromtimestamp(max(start_ms, end_ms - 1) / 1000.0, tz=UTC).date()
    out: list[date] = []
    cur = s_d
    while cur <= e_d:
        out.append(cur)
        cur += timedelta(days=1)
    return out


def _parse_binance_funding_csv_bytes(zip_bytes: bytes) -> list[FundingEvent]:
    """Lê CSV de `monthly/fundingRate` da data.binance.vision mapeando headers dinamicamente."""
    out: list[FundingEvent] = []
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        for name in zf.namelist():
            if not name.endswith(".csv"):
                continue
            text = zf.read(name).decode("utf-8", errors="replace")
            reader = csv.DictReader(io.StringIO(text))
            for row in reader:
                ts = _parse_any_ts_ms(
                    row.get("calc_time") or row.get("funding_time") or row.get("fundingTime")
                )
                rate_raw = (
                    row.get("last_funding_rate")
                    or row.get("funding_rate")
                    or row.get("fundingRate")
                )
                if ts is None or rate_raw in (None, ""):
                    continue
                try:
                    rate = float(rate_raw)
                except ValueError:
                    continue
                if math.isfinite(rate):
                    out.append(FundingEvent(timestamp_ms=ts, rate=rate))
    return out


def _parse_binance_metrics_csv_bytes(zip_bytes: bytes) -> list[OpenInterestPoint]:
    """Lê CSV de `daily/metrics` da data.binance.vision agregando OI em pontos horários UTC."""
    hourly: dict[int, OpenInterestPoint] = {}
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        for name in zf.namelist():
            if not name.endswith(".csv"):
                continue
            text = zf.read(name).decode("utf-8", errors="replace")
            reader = csv.DictReader(io.StringIO(text))
            for row in reader:
                ts = _parse_any_ts_ms(row.get("create_time") or row.get("timestamp"))
                oi_raw = row.get("sum_open_interest")
                oi_val_raw = row.get("sum_open_interest_value")
                if ts is None or oi_raw in (None, ""):
                    continue
                try:
                    oi = float(oi_raw)
                    oi_val = float(oi_val_raw) if oi_val_raw not in (None, "") else None
                except ValueError:
                    continue
                if not math.isfinite(oi) or oi < 0.0:
                    continue
                if oi_val is not None and not math.isfinite(oi_val):
                    oi_val = None
                # Reduz de 5m para o último ponto de cada hora UTC (compacto e causal)
                hour_bucket = (ts // 3_600_000) * 3_600_000
                prev = hourly.get(hour_bucket)
                if prev is None or ts >= prev.timestamp_ms:
                    hourly[hour_bucket] = OpenInterestPoint(
                        timestamp_ms=ts,
                        open_interest=oi,
                        open_interest_value_usdt=oi_val,
                    )
    return [hourly[k] for k in sorted(hourly)]


def resolve_binance_symbol_map(
    symbols: Sequence[str],
    *,
    raw_get: RawGetFunc = _default_raw_get,
) -> tuple[dict[str, tuple[str | None, str]], bool]:
    """Resolve mapeamento Bitget -> Binance Futures (ex.: PEPEUSDT -> 1000PEPEUSDT).

    Retorna `(mapping, fapi_reachable)` onde `mapping[bitget_sym] = (binance_sym | None, note)`.
    """
    url = f"{BINANCE_FAPI_BASE}/fapi/v1/exchangeInfo"
    active_perps: set[str] = set()
    fapi_ok = False
    try:
        resp = raw_get(url, 15.0)
        if resp.status_code == 200:
            payload = json.loads(resp.body.decode("utf-8"))
            for row in payload.get("symbols", []):
                if row.get("contractType") == "PERPETUAL":
                    active_perps.add(str(row.get("symbol", "")).upper())
            fapi_ok = True
    except Exception:
        fapi_ok = False

    mapping: dict[str, tuple[str | None, str]] = {}
    for sym in symbols:
        cands = BINANCE_SYMBOL_CANDIDATES.get(sym, (sym,))
        if fapi_ok:
            found = next((c for c in cands if c in active_perps), None)
            if found is not None:
                note = "exact_match" if found == sym else f"scaled_alias:{sym}->{found}"
                mapping[sym] = (found, note)
            else:
                mapping[sym] = (None, f"not_in_binance_exchangeInfo:{','.join(cands)}")
        else:
            # Se fapi estiver geo-bloqueado (HTTP 451 US), sonda candidatos via vision
            found = cands[0]
            mapping[sym] = (found, f"vision_candidate_pending_probe:{','.join(cands)}")
    return mapping, fapi_ok


def fetch_binance_funding_proxy(
    *,
    bitget_symbol: str,
    candidates: Sequence[str],
    start_ms: int,
    end_ms: int,
    fapi_reachable: bool,
    raw_get: RawGetFunc = _default_raw_get,
    sleep_s: float = 0.08,
) -> tuple[str | None, list[FundingEvent], str, str]:
    """Coleta funding histórico proxy na Binance (REST primeiro, fallback data.binance.vision)."""
    # 1. Tenta REST fapi se acessível
    if fapi_reachable:
        for bs in candidates:
            events_by_ts: dict[int, FundingEvent] = {}
            cur_start = start_ms
            note = "binance_proxy_rest"
            hit_err = ""
            for _ in range(40):
                q = urllib.parse.urlencode(
                    {"symbol": bs, "startTime": cur_start, "endTime": end_ms - 1, "limit": 1000}
                )
                resp = raw_get(f"{BINANCE_FAPI_BASE}/fapi/v1/fundingRate?{q}", 15.0)
                if resp.status_code != 200:
                    hit_err = f"http_{resp.status_code}"
                    break
                rows = json.loads(resp.body.decode("utf-8"))
                if not isinstance(rows, list) or not rows:
                    break
                last_ts = -1
                for row in rows:
                    ts = _parse_any_ts_ms(row.get("fundingTime"))
                    rate_raw = row.get("fundingRate")
                    if ts is None or rate_raw in (None, ""):
                        continue
                    rate = float(rate_raw)
                    if start_ms <= ts < end_ms and math.isfinite(rate):
                        events_by_ts[ts] = FundingEvent(timestamp_ms=ts, rate=rate)
                    last_ts = max(last_ts, ts)
                if len(rows) < 1000 or last_ts < 0 or last_ts >= end_ms - 1:
                    break
                cur_start = last_ts + 1
                if sleep_s > 0:
                    time.sleep(sleep_s)
            if events_by_ts:
                ordered = [events_by_ts[k] for k in sorted(events_by_ts)]
                alias_note = note if bs == bitget_symbol else f"{note}|alias:{bitget_symbol}->{bs}"
                return bs, ordered, "binance_proxy_rest", alias_note
            if hit_err and hit_err != "http_451":
                continue

    # 2. Fallback público CloudFront (data.binance.vision — mensal, sem geo-bloqueio US)
    months = _iter_months_inclusive(start_ms, end_ms)
    for bs in candidates:
        events_by_ts = {}
        ok_months = 0
        miss_months = 0
        for yr, mo in months:
            url = (
                f"{BINANCE_VISION_BASE}/data/futures/um/monthly/fundingRate/{bs}/"
                f"{bs}-fundingRate-{yr:04d}-{mo:02d}.zip"
            )
            resp = raw_get(url, 20.0)
            if resp.status_code == 200 and resp.body:
                try:
                    parsed = _parse_binance_funding_csv_bytes(resp.body)
                    for ev in parsed:
                        if start_ms <= ev.timestamp_ms < end_ms:
                            events_by_ts[ev.timestamp_ms] = ev
                    ok_months += 1
                except zipfile.BadZipFile:
                    miss_months += 1
            else:
                miss_months += 1
            if sleep_s > 0:
                time.sleep(sleep_s)
        if events_by_ts:
            ordered = [events_by_ts[k] for k in sorted(events_by_ts)]
            note = f"binance_proxy_vision(months_ok={ok_months},miss={miss_months})"
            if bs != bitget_symbol:
                note = f"{note}|alias:{bitget_symbol}->{bs}"
            return bs, ordered, "binance_proxy_vision", note

    return None, [], "binance_proxy_missing", "symbol_missing_or_geo_blocked"


def fetch_binance_oi_proxy(
    *,
    bitget_symbol: str,
    binance_symbol: str,
    start_ms: int,
    end_ms: int,
    fapi_reachable: bool,
    fetch_vision_daily_metrics: bool = True,
    raw_get: RawGetFunc = _default_raw_get,
    sleep_s: float = 0.04,
) -> tuple[list[OpenInterestPoint], str, str]:
    """Coleta OI histórico proxy na Binance (REST ~30d; fallback opcional vision daily/metrics)."""
    # 1. Tenta REST openInterestHist (costuma reter apenas ~30 dias)
    if fapi_reachable:
        pts_by_ts: dict[int, OpenInterestPoint] = {}
        cur_start = start_ms
        last_status = 0
        for _ in range(10):
            q = urllib.parse.urlencode(
                {
                    "symbol": binance_symbol,
                    "period": "1h",
                    "startTime": cur_start,
                    "endTime": end_ms - 1,
                    "limit": 500,
                }
            )
            resp = raw_get(f"{BINANCE_FAPI_BASE}/futures/data/openInterestHist?{q}", 15.0)
            last_status = resp.status_code
            if resp.status_code != 200:
                break
            rows = json.loads(resp.body.decode("utf-8"))
            if not isinstance(rows, list) or not rows:
                break
            last_ts = -1
            for row in rows:
                ts = _parse_any_ts_ms(row.get("timestamp"))
                oi_raw = row.get("sumOpenInterest")
                oi_v_raw = row.get("sumOpenInterestValue")
                if ts is None or oi_raw in (None, ""):
                    continue
                oi = float(oi_raw)
                oi_v = float(oi_v_raw) if oi_v_raw not in (None, "") else None
                if start_ms <= ts < end_ms and math.isfinite(oi):
                    pts_by_ts[ts] = OpenInterestPoint(
                        timestamp_ms=ts,
                        open_interest=oi,
                        open_interest_value_usdt=oi_v if (oi_v and math.isfinite(oi_v)) else None,
                    )
                last_ts = max(last_ts, ts)
            if len(rows) < 500 or last_ts < 0 or last_ts >= end_ms - 1:
                break
            cur_start = last_ts + 1
            if sleep_s > 0:
                time.sleep(sleep_s)
        if pts_by_ts and not fetch_vision_daily_metrics:
            ordered = [pts_by_ts[k] for k in sorted(pts_by_ts)]
            return ordered, "binance_proxy_rest", "rest_openInterestHist_1h"
        rest_note = f"rest_pts={len(pts_by_ts)}" if pts_by_ts else f"rest_http_{last_status}"
    else:
        rest_note = "fapi_unreachable_or_451"

    if not fetch_vision_daily_metrics:
        return [], "binance_proxy_rest", f"{rest_note}|vision_metrics_disabled"

    # 2. Fallback público data.binance.vision/data/futures/um/daily/metrics (CloudFront CDN)
    days = _iter_days_inclusive(start_ms, end_ms)
    pts_by_ts = {}
    ok_days = 0
    miss_days = 0

    def _fetch_one_day(d: date) -> tuple[bool, list[OpenInterestPoint]]:
        ds = d.strftime("%Y-%m-%d")
        url = (
            f"{BINANCE_VISION_BASE}/data/futures/um/daily/metrics/{binance_symbol}/"
            f"{binance_symbol}-metrics-{ds}.zip"
        )
        try:
            resp = raw_get(url, 15.0)
        except Exception:
            return False, []
        if resp.status_code == 200 and resp.body:
            try:
                return True, _parse_binance_metrics_csv_bytes(resp.body)
            except zipfile.BadZipFile:
                return False, []
        return False, []

    workers = 8 if len(days) > 4 else 1
    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(_fetch_one_day, days))
    else:
        results = [_fetch_one_day(d) for d in days]

    for ok, parsed in results:
        if ok:
            ok_days += 1
            for pt in parsed:
                if start_ms <= pt.timestamp_ms < end_ms:
                    pts_by_ts[pt.timestamp_ms] = pt
        else:
            miss_days += 1

    ordered = [pts_by_ts[k] for k in sorted(pts_by_ts)]
    note = f"binance_proxy_vision_metrics(days_ok={ok_days},miss={miss_days}|{rest_note})"
    if binance_symbol != bitget_symbol:
        note = f"{note}|alias:{bitget_symbol}->{binance_symbol}"
    return ordered, "binance_proxy_vision", note


def _availability_row(
    *,
    exchange: str,
    data_source: str,
    window_id: str,
    symbol: str,
    exchange_symbol: str,
    metric: Literal["funding", "oi"],
    timestamps_ms: Sequence[int],
    expected_count: int,
    status_override: str | None = None,
    notes: str = "",
) -> dict[str, Any]:
    n = len(timestamps_ms)
    cov = round(min(100.0, 100.0 * n / max(1, expected_count)), 2) if n > 0 else 0.0
    if status_override is not None:
        status = status_override
    elif n == 0:
        status = "UNAVAILABLE"
    elif cov >= 90.0:
        status = "COMPLETE"
    else:
        status = "PARTIAL"
    return {
        "exchange": exchange,
        "data_source": data_source,
        "window_id": window_id,
        "symbol": symbol,
        "exchange_symbol": exchange_symbol,
        "metric": metric,
        "status": status,
        "first_ts_utc": _iso_utc(min(timestamps_ms)) if n else "",
        "last_ts_utc": _iso_utc(max(timestamps_ms)) if n else "",
        "records_count": n,
        "expected_count": expected_count,
        "coverage_pct": cov,
        "notes": notes,
    }


def _collect_bitget_candles_for_window(
    api: BitgetPublicClient,
    *,
    symbol: str,
    start_ms: int,
    end_ms: int,
    macro_warmup_days: int = 45,
) -> bool:
    """Coleta 1H (market + mark) e 4H (warmup 45d) na Bitget usando cache local SHA-256."""
    mkt_1h, _ = api.fetch_candles(
        symbol=symbol, timeframe="1H", start_ms=start_ms, end_ms=end_ms, is_mark_price=False
    )
    if len(mkt_1h) < 100:
        return False
    api.fetch_candles(
        symbol=symbol, timeframe="1H", start_ms=start_ms, end_ms=end_ms, is_mark_price=True
    )
    start_4h = start_ms - macro_warmup_days * ONE_DAY_MS
    api.fetch_candles(
        symbol=symbol, timeframe="4H", start_ms=start_4h, end_ms=end_ms, is_mark_price=False
    )
    return True


def collect_batch24_shard(
    *,
    shard_index: int,
    num_shards: int,
    cache_dir: Path,
    symbols: Sequence[str] = BATCH12_SYMBOLS,
    collect_candles: bool = True,
    fetch_binance_proxy: bool = True,
    fetch_vision_oi_metrics: bool = True,
    bitget_client: BitgetPublicClient | None = None,
    raw_get: RawGetFunc = _default_raw_get,
    request_interval_seconds: float = 0.12,
) -> dict[str, Any]:
    """Executa sonda/coleta de 1 shard: candles Bitget + funding/OI Bitget + proxy Binance."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")

    shard_syms = [s for i, s in enumerate(symbols) if i % num_shards == shard_index]
    cache = MarketDataCache(cache_dir)
    api = bitget_client or BitgetPublicClient(
        cache=cache, request_interval_seconds=request_interval_seconds
    )
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    avail_rows: list[dict[str, Any]] = []

    b_map: dict[str, tuple[str | None, str]] = {}
    fapi_ok = False
    if fetch_binance_proxy:
        b_map, fapi_ok = resolve_binance_symbol_map(shard_syms, raw_get=raw_get)

    for win in BATCH13_WINDOWS:
        expected_funding = max(1, (win.end_ms - win.start_ms) // EIGHT_HOURS_MS)
        expected_oi_1h = max(1, (win.end_ms - win.start_ms) // 3_600_000)
        for sym in shard_syms:
            if sym not in contracts:
                avail_rows.append(
                    _availability_row(
                        exchange="bitget",
                        data_source="bitget_real",
                        window_id=win.window_id,
                        symbol=sym,
                        exchange_symbol=sym,
                        metric="funding",
                        timestamps_ms=(),
                        expected_count=expected_funding,
                        status_override="SYMBOL_MISSING",
                        notes="absent_in_bitget_contracts",
                    )
                )
                continue

            if collect_candles:
                has_candles = _collect_bitget_candles_for_window(
                    api, symbol=sym, start_ms=win.start_ms, end_ms=win.end_ms
                )
                if not has_candles and win.window_id == W2_ID:
                    avail_rows.append(
                        _availability_row(
                            exchange="bitget",
                            data_source="bitget_real",
                            window_id=win.window_id,
                            symbol=sym,
                            exchange_symbol=sym,
                            metric="funding",
                            timestamps_ms=(),
                            expected_count=expected_funding,
                            status_override="SYMBOL_MISSING",
                            notes="not_listed_in_W2_2024",
                        )
                    )
                    avail_rows.append(
                        _availability_row(
                            exchange="bitget",
                            data_source="bitget_real",
                            window_id=win.window_id,
                            symbol=sym,
                            exchange_symbol=sym,
                            metric="oi",
                            timestamps_ms=(),
                            expected_count=expected_oi_1h,
                            status_override="SYMBOL_MISSING",
                            notes="not_listed_in_W2_2024",
                        )
                    )
                    continue

            # --- 1) Bitget real funding rate ---
            bg_events: list[FundingEvent] = []
            bg_f_note = "history-fund-rate"
            try:
                bg_tuple = api.fetch_funding_history(
                    symbol=sym, start_ms=win.start_ms, end_ms=win.end_ms, use_cache=True
                )
                bg_events = list(bg_tuple)
            except Exception as exc:
                bg_f_note = f"bitget_funding_error:{type(exc).__name__}"

            _save_json_with_sha(
                _funding_cache_path(cache_dir, "bitget_real", win.window_id, sym),
                [{"timestamp_ms": e.timestamp_ms, "rate": e.rate} for e in bg_events],
            )
            bg_f_row = _availability_row(
                exchange="bitget",
                data_source="bitget_real",
                window_id=win.window_id,
                symbol=sym,
                exchange_symbol=sym,
                metric="funding",
                timestamps_ms=[e.timestamp_ms for e in bg_events],
                expected_count=expected_funding,
                notes=bg_f_note,
            )
            avail_rows.append(bg_f_row)

            # --- 2) Bitget real Open Interest (snapshot-only probe) ---
            bg_oi_note = "snapshot_only_endpoint:/api/v2/mix/market/open-interest"
            snap_ts: list[int] = []
            try:
                oi_data = api._get_with_retry(
                    BITGET_OI_ENDPOINT, {"symbol": sym, "productType": api.product_type}
                )
                if isinstance(oi_data, dict):
                    ts_val = _parse_any_ts_ms(oi_data.get("ts"))
                    oi_list = oi_data.get("openInterestList") or []
                    if ts_val is not None and oi_list:
                        snap_ts = [ts_val]
                        size_str = oi_list[0].get("size", "")
                        bg_oi_note = f"snapshot_only(no_historical_rest)|latest_size={size_str}"
            except Exception as exc:
                bg_oi_note = f"bitget_oi_error:{type(exc).__name__}"
            avail_rows.append(
                _availability_row(
                    exchange="bitget",
                    data_source="bitget_real",
                    window_id=win.window_id,
                    symbol=sym,
                    exchange_symbol=sym,
                    metric="oi",
                    timestamps_ms=snap_ts,
                    expected_count=expected_oi_1h,
                    status_override="UNAVAILABLE",
                    notes=bg_oi_note,
                )
            )

            # --- 3) Proxy explícito Binance Futures (somente se Bitget parcial/ausente) ---
            if not fetch_binance_proxy:
                continue
            bg_funding_incomplete = bg_f_row["status"] != "COMPLETE"
            cands = BINANCE_SYMBOL_CANDIDATES.get(sym, (sym,))
            if bg_funding_incomplete:
                b_sym, b_fund_events, b_src, b_note = fetch_binance_funding_proxy(
                    bitget_symbol=sym,
                    candidates=cands,
                    start_ms=win.start_ms,
                    end_ms=win.end_ms,
                    fapi_reachable=fapi_ok,
                    raw_get=raw_get,
                )
                _save_json_with_sha(
                    _funding_cache_path(cache_dir, "binance_proxy", win.window_id, sym),
                    {
                        "exchange_symbol": b_sym or "",
                        "proxy_transport": b_src,
                        "events": [
                            {"timestamp_ms": e.timestamp_ms, "rate": e.rate} for e in b_fund_events
                        ],
                    },
                )
                avail_rows.append(
                    _availability_row(
                        exchange="binance",
                        data_source="binance_proxy",
                        window_id=win.window_id,
                        symbol=sym,
                        exchange_symbol=b_sym or "",
                        metric="funding",
                        timestamps_ms=[e.timestamp_ms for e in b_fund_events],
                        expected_count=expected_funding,
                        status_override="SYMBOL_MISSING"
                        if not b_sym and not b_fund_events
                        else None,
                        notes=b_note,
                    )
                )
            else:
                b_sym = b_map.get(sym, (cands[0], ""))[0]

            # Proxy OI Binance (já que Bitget é snapshot-only)
            oi_sym = b_sym or (b_map.get(sym, (None, ""))[0])
            if oi_sym:
                b_oi_pts, oi_src, oi_note = fetch_binance_oi_proxy(
                    bitget_symbol=sym,
                    binance_symbol=oi_sym,
                    start_ms=win.start_ms,
                    end_ms=win.end_ms,
                    fapi_reachable=fapi_ok,
                    fetch_vision_daily_metrics=fetch_vision_oi_metrics,
                    raw_get=raw_get,
                )
                _save_json_with_sha(
                    _oi_cache_path(cache_dir, "binance_proxy", win.window_id, sym),
                    {
                        "exchange_symbol": oi_sym,
                        "proxy_transport": oi_src,
                        "points": [
                            {
                                "timestamp_ms": p.timestamp_ms,
                                "open_interest": p.open_interest,
                                "open_interest_value_usdt": p.open_interest_value_usdt,
                            }
                            for p in b_oi_pts
                        ],
                    },
                )
                avail_rows.append(
                    _availability_row(
                        exchange="binance",
                        data_source="binance_proxy",
                        window_id=win.window_id,
                        symbol=sym,
                        exchange_symbol=oi_sym,
                        metric="oi",
                        timestamps_ms=[p.timestamp_ms for p in b_oi_pts],
                        expected_count=expected_oi_1h,
                        notes=oi_note,
                    )
                )
            else:
                avail_rows.append(
                    _availability_row(
                        exchange="binance",
                        data_source="binance_proxy",
                        window_id=win.window_id,
                        symbol=sym,
                        exchange_symbol="",
                        metric="oi",
                        timestamps_ms=(),
                        expected_count=expected_oi_1h,
                        status_override="SYMBOL_MISSING",
                        notes=b_map.get(sym, (None, "no_binance_symbol"))[1],
                    )
                )

    _save_json_with_sha(_avail_cache_path(cache_dir, shard_index), avail_rows)
    return {
        "shard_index": shard_index,
        "symbols_count": len(shard_syms),
        "availability_rows": len(avail_rows),
        "binance_fapi_reachable": fapi_ok,
    }


def load_cached_funding_events(
    cache_dir: Path, source: DataSourceTag, win_id: str, sym: str
) -> list[FundingEvent]:
    raw = _load_json_if_valid(_funding_cache_path(cache_dir, source, win_id, sym))
    if raw is None:
        return []
    rows = raw.get("events", []) if isinstance(raw, dict) else raw
    events = [
        FundingEvent(timestamp_ms=int(r["timestamp_ms"]), rate=float(r["rate"])) for r in rows
    ]
    events.sort(key=lambda e: e.timestamp_ms)
    return events


def load_cached_oi_points(
    cache_dir: Path, source: DataSourceTag, win_id: str, sym: str
) -> list[OpenInterestPoint]:
    raw = _load_json_if_valid(_oi_cache_path(cache_dir, source, win_id, sym))
    if raw is None:
        return []
    rows = raw.get("points", []) if isinstance(raw, dict) else raw
    pts = [
        OpenInterestPoint(
            timestamp_ms=int(r["timestamp_ms"]),
            open_interest=float(r["open_interest"]),
            open_interest_value_usdt=(
                float(r["open_interest_value_usdt"])
                if r.get("open_interest_value_usdt") is not None
                else None
            ),
        )
        for r in rows
    ]
    pts.sort(key=lambda p: p.timestamp_ms)
    return pts


def align_causal_funding_for_bar_close(
    events: Sequence[FundingEvent],
    event_timestamps: Sequence[int],
    bar_close_ms: int,
    *,
    max_staleness_ms: int = 24 * 3_600_000,
) -> FundingEvent | None:
    """Retorna último funding fechado com `timestamp_ms <= bar_close_ms`, ou None (`NO_DATA`)."""
    idx = bisect.bisect_right(event_timestamps, bar_close_ms) - 1
    if idx < 0:
        return None
    ev = events[idx]
    if bar_close_ms - ev.timestamp_ms > max_staleness_ms:
        return None
    return ev


def compute_causal_oi_delta_24h(
    points: Sequence[OpenInterestPoint],
    point_timestamps: Sequence[int],
    bar_close_ms: int,
    *,
    max_staleness_ms: int = 6 * 3_600_000,
) -> float | None:
    """Calcula `(OI_now - OI_24h_ago) / OI_24h_ago` 100% causal (sem imputação)."""
    idx_now = bisect.bisect_right(point_timestamps, bar_close_ms) - 1
    if idx_now < 0:
        return None
    p_now = points[idx_now]
    if bar_close_ms - p_now.timestamp_ms > max_staleness_ms:
        return None

    target_prev = bar_close_ms - ONE_DAY_MS
    idx_prev = bisect.bisect_right(point_timestamps, target_prev) - 1
    if idx_prev < 0:
        return None
    p_prev = points[idx_prev]
    if target_prev - p_prev.timestamp_ms > max_staleness_ms:
        return None

    val_now = (
        p_now.open_interest_value_usdt
        if p_now.open_interest_value_usdt is not None
        else p_now.open_interest
    )
    val_prev = (
        p_prev.open_interest_value_usdt
        if p_prev.open_interest_value_usdt is not None
        else p_prev.open_interest
    )
    if val_prev <= 0.0 or not (math.isfinite(val_now) and math.isfinite(val_prev)):
        return None
    return (val_now - val_prev) / val_prev


def filter_signals_by_funding_or_oi(
    *,
    entries: Sequence[EntrySignal],
    bars: Sequence[OHLCVBar],
    filter_id: FilterId,
    funding_events: Sequence[FundingEvent] = (),
    oi_points: Sequence[OpenInterestPoint] = (),
) -> tuple[list[EntrySignal], dict[str, int]]:
    """Aplica filtro causal de funding/OI sem imputar zero (`NO_DATA` explícito e contado)."""
    stats = {"total": len(entries), "passed": 0, "blocked": 0, "no_data": 0}
    if filter_id == "NONE":
        stats["passed"] = len(entries)
        return list(entries), stats

    f_ts = [e.timestamp_ms for e in funding_events]
    o_ts = [p.timestamp_ms for p in oi_points]
    out: list[EntrySignal] = []

    for sig in entries:
        idx = sig.signal_bar_index
        if idx < 0 or idx >= len(bars):
            continue
        close_ms = bars[idx].close_timestamp_ms

        if filter_id in ("FUNDING_ANTI_CROWD_FIXED", "FUNDING_ANTI_CROWD_STRICT"):
            thr = 0.0003 if filter_id == "FUNDING_ANTI_CROWD_FIXED" else 0.0001
            ev = align_causal_funding_for_bar_close(funding_events, f_ts, close_ms)
            if ev is None:
                stats["no_data"] += 1
                stats["passed"] += 1
                out.append(sig)
                continue
            blocked = (sig.side == "LONG" and ev.rate > thr) or (
                sig.side == "SHORT" and ev.rate < -thr
            )
            if blocked:
                stats["blocked"] += 1
            else:
                stats["passed"] += 1
                out.append(sig)
        elif filter_id == "OI_FILTER_EXPAND_24H":
            delta_oi = compute_causal_oi_delta_24h(oi_points, o_ts, close_ms)
            if delta_oi is None:
                stats["no_data"] += 1
                stats["passed"] += 1
                out.append(sig)
                continue
            # Exige expansão de OI nas últimas 24h fechadas (evita sinais em contração/exaustão)
            if delta_oi > 0.0:
                stats["passed"] += 1
                out.append(sig)
            else:
                stats["blocked"] += 1
        else:
            raise ValueError(f"Unknown filter_id: {filter_id}")

    return out, stats


def generate_funding_contrarian_signals(
    *,
    strategy_id: str = "FUNDING_EXTREME_CONTRARIAN",
    bars: Sequence[OHLCVBar],
    funding_events: Sequence[FundingEvent],
    extreme_threshold: float = 0.0005,
) -> list[EntrySignal]:
    """Gera 1 gatilho contrarian simples após funding extremo fechado (sem repetir o mesmo ts)."""
    if not funding_events or not bars:
        return []
    f_ts = [e.timestamp_ms for e in funding_events]
    used_funding_ts: set[int] = set()
    out: list[EntrySignal] = []

    for i, bar in enumerate(bars):
        ev = align_causal_funding_for_bar_close(funding_events, f_ts, bar.close_timestamp_ms)
        if ev is None or ev.timestamp_ms in used_funding_ts:
            continue
        used_funding_ts.add(ev.timestamp_ms)
        if ev.rate < -extreme_threshold:
            out.append(
                EntrySignal(
                    strategy_id=strategy_id,
                    signal_bar_index=i,
                    side="LONG",
                    order_type="MARKET_NEXT_OPEN",
                    stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                    exit_config=ExitManagementConfig(
                        target_r_multiple=2.0, allow_signal_exit=False
                    ),
                )
            )
        elif ev.rate > extreme_threshold:
            out.append(
                EntrySignal(
                    strategy_id=strategy_id,
                    signal_bar_index=i,
                    side="SHORT",
                    order_type="MARKET_NEXT_OPEN",
                    stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                    exit_config=ExitManagementConfig(
                        target_r_multiple=2.0, allow_signal_exit=False
                    ),
                )
            )
    return out


def _slice_bars_and_data(
    assets_data: dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]],
    signals_by_sym: dict[str, Sequence[EntrySignal]],
    atr_by_sym: dict[str, list[float]],
    qvol_by_sym: dict[str, list[float]],
    min_start_ms: int,
) -> tuple[
    dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]],
    dict[str, list[EntrySignal]],
    dict[str, list[float]],
    dict[str, list[float]],
]:
    """Recorta barras a partir de `min_start_ms` para sub-janela real de cobertura Bitget."""
    out_assets: dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]] = {}
    out_sigs: dict[str, list[EntrySignal]] = {}
    out_atr: dict[str, list[float]] = {}
    out_qvol: dict[str, list[float]] = {}
    for sym, (ct, bars) in assets_data.items():
        first_idx = next(
            (i for i, b in enumerate(bars) if b.close_timestamp_ms >= min_start_ms), None
        )
        if first_idx is None or len(bars) - first_idx < 30:
            continue
        sub_bars = bars[first_idx:]
        out_assets[sym] = (ct, sub_bars)
        out_atr[sym] = atr_by_sym[sym][first_idx:]
        pq = [0.0] * (len(sub_bars) + 1)
        for bi, b in enumerate(sub_bars):
            pq[bi + 1] = pq[bi] + max(0.0, b.volume * b.close)
        out_qvol[sym] = pq
        sub_sigs: list[EntrySignal] = []
        for s in signals_by_sym.get(sym, ()):
            if s.signal_bar_index >= first_idx:
                sub_sigs.append(
                    EntrySignal(
                        strategy_id=s.strategy_id,
                        signal_bar_index=s.signal_bar_index - first_idx,
                        side=s.side,
                        order_type=s.order_type,
                        trigger_price=s.trigger_price,
                        invalidation_price=s.invalidation_price,
                        expiry_bars=s.expiry_bars,
                        stop_config=s.stop_config,
                        exit_config=s.exit_config,
                        structural_stop_level=s.structural_stop_level,
                        explicit_stop_price=s.explicit_stop_price,
                    )
                )
        out_sigs[sym] = sub_sigs
    return out_assets, out_sigs, out_atr, out_qvol


def _write_delta_markdown(
    *,
    output_dir: Path,
    avail_rows: Sequence[dict[str, Any]],
    comp_rows: Sequence[dict[str, Any]],
    delta_rows: Sequence[dict[str, Any]],
    contrarian_rows: Sequence[dict[str, Any]],
) -> None:
    lines = [
        "# Lote Empírico 24 — Funding Rate & Open Interest (`bitget_real` vs `binance_proxy`)",
        "",
        "- **Travas:** `LIVE_TRADING_ENABLED = False`, zero API keys, zero imputação de dados.",
        "- **Configuração:** `taker_taker`, `5x` isolado, `2` slots globais, "
        '`tie_breaker="volume_24h"`, filtro macro `4H_EMA200_CAUSAL`.',
        "- **Aviso crítico:** resultados com `data_source = binance_proxy` servem **apenas para "
        "pesquisa de conceito** e nunca aprovam scanner ao vivo sem validação nos dados/paper "
        "trading da Bitget.",
        "",
        "## 1. Resumo de Cobertura (`availability_funding_oi.csv`)",
        "",
        "| Fonte | Janela | Métrica | Símbolos | Complete | Partial | Unavail | Missing "
        "| Cob. Média% |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for r in avail_rows:
        groups.setdefault((r["data_source"], r["window_id"], r["metric"]), []).append(r)
    for (src, wid, met), grp in sorted(groups.items()):
        n = len(grp)
        c_ok = sum(1 for x in grp if x["status"] == "COMPLETE")
        c_pa = sum(1 for x in grp if x["status"] == "PARTIAL")
        c_un = sum(1 for x in grp if x["status"] == "UNAVAILABLE")
        c_mi = sum(1 for x in grp if x["status"] == "SYMBOL_MISSING")
        avg_cov = sum(float(x["coverage_pct"]) for x in grp) / max(1, n)
        lines.append(
            f"| `{src}` | `{wid[:2]}` | `{met}` | {n} | {c_ok} | {c_pa} | {c_un} | {c_mi} "
            f"| {avg_cov:.1f}% |"
        )

    lines += [
        "",
        "## 2. Delta vs Baseline (`NONE`) — Filtros Anti-Lotação (`reference_50_5x`)",
        "",
        "| Fonte | Campeão | Filtro | W1 Ret% | W1 DD% | W1 tr | W2 Ret% | W2 DD% | W2 tr "
        "| ΔMinRet | ΔMaxDD | Bloq/NoData (W1) |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for d in [x for x in delta_rows if x["profile_id"] == "reference_50_5x"]:
        w1_t = f"{d['w1_trades']}{'*' if d['w1_trades'] < 30 else ''}"
        w2_t = f"{d['w2_trades']}{'*' if d['w2_trades'] < 30 else ''}"
        lines.append(
            f"| `{d['data_source']}` | `{d['champion_id']}` | `{d['filter_id']}` "
            f"| {d['w1_net_return_pct']}% | {d['w1_dd_pct']}% | {w1_t} "
            f"| {d['w2_net_return_pct']}% | {d['w2_dd_pct']}% | {w2_t} "
            f"| {d['delta_min_ret_pct']:+.2f}% | {d['delta_max_dd_pct']:+.2f}% "
            f"| {d['w1_blocked']}/{d['w1_no_data']} |"
        )

    lines += ["", "## 3. Gatilho Contrarian Simples (`FUNDING_EXTREME_CONTRARIAN | 4H`)", ""]
    if contrarian_rows:
        lines += [
            "| Fonte | Janela | Macro | Perfil | Trades | WR% | Ret% | PF | E[R] | DD% | St03% |",
            "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for r in [x for x in contrarian_rows if x["side_slice"] == "TOTAL"]:
            bt = f"{r['trades_closed']}{'*' if r['insufficient_evidence'] else ''}"
            lines.append(
                f"| `{r['data_source']}` | `{r['window_id'][:2]}` | `{r['macro_mode']}` "
                f"| `{r['profile_id']}` | {bt} | {r['win_rate_pct']}% "
                f"| {r['net_return_pct']}% | {r['profit_factor']} | {r['expectancy_r']} "
                f"| {r['max_drawdown_pct']}% | {r['stress_003_net_pct']}% |"
            )
    else:
        lines.append(
            "- Não executado: nenhuma fonte atingiu cobertura `>= 90%` de funding em W1 e W2."
        )

    lines += [
        "",
        "_`*` indica `insufficient_evidence` (`< 30` trades fechados). "
        f"Total de linhas de comparação detalhada (incl. LONG/SHORT): {len(comp_rows)}._",
    ]
    (output_dir / "DELTA_VS_BASELINE.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _load_window_tf_data_safe(
    api: BitgetPublicClient,
    contracts: dict[str, ContractSpec],
    start_ms: int,
    end_ms: int,
    macro_warmup_days: int = 45,
) -> tuple[
    dict[str, dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]]],
    dict[str, tuple[OHLCVBar, ...]],
    dict[str, dict[str, list[float]]],
    dict[str, dict[str, list[float]]],
]:
    """Carrega cache local 1H/4H sem tentar ler `mark_1h` para ativos inexistentes em W2."""
    from bitget_lab.research.batch5_maker_taker import _merge_mark_bars
    from bitget_lab.research.batch11_exits import _compute_atr_filled
    from bitget_lab.research.batch15_htf import aggregate_1h_to_htf
    from bitget_lab.research.batch23_confluences_exits import _HOURS_BY_TF, BATCH23_TIMEFRAMES

    assets_tf: dict[str, dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]]] = {
        tf: {} for tf in BATCH23_TIMEFRAMES
    }
    macro_map: dict[str, tuple[OHLCVBar, ...]] = {}
    atr_tf: dict[str, dict[str, list[float]]] = {tf: {} for tf in BATCH23_TIMEFRAMES}
    qvol_tf: dict[str, dict[str, list[float]]] = {tf: {} for tf in BATCH23_TIMEFRAMES}

    start_4h = start_ms - macro_warmup_days * ONE_DAY_MS
    for sym in BATCH12_SYMBOLS:
        if sym not in contracts:
            continue
        mkt_1h, _ = api.fetch_candles(
            symbol=sym, timeframe="1H", start_ms=start_ms, end_ms=end_ms, is_mark_price=False
        )
        if len(mkt_1h) < 100:
            continue
        mark_1h, _ = api.fetch_candles(
            symbol=sym, timeframe="1H", start_ms=start_ms, end_ms=end_ms, is_mark_price=True
        )
        merged_1h = _merge_mark_bars(mkt_1h, mark_1h)
        if len(merged_1h) < 100:
            continue
        m4h, _ = api.fetch_candles(
            symbol=sym, timeframe="4H", start_ms=start_4h, end_ms=end_ms, is_mark_price=False
        )
        macro_map[sym] = m4h
        ct = contracts[sym]
        for tf in BATCH23_TIMEFRAMES:
            bars, _ = aggregate_1h_to_htf(merged_1h, hours=_HOURS_BY_TF[tf])
            if len(bars) < 50:
                continue
            assets_tf[tf][sym] = (ct, bars)
            atr_tf[tf][sym] = _compute_atr_filled(bars, ct.tick_size, 14)
            pq = [0.0] * (len(bars) + 1)
            for bi, b in enumerate(bars):
                pq[bi + 1] = pq[bi] + max(0.0, b.volume * b.close)
            qvol_tf[tf][sym] = pq
    return assets_tf, macro_map, atr_tf, qvol_tf


def run_batch24_offline_backtest(
    *,
    cache_dir: Path,
    output_dir: Path,
    num_shards: int = 5,
    symbols: Sequence[str] = BATCH12_SYMBOLS,
) -> dict[str, Any]:
    """Executa Etapa Offline do Lote 24 (`_forbid_http`) sobre cache local SHA-256."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")
    output_dir.mkdir(parents=True, exist_ok=True)

    # Consolida availability_funding_oi.csv de todos os shards
    avail_rows: list[dict[str, Any]] = []
    for s_idx in range(num_shards):
        loaded = _load_json_if_valid(_avail_cache_path(cache_dir, s_idx))
        if isinstance(loaded, list):
            avail_rows.extend(loaded)
    avail_rows.sort(key=lambda r: (r["data_source"], r["window_id"], r["metric"], r["symbol"]))
    write_csv(output_dir / "availability_funding_oi.csv", avail_rows)

    api = BitgetPublicClient(
        cache=MarketDataCache(cache_dir),
        http_get=_forbid_http,
        request_interval_seconds=0.0,
    )
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    cfg = load_lab_config()
    p20, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    profiles = (p50, p20)

    # Verifica cobertura média por (data_source, window_id, metric)
    def _mean_cov(src: str, win_id: str, met: str) -> float:
        sub = [
            float(r["coverage_pct"])
            for r in avail_rows
            if r["data_source"] == src
            and r["window_id"] == win_id
            and r["metric"] == met
            and r["status"] != "SYMBOL_MISSING"
        ]
        return (sum(sub) / len(sub)) if sub else 0.0

    comp_rows: list[dict[str, Any]] = []
    contrarian_rows: list[dict[str, Any]] = []

    for win in BATCH13_WINDOWS:
        assets_tf, macro_map, atr_tf, qvol_tf = _load_window_tf_data_safe(
            api, contracts, win.start_ms, win.end_ms
        )

        # Carrega funding/OI separados por data_source (nunca mistura)
        for src in ("bitget_real", "binance_proxy"):
            f_map = {
                sym: load_cached_funding_events(cache_dir, src, win.window_id, sym)
                for sym in symbols
                if sym in macro_map
            }
            oi_map = {
                sym: load_cached_oi_points(cache_dir, src, win.window_id, sym)
                for sym in symbols
                if sym in macro_map
            }
            has_any_funding = any(bool(v) for v in f_map.values())
            has_any_oi = any(bool(v) for v in oi_map.values())
            if not has_any_funding and not has_any_oi:
                continue

            # Determina se há sub-janela real parcial de Bitget para reporte adicional honesto
            bg_min_ts: int | None = None
            if (
                src == "bitget_real"
                and has_any_funding
                and _mean_cov(src, win.window_id, "funding") < 90.0
            ):
                firsts = [v[0].timestamp_ms for v in f_map.values() if v]
                bg_min_ts = max(firsts) if firsts else None

            active_filters: list[FilterId] = ["NONE"]
            if has_any_funding:
                active_filters.extend(["FUNDING_ANTI_CROWD_FIXED", "FUNDING_ANTI_CROWD_STRICT"])
            if has_any_oi:
                active_filters.append("OI_FILTER_EXPAND_24H")

            for ch in ACTIVE_CHAMPIONS:
                tf = ch.timeframe
                base_sigs: dict[str, list[EntrySignal]] = {}
                for sym, (_, bars) in assets_tf[tf].items():
                    raw_e, _ = generate_strategy_signals(
                        strategy_id=ch.strategy_id,
                        bars=bars,
                        side_mode=ch.side_mode,
                        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                        exit_config=ExitManagementConfig(
                            target_r_multiple=2.0, allow_signal_exit=False
                        ),
                    )
                    base_sigs[sym] = apply_causal_filter(
                        raw_e, bars, macro_map[sym], "4H_EMA200_CAUSAL"
                    )

                eval_windows: list[tuple[str, Any, Any, Any, Any]] = [
                    (win.window_id, assets_tf[tf], base_sigs, atr_tf[tf], qvol_tf[tf])
                ]
                if bg_min_ts is not None:
                    sub_a, sub_s, sub_atr, sub_qv = _slice_bars_and_data(
                        assets_tf[tf], base_sigs, atr_tf[tf], qvol_tf[tf], bg_min_ts
                    )
                    if sub_a:
                        eval_windows.append(
                            (f"{win.window_id}_REAL_OVERLAP", sub_a, sub_s, sub_atr, sub_qv)
                        )

                for ew_id, ew_assets, ew_base_sigs, ew_atr, ew_qvol in eval_windows:
                    for fid in active_filters:
                        sig_map: dict[str, list[EntrySignal]] = {}
                        tot_s = tot_pass = tot_blk = tot_nd = 0
                        for sym, (_, bars) in ew_assets.items():
                            filt_e, st = filter_signals_by_funding_or_oi(
                                entries=ew_base_sigs.get(sym, ()),
                                bars=bars,
                                filter_id=fid,
                                funding_events=f_map.get(sym, ()),
                                oi_points=oi_map.get(sym, ()),
                            )
                            sig_map[sym] = filt_e
                            tot_s += st["total"]
                            tot_pass += st["passed"]
                            tot_blk += st["blocked"]
                            tot_nd += st["no_data"]

                        for prof in profiles:
                            sim = simulate_batch23_portfolio(
                                assets_data=ew_assets,
                                signals_by_sym=sig_map,
                                atr_by_sym=ew_atr,
                                qvol_by_sym=ew_qvol,
                                exit_mode=ch.exit_mode,
                                timeframe=tf,
                                profile=prof,
                            )
                            for srow in sim["rows"]:
                                comp_rows.append(
                                    {
                                        "data_source": src,
                                        "window_id": ew_id,
                                        "champion_id": ch.champion_id,
                                        "timeframe": tf,
                                        "side_mode": ch.side_mode,
                                        "filter_id": fid,
                                        "profile_id": prof.id,
                                        "symbols_count": len(ew_assets),
                                        "signals_total": tot_s,
                                        "signals_passed": tot_pass,
                                        "signals_blocked": tot_blk,
                                        "signals_no_data": tot_nd,
                                        **srow,
                                    }
                                )

            # 1 gatilho contrarian simples (somente se funding >= 90% em W1 e W2 para esse source)
            if (
                _mean_cov(src, W1_ID, "funding") >= 90.0
                and _mean_cov(src, W2_ID, "funding") >= 90.0
            ):
                assets_4h = assets_tf["4H"]
                raw_c_sigs: dict[str, list[EntrySignal]] = {}
                for sym, (_, bars) in assets_4h.items():
                    raw_c_sigs[sym] = generate_funding_contrarian_signals(
                        bars=bars,
                        funding_events=f_map.get(sym, ()),
                        extreme_threshold=0.0005,
                    )
                for macro_mode in ("WITH_4H_EMA200_CAUSAL", "NO_MACRO_FILTER"):
                    sig_map = (
                        {
                            sym: apply_causal_filter(
                                raw_c_sigs[sym], bars, macro_map[sym], "4H_EMA200_CAUSAL"
                            )
                            for sym, (_, bars) in assets_4h.items()
                        }
                        if macro_mode == "WITH_4H_EMA200_CAUSAL"
                        else raw_c_sigs
                    )
                    for prof in profiles:
                        sim = simulate_batch23_portfolio(
                            assets_data=assets_4h,
                            signals_by_sym=sig_map,
                            atr_by_sym=atr_tf["4H"],
                            qvol_by_sym=qvol_tf["4H"],
                            exit_mode=_FIXED_2R,
                            timeframe="4H",
                            profile=prof,
                        )
                        for srow in sim["rows"]:
                            contrarian_rows.append(
                                {
                                    "data_source": src,
                                    "window_id": win.window_id,
                                    "strategy_id": "FUNDING_EXTREME_CONTRARIAN",
                                    "timeframe": "4H",
                                    "macro_mode": macro_mode,
                                    "threshold_abs": 0.0005,
                                    "profile_id": prof.id,
                                    "symbols_count": len(assets_4h),
                                    **srow,
                                }
                            )

    # Tabela compacta de deltas W1/W2 vs controle NONE
    tot_lookup = {
        (r["data_source"], r["window_id"], r["champion_id"], r["filter_id"], r["profile_id"]): r
        for r in comp_rows
        if r["side_slice"] == "TOTAL"
    }
    delta_rows: list[dict[str, Any]] = []
    keys = sorted(
        {
            (r["data_source"], r["champion_id"], r["filter_id"], r["profile_id"])
            for r in comp_rows
            if r["window_id"] in (W1_ID, W2_ID)
            and r["side_slice"] == "TOTAL"
            and r["filter_id"] != "NONE"
        }
    )
    for src, ch_id, fid, pid in keys:
        w1 = tot_lookup.get((src, W1_ID, ch_id, fid, pid))
        w2 = tot_lookup.get((src, W2_ID, ch_id, fid, pid))
        b1 = tot_lookup.get((src, W1_ID, ch_id, "NONE", pid))
        b2 = tot_lookup.get((src, W2_ID, ch_id, "NONE", pid))
        if not (w1 and w2 and b1 and b2):
            continue
        min_r = min(float(w1["net_return_pct"]), float(w2["net_return_pct"]))
        b_min_r = min(float(b1["net_return_pct"]), float(b2["net_return_pct"]))
        max_dd = max(float(w1["max_drawdown_pct"]), float(w2["max_drawdown_pct"]))
        b_max_dd = max(float(b1["max_drawdown_pct"]), float(b2["max_drawdown_pct"]))
        delta_rows.append(
            {
                "data_source": src,
                "champion_id": ch_id,
                "filter_id": fid,
                "profile_id": pid,
                "w1_trades": int(w1["trades_closed"]),
                "w1_net_return_pct": float(w1["net_return_pct"]),
                "w1_dd_pct": float(w1["max_drawdown_pct"]),
                "w1_blocked": int(w1["signals_blocked"]),
                "w1_no_data": int(w1["signals_no_data"]),
                "w2_trades": int(w2["trades_closed"]),
                "w2_net_return_pct": float(w2["net_return_pct"]),
                "w2_dd_pct": float(w2["max_drawdown_pct"]),
                "w2_blocked": int(w2["signals_blocked"]),
                "w2_no_data": int(w2["signals_no_data"]),
                "delta_min_ret_pct": round(min_r - b_min_r, 2),
                "delta_max_dd_pct": round(max_dd - b_max_dd, 2),
            }
        )

    write_csv(output_dir / "comparison_filters.csv", comp_rows)
    write_csv(output_dir / "contrarian_results.csv", contrarian_rows)
    write_csv(output_dir / "delta_vs_baseline.csv", delta_rows)
    _write_delta_markdown(
        output_dir=output_dir,
        avail_rows=avail_rows,
        comp_rows=comp_rows,
        delta_rows=delta_rows,
        contrarian_rows=contrarian_rows,
    )

    manifest = {
        "batch_id": "lote_empirico_24_funding_oi",
        "git_commit_sha": resolve_git_commit_sha(),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "windows": [w.window_id for w in BATCH13_WINDOWS],
        "symbols_count": len(symbols),
        "champions": [c.champion_id for c in ACTIVE_CHAMPIONS],
        "coverage_summary": {
            f"{src}|{wid}|{met}": round(_mean_cov(src, wid, met), 2)
            for src in ("bitget_real", "binance_proxy")
            for wid in (W1_ID, W2_ID)
            for met in ("funding", "oi")
        },
        "counts": {
            "availability_rows": len(avail_rows),
            "comparison_rows": len(comp_rows),
            "delta_rows": len(delta_rows),
            "contrarian_rows": len(contrarian_rows),
        },
        "caveats": [
            "bitget_oi_snapshot_only: /api/v2/mix/market/open-interest é apenas snapshot atual.",
            "binance_proxy_research_only: proxy Binance Futures é apenas pesquisa de conceito "
            "e nunca aprova scanner ao vivo sem validação nos dados/paper trading da Bitget.",
            "zero_imputation: sinais sem funding/OI fechado são contados como NO_DATA.",
            "offline_backtest_lock: simulação usa `_forbid_http` (somente cache SHA-256).",
        ],
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
    )
    return manifest
