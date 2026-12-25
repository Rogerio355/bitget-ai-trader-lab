"""Research orchestration scripts (read-only public data; live trading permanently disabled)."""

from bitget_lab.research.first_batch import (
    FirstBatchSettings,
    run_first_empirical_batch,
    simulate_candidate,
)
from bitget_lab.research.holdout_batch1 import (
    FROZEN_CANDIDATES,
    HoldoutFinalSettings,
    run_holdout_final_evaluation,
)
from bitget_lab.research.robustness_batch1 import (
    RobustnessSettings,
    run_robustness_validation,
)

__all__ = [
    "FROZEN_CANDIDATES",
    "FirstBatchSettings",
    "HoldoutFinalSettings",
    "RobustnessSettings",
    "run_first_empirical_batch",
    "run_holdout_final_evaluation",
    "run_robustness_validation",
    "simulate_candidate",
]
