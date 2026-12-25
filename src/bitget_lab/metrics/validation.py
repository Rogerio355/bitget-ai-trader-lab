"""Out-of-sample chronological dataset split, sensitivity analysis, and Monte Carlo drawdown."""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from bitget_lab.engine.types import OHLCVBar, PositionRecord
from bitget_lab.metrics.performance import PerformanceMetrics

MonteCarloMode = Literal["resample_with_replacement", "permutation"]

MONTE_CARLO_METHODOLOGY_NOTE = (
    "Trade-sequence bootstrap/Monte Carlo estimates drawdown variability only; "
    "it never replaces chronological out-of-sample validation."
)


class ChronologicalSplitConfig(BaseModel):
    """Proportions and minimum slice sizes for chronological train/validation/holdout split."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    train_ratio: float = Field(default=0.60, gt=0.0, lt=1.0)
    validation_ratio: float = Field(default=0.20, gt=0.0, lt=1.0)
    test_ratio: float = Field(default=0.20, gt=0.0, lt=1.0)
    min_bars_per_split: int = Field(default=5, ge=1)
    lock_holdout_single_use: bool = True

    @model_validator(mode="after")
    def validate_ratios_sum_to_one(self) -> ChronologicalSplitConfig:
        total = self.train_ratio + self.validation_ratio + self.test_ratio
        if abs(total - 1.0) > 1e-6:
            raise ValueError(
                f"train_ratio + validation_ratio + test_ratio must equal 1.0, got {total:.6f}."
            )
        return self


class ChronologicalDatasetSplit:
    """Chronological train/validation/holdout container protecting the final test set.

    `train_bars` and `validation_bars` are freely accessible for calibration and staged
    selection. The untouched final test slice is sealed inside `_holdout_test_bars` and
    can only be retrieved via `unlock_holdout_for_final_test()`. When
    `lock_holdout_single_use=True` (default), attempting to unlock the holdout test set
    more than once raises a `RuntimeError` to prevent iterative data snooping.
    """

    def __init__(
        self,
        *,
        train_bars: tuple[OHLCVBar, ...],
        validation_bars: tuple[OHLCVBar, ...],
        holdout_test_bars: tuple[OHLCVBar, ...],
        lock_holdout_single_use: bool = True,
    ) -> None:
        self._train_bars = train_bars
        self._validation_bars = validation_bars
        self._holdout_test_bars = holdout_test_bars
        self._lock_holdout_single_use = lock_holdout_single_use
        self._holdout_unlock_count = 0

    @property
    def train_bars(self) -> tuple[OHLCVBar, ...]:
        return self._train_bars

    @property
    def validation_bars(self) -> tuple[OHLCVBar, ...]:
        return self._validation_bars

    @property
    def calibration_bars(self) -> tuple[OHLCVBar, ...]:
        """Return `train_bars + validation_bars`, strictly excluding holdout test bars."""
        return self._train_bars + self._validation_bars

    @property
    def holdout_bars_count(self) -> int:
        return len(self._holdout_test_bars)

    @property
    def holdout_unlock_count(self) -> int:
        return self._holdout_unlock_count

    @property
    def holdout_is_untouched(self) -> bool:
        return self._holdout_unlock_count == 0

    @property
    def train_end_timestamp_ms(self) -> int:
        return self._train_bars[-1].close_timestamp_ms

    @property
    def validation_start_timestamp_ms(self) -> int:
        return self._validation_bars[0].timestamp_ms

    @property
    def validation_end_timestamp_ms(self) -> int:
        return self._validation_bars[-1].close_timestamp_ms

    @property
    def holdout_start_timestamp_ms(self) -> int:
        return self._holdout_test_bars[0].timestamp_ms

    def unlock_holdout_for_final_test(self) -> tuple[OHLCVBar, ...]:
        """Unlock and return the untouched final holdout test bars for final evaluation."""
        if self._lock_holdout_single_use and self._holdout_unlock_count >= 1:
            raise RuntimeError(
                "Final holdout test set was already unlocked once; repeated holdout "
                "evaluations violate out-of-sample integrity (data snooping)."
            )
        self._holdout_unlock_count += 1
        return self._holdout_test_bars


def split_dataset_chronologically(
    bars: Sequence[OHLCVBar],
    config: ChronologicalSplitConfig | None = None,
) -> ChronologicalDatasetSplit:
    """Split an ordered OHLCV series chronologically into train, validation, and locked holdout."""
    cfg = config or ChronologicalSplitConfig()
    n = len(bars)
    min_total = cfg.min_bars_per_split * 3
    if n < min_total:
        raise ValueError(
            f"Need at least {min_total} bars for 3 chronological splits "
            f"(min_bars_per_split={cfg.min_bars_per_split}), got {n}."
        )

    for idx in range(1, n):
        if bars[idx].timestamp_ms < bars[idx - 1].close_timestamp_ms:
            raise ValueError(
                f"Bars must be strictly chronological and non-overlapping at index {idx}."
            )

    train_end = max(cfg.min_bars_per_split, int(round(n * cfg.train_ratio)))
    val_len = max(cfg.min_bars_per_split, int(round(n * cfg.validation_ratio)))
    val_end = train_end + val_len

    if n - val_end < cfg.min_bars_per_split:
        val_end = n - cfg.min_bars_per_split
        if val_end - train_end < cfg.min_bars_per_split:
            train_end = val_end - cfg.min_bars_per_split

    train_slice = tuple(bars[:train_end])
    val_slice = tuple(bars[train_end:val_end])
    test_slice = tuple(bars[val_end:])

    if (
        len(train_slice) < cfg.min_bars_per_split
        or len(val_slice) < cfg.min_bars_per_split
        or len(test_slice) < cfg.min_bars_per_split
    ):
        raise ValueError("Unable to satisfy min_bars_per_split across train/validation/test.")

    if train_slice[-1].close_timestamp_ms > val_slice[0].timestamp_ms:
        raise ValueError("Temporal overlap detected between train and validation slices.")
    if val_slice[-1].close_timestamp_ms > test_slice[0].timestamp_ms:
        raise ValueError("Temporal overlap detected between validation and holdout test slices.")

    return ChronologicalDatasetSplit(
        train_bars=train_slice,
        validation_bars=val_slice,
        holdout_test_bars=test_slice,
        lock_holdout_single_use=cfg.lock_holdout_single_use,
    )


class NeighborEvaluationPoint(BaseModel):
    """Performance summary of one neighboring parameter configuration."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    label: str
    net_return_pct: float
    expectancy_usdt: float
    expectancy_r: float
    profit_factor: float | None
    trades_total: int


class SensitivityAnalysisResult(BaseModel):
    """Result of local parameter neighborhood stability / overfitting peak detection."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    center_label: str
    neighbors_count: int = Field(ge=1)
    center_expectancy_r: float
    neighbor_mean_expectancy_r: float
    neighbor_min_expectancy_r: float
    center_net_return_pct: float
    neighbor_mean_net_return_pct: float
    positive_neighbors_ratio: float = Field(ge=0.0, le=1.0)
    stability_ratio: float
    is_isolated_peak: bool
    diagnosis: str
    neighbors: tuple[NeighborEvaluationPoint, ...]


def analyze_parameter_sensitivity(
    *,
    center_label: str,
    center_metrics: PerformanceMetrics,
    neighbors: Sequence[tuple[str, PerformanceMetrics]],
    min_positive_neighbors_ratio: float = 0.50,
    max_cliff_drop_ratio: float = 0.60,
) -> SensitivityAnalysisResult:
    """Detect whether a candidate sits on a stable plateau or an isolated overfitting spike."""
    if not neighbors:
        raise ValueError("At least one neighboring parameter evaluation is required.")
    if not (0.0 <= min_positive_neighbors_ratio <= 1.0):
        raise ValueError("min_positive_neighbors_ratio must be within [0, 1].")
    if not (0.0 < max_cliff_drop_ratio <= 1.0):
        raise ValueError("max_cliff_drop_ratio must be within (0, 1].")

    pts = tuple(
        NeighborEvaluationPoint(
            label=lbl,
            net_return_pct=m.net_return_pct,
            expectancy_usdt=m.expectancy_usdt,
            expectancy_r=m.expectancy_r,
            profit_factor=m.profit_factor,
            trades_total=m.trades_total,
        )
        for lbl, m in neighbors
    )

    n = len(pts)
    mean_exp_r = sum(p.expectancy_r for p in pts) / n
    min_exp_r = min(p.expectancy_r for p in pts)
    mean_ret_pct = sum(p.net_return_pct for p in pts) / n
    pos_count = sum(1 for p in pts if p.expectancy_usdt > 0.0 and p.net_return_pct > 0.0)
    pos_ratio = pos_count / n

    c_exp_r = center_metrics.expectancy_r
    if c_exp_r > 1e-9:
        stability = mean_exp_r / c_exp_r
    elif center_metrics.net_return_pct > 1e-9:
        stability = mean_ret_pct / center_metrics.net_return_pct
    else:
        stability = 0.0

    min_retained = 1.0 - max_cliff_drop_ratio
    center_is_positive = (
        center_metrics.expectancy_usdt > 0.0 and center_metrics.net_return_pct > 0.0
    )
    is_peak = bool(
        center_is_positive
        and (pos_ratio < min_positive_neighbors_ratio or stability < min_retained)
    )

    if not center_is_positive:
        diag = "Center configuration itself is non-positive after costs."
    elif is_peak:
        diag = (
            f"Isolated performance spike detected (positive_neighbors={pos_ratio:.2f}, "
            f"stability_ratio={stability:.2f}): high overfitting risk."
        )
    else:
        diag = (
            f"Stable parameter plateau (positive_neighbors={pos_ratio:.2f}, "
            f"stability_ratio={stability:.2f})."
        )

    return SensitivityAnalysisResult(
        center_label=center_label,
        neighbors_count=n,
        center_expectancy_r=c_exp_r,
        neighbor_mean_expectancy_r=mean_exp_r,
        neighbor_min_expectancy_r=min_exp_r,
        center_net_return_pct=center_metrics.net_return_pct,
        neighbor_mean_net_return_pct=mean_ret_pct,
        positive_neighbors_ratio=pos_ratio,
        stability_ratio=stability,
        is_isolated_peak=is_peak,
        diagnosis=diag,
        neighbors=pts,
    )


class MonteCarloDrawdownResult(BaseModel):
    """Empirical drawdown distribution from bootstrap/Monte Carlo trade-order simulations."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    mode: MonteCarloMode
    simulations_count: int = Field(ge=1)
    trades_count: int = Field(ge=0)
    seed: int
    initial_capital_usdt: float = Field(gt=0.0)
    max_acceptable_drawdown_pct: float = Field(gt=0.0)

    dd_pct_mean: float = Field(ge=0.0)
    dd_pct_p50: float = Field(ge=0.0)
    dd_pct_p90: float = Field(ge=0.0)
    dd_pct_p95: float = Field(ge=0.0)
    dd_pct_p99: float = Field(ge=0.0)
    dd_pct_worst: float = Field(ge=0.0)

    dd_usdt_p50: float = Field(ge=0.0)
    dd_usdt_p95: float = Field(ge=0.0)
    dd_usdt_worst: float = Field(ge=0.0)

    breach_probability_pct: float = Field(ge=0.0, le=100.0)
    ruin_probability_pct: float = Field(ge=0.0, le=100.0)
    net_return_p05_usdt: float
    net_return_p50_usdt: float
    methodology_note: str = MONTE_CARLO_METHODOLOGY_NOTE


def _percentile(sorted_vals: Sequence[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    weight = pos - lo
    return sorted_vals[lo] * (1.0 - weight) + sorted_vals[hi] * weight


def bootstrap_trade_drawdown(
    trade_net_pnls_usdt: Sequence[float],
    *,
    initial_capital_usdt: float,
    n_simulations: int = 500,
    seed: int = 42,
    mode: MonteCarloMode = "resample_with_replacement",
    max_acceptable_drawdown_pct: float = 25.0,
) -> MonteCarloDrawdownResult:
    """Estimate drawdown variability across resampled or permuted trade sequences."""
    if initial_capital_usdt <= 0.0 or not math.isfinite(initial_capital_usdt):
        raise ValueError("initial_capital_usdt must be finite and > 0.")
    if n_simulations < 1:
        raise ValueError("n_simulations must be >= 1.")
    if max_acceptable_drawdown_pct <= 0.0:
        raise ValueError("max_acceptable_drawdown_pct must be > 0.")

    pnls = [float(x) for x in trade_net_pnls_usdt]
    k = len(pnls)
    if k == 0:
        return MonteCarloDrawdownResult(
            mode=mode,
            simulations_count=n_simulations,
            trades_count=0,
            seed=seed,
            initial_capital_usdt=initial_capital_usdt,
            max_acceptable_drawdown_pct=max_acceptable_drawdown_pct,
            dd_pct_mean=0.0,
            dd_pct_p50=0.0,
            dd_pct_p90=0.0,
            dd_pct_p95=0.0,
            dd_pct_p99=0.0,
            dd_pct_worst=0.0,
            dd_usdt_p50=0.0,
            dd_usdt_p95=0.0,
            dd_usdt_worst=0.0,
            breach_probability_pct=0.0,
            ruin_probability_pct=0.0,
            net_return_p05_usdt=0.0,
            net_return_p50_usdt=0.0,
        )

    rng = random.Random(seed)
    dd_pcts: list[float] = []
    dd_usdts: list[float] = []
    net_returns: list[float] = []
    breaches = 0
    ruins = 0

    for _ in range(n_simulations):
        if mode == "resample_with_replacement":
            seq = [pnls[rng.randrange(k)] for _ in range(k)]
        else:
            seq = list(pnls)
            rng.shuffle(seq)

        eq = initial_capital_usdt
        peak = initial_capital_usdt
        max_dd_usdt = 0.0
        max_dd_pct = 0.0
        ruined = False

        for delta in seq:
            eq += delta
            if eq <= 0.0:
                eq = 0.0
                ruined = True
            if eq > peak:
                peak = eq
            else:
                dd_u = peak - eq
                dd_p = (dd_u / peak * 100.0) if peak > 0.0 else 100.0
                if dd_u > max_dd_usdt:
                    max_dd_usdt = dd_u
                if dd_p > max_dd_pct:
                    max_dd_pct = dd_p
            if ruined:
                break

        dd_pcts.append(max_dd_pct)
        dd_usdts.append(max_dd_usdt)
        net_returns.append(eq - initial_capital_usdt)
        if max_dd_pct > max_acceptable_drawdown_pct:
            breaches += 1
        if ruined:
            ruins += 1

    dd_pcts.sort()
    dd_usdts.sort()
    net_returns.sort()

    return MonteCarloDrawdownResult(
        mode=mode,
        simulations_count=n_simulations,
        trades_count=k,
        seed=seed,
        initial_capital_usdt=initial_capital_usdt,
        max_acceptable_drawdown_pct=max_acceptable_drawdown_pct,
        dd_pct_mean=sum(dd_pcts) / n_simulations,
        dd_pct_p50=_percentile(dd_pcts, 0.50),
        dd_pct_p90=_percentile(dd_pcts, 0.90),
        dd_pct_p95=_percentile(dd_pcts, 0.95),
        dd_pct_p99=_percentile(dd_pcts, 0.99),
        dd_pct_worst=dd_pcts[-1],
        dd_usdt_p50=_percentile(dd_usdts, 0.50),
        dd_usdt_p95=_percentile(dd_usdts, 0.95),
        dd_usdt_worst=dd_usdts[-1],
        breach_probability_pct=(breaches / n_simulations) * 100.0,
        ruin_probability_pct=(ruins / n_simulations) * 100.0,
        net_return_p05_usdt=_percentile(net_returns, 0.05),
        net_return_p50_usdt=_percentile(net_returns, 0.50),
    )


def bootstrap_positions_drawdown(
    positions: Sequence[PositionRecord],
    *,
    initial_capital_usdt: float,
    n_simulations: int = 500,
    seed: int = 42,
    mode: MonteCarloMode = "resample_with_replacement",
    max_acceptable_drawdown_pct: float = 25.0,
) -> MonteCarloDrawdownResult:
    """Convenience wrapper running `bootstrap_trade_drawdown` on closed `PositionRecord`s."""
    closed_pnls = [p.net_pnl_usdt for p in positions if not p.is_open]
    return bootstrap_trade_drawdown(
        closed_pnls,
        initial_capital_usdt=initial_capital_usdt,
        n_simulations=n_simulations,
        seed=seed,
        mode=mode,
        max_acceptable_drawdown_pct=max_acceptable_drawdown_pct,
    )
