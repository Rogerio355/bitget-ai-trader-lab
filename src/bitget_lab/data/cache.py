"""Reproducible local JSON cache for normalized Bitget market data, funding, and specs."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from bitget_lab.engine.types import FundingEvent, OHLCVBar
from bitget_lab.risk.contracts import ContractSpec


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class MarketDataCache:
    """Deterministic file-based cache avoiding redundant Bitget API downloads."""

    def __init__(self, root_dir: Path | str) -> None:
        self.root_dir = Path(root_dir)
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def _safe_segment(self, value: str) -> str:
        return "".join(ch if (ch.isalnum() or ch in ("_", "-", ".")) else "_" for ch in value)

    def candles_path(
        self,
        *,
        symbol: str,
        timeframe: str,
        kind: str,
        start_ms: int,
        end_ms: int,
    ) -> Path:
        sym = self._safe_segment(symbol.upper())
        tf = self._safe_segment(timeframe)
        k = self._safe_segment(kind)
        return self.root_dir / "candles" / sym / f"{sym}_{tf}_{k}_{start_ms}_{end_ms}.json"

    def funding_path(self, *, symbol: str, start_ms: int, end_ms: int) -> Path:
        sym = self._safe_segment(symbol.upper())
        return self.root_dir / "funding" / sym / f"{sym}_funding_{start_ms}_{end_ms}.json"

    def contracts_path(self, *, product_type: str = "USDT-FUTURES") -> Path:
        pt = self._safe_segment(product_type.upper())
        return self.root_dir / "contracts" / f"{pt}_contracts.json"

    def _write_json(self, path: Path, payload: dict[str, Any]) -> str:
        path.parent.mkdir(parents=True, exist_ok=True)
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        digest = _sha256_bytes(canonical)
        wrapped = {"sha256": digest, "payload": payload}
        path.write_text(
            json.dumps(wrapped, sort_keys=True, indent=2),
            encoding="utf-8",
        )
        return digest

    def _read_json(self, path: Path) -> dict[str, Any] | None:
        if not path.is_file():
            return None
        wrapped = json.loads(path.read_text(encoding="utf-8"))
        payload = wrapped["payload"]
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if wrapped.get("sha256") != _sha256_bytes(canonical):
            raise ValueError(f"Cache integrity check failed (SHA-256 mismatch) for {path}.")
        return payload

    def save_candles(
        self,
        *,
        symbol: str,
        timeframe: str,
        kind: str,
        start_ms: int,
        end_ms: int,
        bars: Sequence[OHLCVBar],
        source: str = "bitget_public_v2",
    ) -> tuple[Path, str]:
        """Persist normalized OHLCV bars to cache and return `(path, sha256)`."""
        path = self.candles_path(
            symbol=symbol, timeframe=timeframe, kind=kind, start_ms=start_ms, end_ms=end_ms
        )
        payload = {
            "source": source,
            "symbol": symbol.upper(),
            "timeframe": timeframe,
            "kind": kind,
            "start_ms": start_ms,
            "end_ms": end_ms,
            "timezone": "UTC",
            "bars": [asdict(b) for b in bars],
        }
        digest = self._write_json(path, payload)
        return path, digest

    def load_candles(
        self,
        *,
        symbol: str,
        timeframe: str,
        kind: str,
        start_ms: int,
        end_ms: int,
    ) -> tuple[OHLCVBar, ...] | None:
        """Load cached OHLCV bars if present and intact, else return None."""
        path = self.candles_path(
            symbol=symbol, timeframe=timeframe, kind=kind, start_ms=start_ms, end_ms=end_ms
        )
        payload = self._read_json(path)
        if payload is None:
            return None
        return tuple(OHLCVBar(**row) for row in payload["bars"])

    def save_funding(
        self,
        *,
        symbol: str,
        start_ms: int,
        end_ms: int,
        events: Sequence[FundingEvent],
        source: str = "bitget_public_v2",
    ) -> tuple[Path, str]:
        """Persist normalized historical funding events to cache."""
        path = self.funding_path(symbol=symbol, start_ms=start_ms, end_ms=end_ms)
        payload = {
            "source": source,
            "symbol": symbol.upper(),
            "start_ms": start_ms,
            "end_ms": end_ms,
            "timezone": "UTC",
            "events": [asdict(e) for e in events],
        }
        digest = self._write_json(path, payload)
        return path, digest

    def load_funding(
        self,
        *,
        symbol: str,
        start_ms: int,
        end_ms: int,
    ) -> tuple[FundingEvent, ...] | None:
        """Load cached funding events if present and intact, else return None."""
        path = self.funding_path(symbol=symbol, start_ms=start_ms, end_ms=end_ms)
        payload = self._read_json(path)
        if payload is None:
            return None
        return tuple(FundingEvent(**row) for row in payload["events"])

    def save_contracts(
        self,
        *,
        contracts: Sequence[ContractSpec],
        product_type: str = "USDT-FUTURES",
        source: str = "bitget_public_v2",
    ) -> tuple[Path, str]:
        """Persist normalized contract specifications to cache."""
        path = self.contracts_path(product_type=product_type)
        payload = {
            "source": source,
            "product_type": product_type.upper(),
            "contracts": [c.model_dump(mode="json") for c in contracts],
        }
        digest = self._write_json(path, payload)
        return path, digest

    def load_contracts(
        self,
        *,
        product_type: str = "USDT-FUTURES",
    ) -> tuple[ContractSpec, ...] | None:
        """Load cached contract specs if present and intact, else return None."""
        path = self.contracts_path(product_type=product_type)
        payload = self._read_json(path)
        if payload is None:
            return None
        return tuple(ContractSpec.model_validate(row) for row in payload["contracts"])
