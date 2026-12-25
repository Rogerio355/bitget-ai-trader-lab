"""Multi-criteria robust strategy ranking (net expectancy, PF, drawdown, evidence, LONG/SHORT)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from bitget_lab.metrics.performance import PerformanceMetrics, SideBreakdownMetrics

DisqualificationReason = Literal[
    "INSUFFICIENT_TRADES",
    "NON_POSITIVE_NET_EXPECTANCY",
    "LOW_NET_PROFIT_FACTOR",
    "EXCESSIVE_DRAWDOWN",
    "ISOLATED_PARAMETER_PEAK",
    "SEVERE_SIDE_IMBALANCE",
]


class RankingCriteriaConfig(BaseModel):
    """Configurable screening and composite scoring parameters for strategy ranking."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    min_trades: int = Field(default=30, ge=1)
    min_profit_factor: float = Field(default=1.05, ge=1.0)
    min_expectancy_usdt: float = Field(default=0.0, ge=0.0)
    max_allowed_drawdown_pct: float = Field(default=25.0, gt=0.0, le=100.0)
    profit_factor_cap: float = Field(default=4.0, gt=1.0, le=20.0)
    require_both_sides_positive_for_combined: bool = False


@dataclass(frozen=True)
class RankingCandidateInput:
    """Input bundle for evaluating and ranking a strategy/parameter candidate."""

    candidate_id: str
    strategy_id: str
    side_mode: Literal["LONG", "SHORT", "LONG_AND_SHORT"]
    metrics: PerformanceMetrics
    train_metrics: PerformanceMetrics | None = None
    side_breakdown: SideBreakdownMetrics | None = None
    is_isolated_peak: bool = False


class RankedStrategyEntry(BaseModel):
    """Auditable multi-criteria ranking output row (never ranked by raw gross profit)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rank: int = Field(ge=1)
    candidate_id: str
    strategy_id: str
    side_mode: str
    eligible: bool
    insufficient_evidence: bool
    disqualification_reasons: tuple[DisqualificationReason, ...]
    composite_score: float

    expectancy_r_component: float
    profit_factor_component: float
    risk_adjusted_component: float
    side_consistency_component: float
    oos_stability_component: float
    penalty_component: float

    trades_total: int
    net_return_usdt: float
    net_return_pct: float
    gross_return_usdt: float
    profit_factor: float | None
    expectancy_usdt: float
    expectancy_r: float
    max_drawdown_pct: float


def evaluate_candidate_score(
    candidate: RankingCandidateInput,
    criteria: RankingCriteriaConfig | None = None,
) -> OmitRankEntry:
    """Compute eligibility flags and multi-criteria composite score for a single candidate."""
    cfg = criteria or RankingCriteriaConfig()
    m = candidate.metrics
    reasons: list[DisqualificationReason] = []

    insufficient = m.trades_total < cfg.min_trades or m.insufficient_evidence
    if insufficient:
        reasons.append("INSUFFICIENT_TRADES")

    if m.net_return_usdt <= 0.0 or m.expectancy_usdt <= cfg.min_expectancy_usdt:
        reasons.append("NON_POSITIVE_NET_EXPECTANCY")

    if not m.profit_factor_infinite and (
        m.profit_factor is None or m.profit_factor < cfg.min_profit_factor
    ):
        reasons.append("LOW_NET_PROFIT_FACTOR")

    if m.max_drawdown_pct > cfg.max_allowed_drawdown_pct:
        reasons.append("EXCESSIVE_DRAWDOWN")

    if candidate.is_isolated_peak:
        reasons.append("ISOLATED_PARAMETER_PEAK")

    # 1. Net expectancy in R (bounded to prevent single extreme outliers dominating)
    clamped_r = max(-3.0, min(3.0, m.expectancy_r))
    expectancy_r_comp = 25.0 * clamped_r

    # 2. Net Profit Factor after costs (capped at profit_factor_cap)
    pf_eff = (
        cfg.profit_factor_cap
        if m.profit_factor_infinite
        else (m.profit_factor if m.profit_factor is not None else 0.0)
    )
    pf_comp = 20.0 * (min(pf_eff, cfg.profit_factor_cap) - 1.0)

    # 3. Risk-adjusted return (net return / drawdown + Sharpe/Sortino stability)
    dd_denom = max(2.0, m.max_drawdown_pct)
    calmar_term = max(-30.0, min(30.0, m.net_return_pct / dd_denom))
    sharpe_term = 4.0 * max(-2.0, min(3.0, m.sharpe_ratio or 0.0))
    risk_adj_comp = calmar_term + sharpe_term - 0.35 * m.max_drawdown_pct

    # 4. LONG / SHORT directional consistency (for combined bidirectional runs)
    side_comp = 0.0
    sb = candidate.side_breakdown
    if sb is not None and candidate.side_mode == "LONG_AND_SHORT":
        long_net = sb.long_only.net_return_usdt
        short_net = sb.short_only.net_return_usdt
        if long_net > 0.0 and short_net > 0.0:
            total_pos = long_net + short_net
            min_share = min(long_net, short_net) / total_pos if total_pos > 0.0 else 0.0
            side_comp = 5.0 + 10.0 * min_share  # Up to +10.0 when 50/50 balanced
        elif long_net < 0.0 or short_net < 0.0:
            side_comp = -8.0
            if cfg.require_both_sides_positive_for_combined:
                reasons.append("SEVERE_SIDE_IMBALANCE")

    # 5. Train -> Out-of-Sample stability component
    oos_comp = 0.0
    tm = candidate.train_metrics
    if tm is not None and tm.trades_total > 0:
        if tm.expectancy_r > 0.0 and m.expectancy_r > 0.0:
            retention = min(1.5, m.expectancy_r / tm.expectancy_r)
            oos_comp = 8.0 * retention if retention >= 0.4 else -5.0
        elif tm.expectancy_r > 0.0 and m.expectancy_r <= 0.0:
            oos_comp = -12.0

    # 6. Explicit penalties for insufficient evidence, excess drawdown, or isolated peak
    penalty = 0.0
    if insufficient:
        shortfall = 1.0 - min(1.0, m.trades_total / max(1, cfg.min_trades))
        penalty -= 20.0 + 40.0 * shortfall
    if m.max_drawdown_pct > cfg.max_allowed_drawdown_pct:
        penalty -= 2.0 * (m.max_drawdown_pct - cfg.max_allowed_drawdown_pct)
    if candidate.is_isolated_peak:
        penalty -= 25.0

    composite = (
        expectancy_r_comp + pf_comp + risk_adj_comp + side_comp + oos_comp + penalty
    )
    eligible = len(reasons) == 0

    return OmitRankEntry(
        candidate_id=candidate.candidate_id,
        strategy_id=candidate.strategy_id,
        side_mode=candidate.side_mode,
        eligible=eligible,
        insufficient_evidence=insufficient,
        disqualification_reasons=tuple(reasons),
        composite_score=composite,
        expectancy_r_component=expectancy_r_comp,
        profit_factor_component=pf_comp,
        risk_adjusted_component=risk_adj_comp,
        side_consistency_component=side_comp,
        oos_stability_component=oos_comp,
        penalty_component=penalty,
        trades_total=m.trades_total,
        net_return_usdt=m.net_return_usdt,
        net_return_pct=m.net_return_pct,
        gross_return_usdt=m.gross_return_usdt,
        profit_factor=m.profit_factor,
        expectancy_usdt=m.expectancy_usdt,
        expectancy_r=m.expectancy_r,
        max_drawdown_pct=m.max_drawdown_pct,
    )


@dataclass(frozen=True)
class OmitRankEntry:
    """Internal pre-rank scored candidate entry."""

    candidate_id: str
    strategy_id: str
    side_mode: str
    eligible: bool
    insufficient_evidence: bool
    disqualification_reasons: tuple[DisqualificationReason, ...]
    composite_score: float
    expectancy_r_component: float
    profit_factor_component: float
    risk_adjusted_component: float
    side_consistency_component: float
    oos_stability_component: float
    penalty_component: float
    trades_total: int
    net_return_usdt: float
    net_return_pct: float
    gross_return_usdt: float
    profit_factor: float | None
    expectancy_usdt: float
    expectancy_r: float
    max_drawdown_pct: float


def rank_candidates(
    candidates: Sequence[RankingCandidateInput],
    criteria: RankingCriteriaConfig | None = None,
) -> tuple[RankedStrategyEntry, ...]:
    """Rank strategy candidates using multi-criteria net metrics (eligible winners first)."""
    cfg = criteria or RankingCriteriaConfig()
    scored = [evaluate_candidate_score(c, cfg) for c in candidates]
    # Eligible candidates always precede disqualified/insufficient-evidence candidates;
    # within each group, sort by descending composite_score, tie-breaking by candidate_id.
    scored.sort(key=lambda e: (not e.eligible, -e.composite_score, e.candidate_id))

    out: list[RankedStrategyEntry] = []
    for idx, item in enumerate(scored, start=1):
        out.append(
            RankedStrategyEntry(
                rank=idx,
                candidate_id=item.candidate_id,
                strategy_id=item.strategy_id,
                side_mode=item.side_mode,
                eligible=item.eligible,
                insufficient_evidence=item.insufficient_evidence,
                disqualification_reasons=item.disqualification_reasons,
                composite_score=item.composite_score,
                expectancy_r_component=item.expectancy_r_component,
                profit_factor_component=item.profit_factor_component,
                risk_adjusted_component=item.risk_adjusted_component,
                side_consistency_component=item.side_consistency_component,
                oos_stability_component=item.oos_stability_component,
                penalty_component=item.penalty_component,
                trades_total=item.trades_total,
                net_return_usdt=item.net_return_usdt,
                net_return_pct=item.net_return_pct,
                gross_return_usdt=item.gross_return_usdt,
                profit_factor=item.profit_factor,
                expectancy_usdt=item.expectancy_usdt,
                expectancy_r=item.expectancy_r,
                max_drawdown_pct=item.max_drawdown_pct,
            )
        )
    return tuple(out)
