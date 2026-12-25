"""Causal strategy signal generators, confluence filters, staged optimizer, and walk-forward."""

from bitget_lab.strategies.baseline_runner import BaselineBatchConfig, BaselineBatchRunner
from bitget_lab.strategies.filters import (
    ALL_SINGLE_FILTERS,
    FilterArmSpec,
    FilterName,
    apply_confluence_filters,
)
from bitget_lab.strategies.signals import (
    SideMode,
    default_parameters_for_strategy,
    generate_strategy_signals,
)
from bitget_lab.strategies.staged_optimizer import (
    FilterArmEvaluation,
    LockedHoldoutEvaluation,
    StagedOptimizationConfig,
    StagedOptimizationReport,
    StagedOptimizer,
    StopExitCandidate,
    default_staged_stop_exit_candidates,
    simulate_subwindow_causally,
)
from bitget_lab.strategies.walk_forward import (
    WalkForwardCandidate,
    WalkForwardConfig,
    WalkForwardReport,
    WalkForwardRunner,
    WalkForwardWindowResult,
    default_walk_forward_candidates,
)

__all__ = [
    "ALL_SINGLE_FILTERS",
    "BaselineBatchConfig",
    "BaselineBatchRunner",
    "FilterArmEvaluation",
    "FilterArmSpec",
    "FilterName",
    "LockedHoldoutEvaluation",
    "SideMode",
    "StagedOptimizationConfig",
    "StagedOptimizationReport",
    "StagedOptimizer",
    "StopExitCandidate",
    "WalkForwardCandidate",
    "WalkForwardConfig",
    "WalkForwardReport",
    "WalkForwardRunner",
    "WalkForwardWindowResult",
    "apply_confluence_filters",
    "default_parameters_for_strategy",
    "default_staged_stop_exit_candidates",
    "default_walk_forward_candidates",
    "generate_strategy_signals",
    "simulate_subwindow_causally",
]
