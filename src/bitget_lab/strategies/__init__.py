"""Causal strategy signal generators (122 templates) and batch baseline backtest runner."""

from bitget_lab.strategies.baseline_runner import BaselineBatchConfig, BaselineBatchRunner
from bitget_lab.strategies.signals import (
    SideMode,
    default_parameters_for_strategy,
    generate_strategy_signals,
)

__all__ = [
    "BaselineBatchConfig",
    "BaselineBatchRunner",
    "SideMode",
    "default_parameters_for_strategy",
    "generate_strategy_signals",
]
