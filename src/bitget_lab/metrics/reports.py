"""Reproducible CSV and JSON report models and exporter for baseline backtest batches."""

from __future__ import annotations

import csv
import hashlib
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from bitget_lab.metrics.performance import PerformanceMetrics

RunRowStatus = Literal["executed", "failed", "discarded"]

CSV_COLUMNS: tuple[str, ...] = (
    "run_id",
    "git_commit_sha",
    "data_source",
    "symbol",
    "timeframe",
    "htf_timeframe",
    "profile_id",
    "profile_is_fictitious_sampling",
    "strategy_id",
    "strategy_name",
    "family",
    "timeframe_scope",
    "side_mode",
    "status",
    "status_reason",
    "trades_total",
    "win_rate_pct",
    "net_return_usdt",
    "net_return_pct",
    "gross_return_usdt",
    "total_fees_usdt",
    "total_slippage_spread_usdt",
    "total_funding_pnl_usdt",
    "profit_factor",
    "profit_factor_infinite",
    "expectancy_usdt",
    "expectancy_r",
    "max_drawdown_usdt",
    "max_drawdown_pct",
    "max_drawdown_duration_bars",
    "sharpe_ratio",
    "sortino_ratio",
    "trades_per_month",
    "exposure_pct",
    "avg_mae_usdt",
    "max_mae_usdt",
    "avg_mfe_usdt",
    "max_mfe_usdt",
    "ambiguous_bars_count",
    "insufficient_evidence",
)


class RunMetadata(BaseModel):
    """Provenance metadata required to reproduce any batch backtest report."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str = Field(min_length=1)
    generated_at_utc: str = Field(min_length=1)
    git_commit_sha: str = Field(min_length=1)
    repository: Literal["bitget-ai-trader-lab"] = "bitget-ai-trader-lab"
    live_trading_enabled: Literal[False] = False
    data_source: str = Field(min_length=1)
    symbol: str = Field(min_length=2)
    timeframe: str = Field(min_length=2)
    htf_timeframe: str | None = None
    start_timestamp_ms: int | None = None
    end_timestamp_ms: int | None = None
    bars_count: int = Field(ge=0)
    profile_id: str = Field(min_length=1)
    profile_is_fictitious_sampling: bool
    parameters_hash: str = Field(min_length=8)


class BatchExecutionCounts(BaseModel):
    """Explicit accounting of planned, executed, failed, and discarded configurations."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    planned: int = Field(ge=0)
    executed: int = Field(ge=0)
    failed: int = Field(ge=0)
    discarded: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_accounting_identity(self) -> BatchExecutionCounts:
        if self.planned != (self.executed + self.failed + self.discarded):
            raise ValueError(
                f"Batch accounting mismatch: planned={self.planned} != "
                f"executed({self.executed}) + failed({self.failed}) + discarded({self.discarded})."
            )
        return self


class BacktestRunRow(BaseModel):
    """Single strategy/side configuration result row in a batch report."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    strategy_id: str = Field(min_length=3)
    strategy_name: str = Field(min_length=1)
    family: str = Field(min_length=1)
    timeframe_scope: str = Field(min_length=1)
    side_mode: Literal["LONG", "SHORT", "LONG_AND_SHORT"]
    timeframe: str = Field(min_length=2)
    htf_timeframe: str | None = None
    symbol: str = Field(min_length=2)
    profile_id: str = Field(min_length=1)
    status: RunRowStatus
    status_reason: str = ""
    parameters: dict[str, Any] = Field(default_factory=dict)
    metrics: PerformanceMetrics | None = None


class BatchBacktestReport(BaseModel):
    """Complete reproducible batch baseline report ready for JSON and CSV export."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    metadata: RunMetadata
    counts: BatchExecutionCounts
    rows: tuple[BacktestRunRow, ...]


def resolve_git_commit_sha(repo_dir: Path | None = None) -> str:
    """Resolve current Git HEAD SHA safely, returning 'unknown' if unavailable."""
    target = repo_dir or Path(__file__).resolve().parents[3]
    try:
        out = subprocess.check_output(
            ["git", "-C", str(target), "rev-parse", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        ).strip()
        return out if out else "unknown"
    except Exception:
        return "unknown"


def compute_parameters_hash(payload: dict[str, Any]) -> str:
    """Compute a deterministic short SHA-256 hash of a configuration dictionary."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()[:16]


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def export_batch_report(
    report: BatchBacktestReport,
    output_dir: Path | str,
    prefix: str = "baseline_batch",
) -> tuple[Path, Path]:
    """Export a `BatchBacktestReport` to deterministic JSON and CSV files.

    Returns `(json_path, csv_path)`.
    """
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{prefix}_{report.metadata.run_id}"
    json_path = out_dir / f"{stem}.json"
    csv_path = out_dir / f"{stem}.csv"

    json_path.write_text(
        json.dumps(report.model_dump(mode="json"), indent=2, sort_keys=True),
        encoding="utf-8",
    )

    meta = report.metadata
    with csv_path.open("w", encoding="utf-8", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=list(CSV_COLUMNS))
        writer.writeheader()
        for row in report.rows:
            m = row.metrics
            writer.writerow(
                {
                    "run_id": meta.run_id,
                    "git_commit_sha": meta.git_commit_sha,
                    "data_source": meta.data_source,
                    "symbol": row.symbol,
                    "timeframe": row.timeframe,
                    "htf_timeframe": row.htf_timeframe or "",
                    "profile_id": row.profile_id,
                    "profile_is_fictitious_sampling": meta.profile_is_fictitious_sampling,
                    "strategy_id": row.strategy_id,
                    "strategy_name": row.strategy_name,
                    "family": row.family,
                    "timeframe_scope": row.timeframe_scope,
                    "side_mode": row.side_mode,
                    "status": row.status,
                    "status_reason": row.status_reason,
                    "trades_total": m.trades_total if m else "",
                    "win_rate_pct": f"{m.win_rate_pct:.4f}" if m else "",
                    "net_return_usdt": f"{m.net_return_usdt:.6f}" if m else "",
                    "net_return_pct": f"{m.net_return_pct:.4f}" if m else "",
                    "gross_return_usdt": f"{m.gross_return_usdt:.6f}" if m else "",
                    "total_fees_usdt": f"{m.total_fees_usdt:.6f}" if m else "",
                    "total_slippage_spread_usdt": (
                        f"{m.total_slippage_spread_usdt:.6f}" if m else ""
                    ),
                    "total_funding_pnl_usdt": f"{m.total_funding_pnl_usdt:.6f}" if m else "",
                    "profit_factor": (
                        f"{m.profit_factor:.4f}" if (m and m.profit_factor is not None) else ""
                    ),
                    "profit_factor_infinite": m.profit_factor_infinite if m else "",
                    "expectancy_usdt": f"{m.expectancy_usdt:.6f}" if m else "",
                    "expectancy_r": f"{m.expectancy_r:.4f}" if m else "",
                    "max_drawdown_usdt": f"{m.max_drawdown_usdt:.6f}" if m else "",
                    "max_drawdown_pct": f"{m.max_drawdown_pct:.4f}" if m else "",
                    "max_drawdown_duration_bars": m.max_drawdown_duration_bars if m else "",
                    "sharpe_ratio": (
                        f"{m.sharpe_ratio:.4f}" if (m and m.sharpe_ratio is not None) else ""
                    ),
                    "sortino_ratio": (
                        f"{m.sortino_ratio:.4f}" if (m and m.sortino_ratio is not None) else ""
                    ),
                    "trades_per_month": f"{m.trades_per_month:.4f}" if m else "",
                    "exposure_pct": f"{m.exposure_pct:.4f}" if m else "",
                    "avg_mae_usdt": f"{m.avg_mae_usdt:.6f}" if m else "",
                    "max_mae_usdt": f"{m.max_mae_usdt:.6f}" if m else "",
                    "avg_mfe_usdt": f"{m.avg_mfe_usdt:.6f}" if m else "",
                    "max_mfe_usdt": f"{m.max_mfe_usdt:.6f}" if m else "",
                    "ambiguous_bars_count": m.ambiguous_bars_count if m else "",
                    "insufficient_evidence": m.insufficient_evidence if m else "",
                }
            )

    return json_path, csv_path
