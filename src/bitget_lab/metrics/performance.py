"""Net performance metrics, drawdown duration, Sharpe/Sortino, and LONG/SHORT breakdown."""

from __future__ import annotations

import math
from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, Field

from bitget_lab.catalog.models import TradeSide
from bitget_lab.data.quality import TIMEFRAME_MINUTES
from bitget_lab.engine.types import PositionRecord, SimulationResult

MINUTES_PER_YEAR = 365.0 * 24.0 * 60.0
MINUTES_PER_MONTH = 30.0 * 24.0 * 60.0


class PerformanceMetrics(BaseModel):
    """Complete net performance metrics after fees, slippage/spread, and funding."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    side_scope: str = Field(min_length=1)
    trades_total: int = Field(ge=0)
    open_trades_remaining: int = Field(ge=0)
    winning_trades: int = Field(ge=0)
    losing_trades: int = Field(ge=0)
    breakeven_trades: int = Field(ge=0)
    win_rate_pct: float = Field(ge=0.0, le=100.0)

    net_return_usdt: float
    net_return_pct: float
    gross_return_usdt: float
    total_fees_usdt: float = Field(ge=0.0)
    total_slippage_spread_usdt: float = Field(ge=0.0)
    total_funding_pnl_usdt: float

    profit_factor: float | None
    profit_factor_infinite: bool
    expectancy_usdt: float
    expectancy_r: float

    max_drawdown_usdt: float = Field(ge=0.0)
    max_drawdown_pct: float = Field(ge=0.0)
    max_drawdown_duration_bars: int = Field(ge=0)

    sharpe_ratio: float | None
    sortino_ratio: float | None
    annualization_convention: str

    trades_per_month: float = Field(ge=0.0)
    exposure_pct: float = Field(ge=0.0, le=100.0)
    avg_mae_usdt: float = Field(ge=0.0)
    max_mae_usdt: float = Field(ge=0.0)
    avg_mfe_usdt: float = Field(ge=0.0)
    max_mfe_usdt: float = Field(ge=0.0)

    ambiguous_bars_count: int = Field(ge=0)
    min_trades_threshold: int = Field(ge=1)
    insufficient_evidence: bool


class SideBreakdownMetrics(BaseModel):
    """Separate LONG, SHORT, and COMBINED net performance metrics."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    combined: PerformanceMetrics
    long_only: PerformanceMetrics
    short_only: PerformanceMetrics


def _compute_drawdown_from_curve(equity_curve: Sequence[float]) -> tuple[float, float, int]:
    """Return `(max_dd_usdt, max_dd_pct, max_dd_duration_bars)` from an equity series."""
    if not equity_curve:
        return 0.0, 0.0, 0

    peak = equity_curve[0]
    max_dd_usdt = 0.0
    max_dd_pct = 0.0
    current_dur = 0
    max_dur = 0

    for eq in equity_curve:
        if eq >= peak:
            peak = eq
            current_dur = 0
        else:
            dd_usdt = peak - eq
            dd_pct = (dd_usdt / peak * 100.0) if peak > 0.0 else 0.0
            if dd_usdt > max_dd_usdt:
                max_dd_usdt = dd_usdt
            if dd_pct > max_dd_pct:
                max_dd_pct = dd_pct
            current_dur += 1
            if current_dur > max_dur:
                max_dur = current_dur

    return max_dd_usdt, max_dd_pct, max_dur


def _compute_sharpe_sortino(
    equity_curve: Sequence[float],
    bars_per_year: float,
) -> tuple[float | None, float | None]:
    """Compute annualized Sharpe and Sortino ratios from bar-to-bar equity returns."""
    if len(equity_curve) < 3:
        return None, None

    returns: list[float] = []
    for idx in range(1, len(equity_curve)):
        prev_eq = equity_curve[idx - 1]
        curr_eq = equity_curve[idx]
        if prev_eq > 0.0 and math.isfinite(prev_eq) and math.isfinite(curr_eq):
            returns.append((curr_eq - prev_eq) / prev_eq)

    n = len(returns)
    if n < 2:
        return None, None

    mean_ret = sum(returns) / n
    var = sum((r - mean_ret) ** 2 for r in returns) / (n - 1)
    std = math.sqrt(var)

    ann_factor = math.sqrt(bars_per_year)
    sharpe = (mean_ret / std) * ann_factor if std > 1e-12 else None

    downside_sq = [min(0.0, r) ** 2 for r in returns]
    downside_dev = math.sqrt(sum(downside_sq) / n)
    sortino = (mean_ret / downside_dev) * ann_factor if downside_dev > 1e-12 else None

    return sharpe, sortino


def _build_filtered_equity_curve(
    initial_capital: float,
    positions: Sequence[PositionRecord],
    bars_count: int,
) -> list[float]:
    """Reconstruct realized bar-by-bar equity curve for a side-filtered trade subset."""
    if bars_count <= 0:
        return []
    pnl_by_bar: dict[int, float] = {}
    for pos in positions:
        if not pos.is_open and pos.exit_bar is not None:
            pnl_by_bar[pos.exit_bar] = pnl_by_bar.get(pos.exit_bar, 0.0) + pos.net_pnl_usdt

    curve: list[float] = []
    running = initial_capital
    for idx in range(bars_count):
        running += pnl_by_bar.get(idx, 0.0)
        curve.append(running)
    return curve


def _compute_exposure_pct(positions: Sequence[PositionRecord], bars_count: int) -> float:
    """Compute percentage of bars where at least one position in `positions` was open."""
    if bars_count <= 0 or not positions:
        return 0.0
    exposed_bars: set[int] = set()
    for pos in positions:
        start = max(0, pos.entry_bar)
        end = pos.exit_bar if pos.exit_bar is not None else (bars_count - 1)
        for b in range(start, min(bars_count, end + 1)):
            exposed_bars.add(b)
    return (len(exposed_bars) / bars_count) * 100.0


def compute_performance_metrics(
    result: SimulationResult,
    *,
    timeframe: str,
    bars_count: int,
    side_filter: TradeSide | None = None,
    min_trades_threshold: int = 30,
) -> PerformanceMetrics:
    """Compute complete net performance metrics for a simulation result (or side slice)."""
    if timeframe not in TIMEFRAME_MINUTES:
        raise ValueError(f"Unsupported timeframe for metrics annualization: {timeframe!r}.")
    if min_trades_threshold < 1:
        raise ValueError("min_trades_threshold must be >= 1.")

    tf_minutes = float(TIMEFRAME_MINUTES[timeframe])
    bars_per_year = MINUTES_PER_YEAR / tf_minutes
    ann_convention = (
        f"bar_close_returns_annualized_crypto_24_7(bars_per_year={bars_per_year:.2f}, rf=0.0)"
    )

    scoped_positions = (
        result.positions
        if side_filter is None
        else tuple(p for p in result.positions if p.side == side_filter)
    )
    closed_positions = [p for p in scoped_positions if not p.is_open]
    open_remaining = len(scoped_positions) - len(closed_positions)

    trades_total = len(closed_positions)
    wins = [p for p in closed_positions if p.net_pnl_usdt > 0.0]
    losses = [p for p in closed_positions if p.net_pnl_usdt < 0.0]
    breakevens = trades_total - len(wins) - len(losses)
    win_rate_pct = (len(wins) / trades_total * 100.0) if trades_total > 0 else 0.0

    net_return_usdt = sum(p.net_pnl_usdt for p in closed_positions)
    net_return_pct = (
        (net_return_usdt / result.initial_capital_usdt) * 100.0
        if result.initial_capital_usdt > 0.0
        else 0.0
    )
    gross_return_usdt = sum(p.gross_pnl_usdt for p in closed_positions)
    total_fees_usdt = sum(p.entry_fee_usdt + p.exit_fees_usdt for p in closed_positions)
    total_slip_usdt = sum(p.slippage_spread_cost_usdt for p in closed_positions)
    total_funding_usdt = sum(p.funding_pnl_usdt for p in closed_positions)

    gross_profit = sum(p.net_pnl_usdt for p in wins)
    gross_loss = abs(sum(p.net_pnl_usdt for p in losses))
    if trades_total == 0:
        profit_factor: float | None = None
        pf_infinite = False
    elif gross_loss == 0.0:
        profit_factor = None
        pf_infinite = gross_profit > 0.0
    else:
        profit_factor = gross_profit / gross_loss
        pf_infinite = False

    expectancy_usdt = (net_return_usdt / trades_total) if trades_total > 0 else 0.0
    r_multiples = [
        p.net_pnl_usdt / p.initial_risk_usdt
        for p in closed_positions
        if p.initial_risk_usdt > 0.0
    ]
    expectancy_r = (sum(r_multiples) / len(r_multiples)) if r_multiples else 0.0

    equity_curve: Sequence[float] = (
        result.equity_curve
        if side_filter is None
        else _build_filtered_equity_curve(result.initial_capital_usdt, closed_positions, bars_count)
    )
    max_dd_usdt, max_dd_pct, max_dd_dur = _compute_drawdown_from_curve(equity_curve)
    sharpe, sortino = _compute_sharpe_sortino(equity_curve, bars_per_year)

    total_months = (bars_count * tf_minutes) / MINUTES_PER_MONTH if bars_count > 0 else 0.0
    trades_per_month = (trades_total / total_months) if total_months > 0.0 else 0.0
    exposure_pct = _compute_exposure_pct(scoped_positions, bars_count)

    maes = [p.mae_usdt for p in closed_positions]
    mfes = [p.mfe_usdt for p in closed_positions]
    avg_mae = (sum(maes) / len(maes)) if maes else 0.0
    max_mae = max(maes) if maes else 0.0
    avg_mfe = (sum(mfes) / len(mfes)) if mfes else 0.0
    max_mfe = max(mfes) if mfes else 0.0

    ambiguous_count = (
        result.ambiguous_bars_count
        if side_filter is None
        else sum(1 for p in scoped_positions if p.ambiguous_exit_bar)
    )

    return PerformanceMetrics(
        side_scope=side_filter or "COMBINED",
        trades_total=trades_total,
        open_trades_remaining=open_remaining,
        winning_trades=len(wins),
        losing_trades=len(losses),
        breakeven_trades=breakevens,
        win_rate_pct=win_rate_pct,
        net_return_usdt=net_return_usdt,
        net_return_pct=net_return_pct,
        gross_return_usdt=gross_return_usdt,
        total_fees_usdt=total_fees_usdt,
        total_slippage_spread_usdt=total_slip_usdt,
        total_funding_pnl_usdt=total_funding_usdt,
        profit_factor=profit_factor,
        profit_factor_infinite=pf_infinite,
        expectancy_usdt=expectancy_usdt,
        expectancy_r=expectancy_r,
        max_drawdown_usdt=max_dd_usdt,
        max_drawdown_pct=max_dd_pct,
        max_drawdown_duration_bars=max_dd_dur,
        sharpe_ratio=sharpe,
        sortino_ratio=sortino,
        annualization_convention=ann_convention,
        trades_per_month=trades_per_month,
        exposure_pct=exposure_pct,
        avg_mae_usdt=avg_mae,
        max_mae_usdt=max_mae,
        avg_mfe_usdt=avg_mfe,
        max_mfe_usdt=max_mfe,
        ambiguous_bars_count=ambiguous_count,
        min_trades_threshold=min_trades_threshold,
        insufficient_evidence=trades_total < min_trades_threshold,
    )


def compute_side_breakdown(
    result: SimulationResult,
    *,
    timeframe: str,
    bars_count: int,
    min_trades_threshold: int = 30,
) -> SideBreakdownMetrics:
    """Compute COMBINED, LONG-only, and SHORT-only net performance metrics."""
    return SideBreakdownMetrics(
        combined=compute_performance_metrics(
            result,
            timeframe=timeframe,
            bars_count=bars_count,
            side_filter=None,
            min_trades_threshold=min_trades_threshold,
        ),
        long_only=compute_performance_metrics(
            result,
            timeframe=timeframe,
            bars_count=bars_count,
            side_filter="LONG",
            min_trades_threshold=min_trades_threshold,
        ),
        short_only=compute_performance_metrics(
            result,
            timeframe=timeframe,
            bars_count=bars_count,
            side_filter="SHORT",
            min_trades_threshold=min_trades_threshold,
        ),
    )
