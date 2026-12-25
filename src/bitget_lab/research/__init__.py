"""Research orchestration scripts (read-only public data; live trading permanently disabled)."""

from bitget_lab.research.first_batch import (
    FirstBatchSettings,
    run_first_empirical_batch,
    simulate_candidate,
)

__all__ = ["FirstBatchSettings", "run_first_empirical_batch", "simulate_candidate"]
