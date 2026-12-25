"""Deterministic SHA-256 verified disk storage for paper trading session snapshots."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from bitget_lab.paper.models import PaperSessionSnapshot, ReconciliationReport


def _sha256_canonical(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def save_paper_snapshot(
    snapshot: PaperSessionSnapshot,
    path: Path | str,
) -> tuple[Path, str]:
    """Persist a `PaperSessionSnapshot` to JSON with SHA-256 integrity envelope."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = snapshot.model_dump(mode="json")
    digest = _sha256_canonical(payload)
    wrapped = {"sha256": digest, "payload": payload}
    target.write_text(json.dumps(wrapped, indent=2, sort_keys=True), encoding="utf-8")
    return target, digest


def load_paper_snapshot(path: Path | str) -> PaperSessionSnapshot:
    """Load and SHA-256 verify a persisted `PaperSessionSnapshot` from disk."""
    target = Path(path)
    if not target.is_file():
        raise FileNotFoundError(f"Paper session snapshot not found: {target}")
    wrapped = json.loads(target.read_text(encoding="utf-8"))
    payload = wrapped["payload"]
    expected = wrapped.get("sha256")
    actual = _sha256_canonical(payload)
    if expected != actual:
        raise ValueError(
            f"Paper snapshot integrity check failed (SHA-256 mismatch) for {target}."
        )
    return PaperSessionSnapshot.model_validate(payload)


def save_reconciliation_report(
    report: ReconciliationReport,
    path: Path | str,
) -> Path:
    """Persist a `ReconciliationReport` to canonical JSON."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(report.model_dump(mode="json"), indent=2, sort_keys=True),
        encoding="utf-8",
    )
    return target
