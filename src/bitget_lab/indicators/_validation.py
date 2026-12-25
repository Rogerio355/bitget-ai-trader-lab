"""Shared validation helpers for pure causal technical indicators."""

from __future__ import annotations

import math
from collections.abc import Sequence

NAN: float = math.nan


def to_floats(values: Sequence[float]) -> list[float]:
    """Convert any numeric sequence into a plain list of Python floats."""
    return [float(v) for v in values]


def validate_period(period: int, name: str = "period", minimum: int = 1) -> int:
    """Validate that a period parameter is an integer >= minimum."""
    if isinstance(period, bool) or not isinstance(period, int) or period < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}, got {period!r}.")
    return period


def validate_positive_float(value: float, name: str) -> float:
    """Validate that a numeric parameter is finite and strictly positive."""
    val = float(value)
    if not math.isfinite(val) or val <= 0.0:
        raise ValueError(f"{name} must be a finite number > 0, got {value!r}.")
    return val


def validate_same_length(**series: Sequence[float]) -> int:
    """Ensure all input series share the exact same length and return that length."""
    lengths = {name: len(seq) for name, seq in series.items()}
    unique_lengths = set(lengths.values())
    if len(unique_lengths) > 1:
        raise ValueError(f"All input series must have the same length, got {lengths}.")
    return next(iter(unique_lengths)) if unique_lengths else 0


def is_finite(value: float) -> bool:
    """Return True when value is neither NaN nor infinite."""
    return math.isfinite(value)
