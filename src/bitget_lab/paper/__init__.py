"""Read-only paper trading validation, deterministic snapshots, and divergence reporting."""

from bitget_lab.paper.models import (
    DivergenceRecord,
    ObservedMarketSnapshot,
    PaperEvent,
    PaperEventType,
    PaperSessionSnapshot,
    PaperTradingConfig,
    ReconciliationKind,
    ReconciliationReport,
)
from bitget_lab.paper.runner import PaperTradingSession
from bitget_lab.paper.storage import (
    load_paper_snapshot,
    save_paper_snapshot,
    save_reconciliation_report,
)

__all__ = [
    "DivergenceRecord",
    "ObservedMarketSnapshot",
    "PaperEvent",
    "PaperEventType",
    "PaperSessionSnapshot",
    "PaperTradingConfig",
    "PaperTradingSession",
    "ReconciliationKind",
    "ReconciliationReport",
    "load_paper_snapshot",
    "save_paper_snapshot",
    "save_reconciliation_report",
]
