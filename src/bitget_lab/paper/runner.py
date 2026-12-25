"""Read-only incremental bar-by-bar paper trading evaluator (zero live orders)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.candles import CandlePatternConfig
from bitget_lab.catalog import AccountProfile
from bitget_lab.engine import (
    FundingEvent,
    OHLCVBar,
    OrderState,
    SimulatedExecutionEngine,
    SimulationResult,
)
from bitget_lab.metrics import utc_now_iso
from bitget_lab.paper.models import (
    DivergenceRecord,
    ObservedMarketSnapshot,
    PaperEvent,
    PaperSessionSnapshot,
    PaperTradingConfig,
    ReconciliationReport,
)
from bitget_lab.paper.storage import (
    load_paper_snapshot,
    save_paper_snapshot,
    save_reconciliation_report,
)
from bitget_lab.risk import ContractSpec
from bitget_lab.strategies import apply_confluence_filters, generate_strategy_signals


class PaperTradingSession:
    """Strictly read-only incremental paper trading session with disk persistence.

    Invariants:
    - Never submits real orders, never requests/stores API trading keys, and enforces
      `LIVE_TRADING_ENABLED == False`.
    - Strictly discards any incoming candle whose `close_timestamp_ms > now_utc_ms`
      (never evaluates incomplete/forming candles).
    - Re-evaluates causally over closed bars so resuming from a persisted JSON+SHA-256
      snapshot produces bit-for-bit identical orders, positions, cash, and reconciliation.
    """

    def __init__(
        self,
        *,
        config: PaperTradingConfig,
        contract: ContractSpec,
        profile: AccountProfile,
        candle_config: CandlePatternConfig | None = None,
    ) -> None:
        if LIVE_TRADING_ENABLED or config.live_trading_enabled:
            raise RuntimeError("Live trading is permanently disabled in bitget-ai-trader-lab.")

        self.config = config
        self.contract = contract
        self.profile = profile
        self.candle_config = candle_config or CandlePatternConfig()

        self._closed_bars: list[OHLCVBar] = []
        self._htf_closed_bars: list[OHLCVBar] = []
        self._funding_by_ts: dict[int, FundingEvent] = {}
        self._observations_by_ts: dict[int, ObservedMarketSnapshot] = {}
        self._events: list[PaperEvent] = []

        self._last_processed_close_ts_ms: int | None = None
        self._forming_bars_discarded_total: int = 0
        self._seen_order_transitions: int = 0
        self._seen_position_transitions: int = 0
        self._seen_funding_records: int = 0
        self._last_simulation: SimulationResult | None = None

    @property
    def closed_bars(self) -> tuple[OHLCVBar, ...]:
        return tuple(self._closed_bars)

    @property
    def events(self) -> tuple[PaperEvent, ...]:
        return tuple(self._events)

    @property
    def forming_bars_discarded_total(self) -> int:
        return self._forming_bars_discarded_total

    @property
    def last_simulation(self) -> SimulationResult | None:
        return self._last_simulation

    def _append_event(
        self,
        *,
        timestamp_ms: int,
        bar_index: int,
        event_type: str,
        details: str,
        simulated_price: float | None = None,
        observed_price: float | None = None,
    ) -> None:
        self._events.append(
            PaperEvent(
                event_id=len(self._events) + 1,
                timestamp_ms=timestamp_ms,
                bar_index=bar_index,
                event_type=event_type,  # type: ignore[arg-type]
                details=details,
                simulated_price=simulated_price,
                observed_price=observed_price,
            )
        )

    def step(
        self,
        incoming_bars: Sequence[OHLCVBar],
        *,
        now_utc_ms: int,
        incoming_htf_bars: Sequence[OHLCVBar] = (),
        incoming_funding: Sequence[FundingEvent] = (),
        observations: Sequence[ObservedMarketSnapshot] = (),
    ) -> SimulationResult:
        """Process newly closed public candles up to `now_utc_ms` and update paper state."""
        if LIVE_TRADING_ENABLED or self.config.live_trading_enabled:
            raise RuntimeError("Live trading is permanently disabled in bitget-ai-trader-lab.")

        for obs in observations:
            self._observations_by_ts[obs.timestamp_ms] = obs

        for fev in incoming_funding:
            if fev.timestamp_ms <= now_utc_ms:
                self._funding_by_ts[fev.timestamp_ms] = fev

        # Filter and ingest closed HTF bars strictly <= now_utc_ms
        existing_htf_ts = {b.timestamp_ms for b in self._htf_closed_bars}
        for hb in sorted(incoming_htf_bars, key=lambda b: b.timestamp_ms):
            if hb.close_timestamp_ms > now_utc_ms:
                continue
            if hb.timestamp_ms not in existing_htf_ts:
                self._htf_closed_bars.append(hb)
                existing_htf_ts.add(hb.timestamp_ms)
        self._htf_closed_bars.sort(key=lambda b: b.timestamp_ms)

        # Filter incoming LTF bars: strictly discard forming candles (`close_ts > now_utc_ms`)
        existing_ltf_ts = {b.timestamp_ms for b in self._closed_bars}
        for bar in sorted(incoming_bars, key=lambda b: b.timestamp_ms):
            if bar.close_timestamp_ms > now_utc_ms:
                self._forming_bars_discarded_total += 1
                self._append_event(
                    timestamp_ms=now_utc_ms,
                    bar_index=-1,
                    event_type="FORMING_BAR_DISCARDED",
                    details=(
                        f"Discarded forming candle [{bar.timestamp_ms}, "
                        f"{bar.close_timestamp_ms}) relative to now_utc_ms={now_utc_ms}."
                    ),
                )
                continue

            if bar.timestamp_ms in existing_ltf_ts:
                continue
            if (
                self._last_processed_close_ts_ms is not None
                and bar.close_timestamp_ms <= self._last_processed_close_ts_ms
            ):
                continue

            self._closed_bars.append(bar)
            existing_ltf_ts.add(bar.timestamp_ms)
            self._last_processed_close_ts_ms = bar.close_timestamp_ms
            self._append_event(
                timestamp_ms=bar.close_timestamp_ms,
                bar_index=len(self._closed_bars) - 1,
                event_type="BAR_INGESTED",
                details=f"Closed candle ingested [{bar.timestamp_ms}, {bar.close_timestamp_ms}).",
            )

        return self._recompute_simulation_state(record_new_events=True)

    def _recompute_simulation_state(self, *, record_new_events: bool) -> SimulationResult:
        engine = SimulatedExecutionEngine(
            contract=self.contract,
            profile=self.profile,
            config=self.config.execution_config,
        )
        funding_sorted = tuple(self._funding_by_ts[ts] for ts in sorted(self._funding_by_ts))

        if not self._closed_bars:
            empty_res = engine.run((), entry_signals=(), exit_signals=(), funding_events=())
            self._last_simulation = empty_res
            return empty_res

        entries, exits = generate_strategy_signals(
            strategy_id=self.config.strategy_id,
            bars=self._closed_bars,
            side_mode=self.config.side_mode,
            htf_bars=self._htf_closed_bars if self._htf_closed_bars else None,
            stop_config=self.config.stop_config,
            exit_config=self.config.exit_config,
            candle_config=self.candle_config,
        )
        entries = apply_confluence_filters(entries, self._closed_bars, self.config.filters)

        sim = engine.run(
            self._closed_bars,
            entry_signals=entries,
            exit_signals=exits,
            funding_events=funding_sorted,
        )
        self._last_simulation = sim

        if record_new_events:
            self._sync_simulation_events(sim)
        else:
            self._seen_order_transitions = sum(len(o.transitions) for o in sim.orders)
            self._seen_position_transitions = sum(len(p.transitions) for p in sim.positions)
            self._seen_funding_records = sum(len(p.funding_payments) for p in sim.positions)

        return sim

    def _sync_simulation_events(self, sim: SimulationResult) -> None:
        all_order_events = [
            (o, tr) for o in sim.orders for tr in o.transitions
        ]
        for order, tr in all_order_events[self._seen_order_transitions :]:
            if tr.to_state == OrderState.ARMED.value:
                ev_type = "ORDER_ARMED"
            elif tr.to_state == OrderState.FILLED.value:
                ev_type = "ORDER_FILLED"
            elif tr.to_state == OrderState.EXPIRED.value:
                ev_type = "ORDER_EXPIRED"
            else:
                ev_type = "ORDER_CANCELLED"
            self._append_event(
                timestamp_ms=tr.timestamp_ms,
                bar_index=tr.bar_index,
                event_type=ev_type,
                details=f"Order #{order.order_id} ({order.side}): {tr.reason}",
                simulated_price=order.fill_price or order.trigger_price,
            )
        self._seen_order_transitions = len(all_order_events)

        all_pos_events = [
            (p, tr) for p in sim.positions for tr in p.transitions
        ]
        for pos, tr in all_pos_events[self._seen_position_transitions :]:
            if tr.to_state == "OPEN":
                ev_type = "POSITION_OPENED"
                sim_px = pos.entry_price
            elif tr.to_state == "PARTIALLY_CLOSED":
                ev_type = "POSITION_PARTIAL"
                sim_px = pos.exit_legs[-1].exec_price if pos.exit_legs else None
            else:
                ev_type = "POSITION_CLOSED"
                sim_px = pos.exit_legs[-1].exec_price if pos.exit_legs else None
            self._append_event(
                timestamp_ms=tr.timestamp_ms,
                bar_index=tr.bar_index,
                event_type=ev_type,
                details=f"Position #{pos.position_id} ({pos.side}): {tr.to_state} - {tr.reason}",
                simulated_price=sim_px,
            )
        self._seen_position_transitions = len(all_pos_events)

        all_funding = [
            (p, fp) for p in sim.positions for fp in p.funding_payments
        ]
        for pos, fp in all_funding[self._seen_funding_records :]:
            self._append_event(
                timestamp_ms=fp.timestamp_ms,
                bar_index=-1,
                event_type="FUNDING_APPLIED",
                details=(
                    f"Position #{pos.position_id} ({pos.side}) funding "
                    f"rate={fp.rate:.6f}, cashflow={fp.cashflow_usdt:.6f} USDT"
                ),
                simulated_price=fp.reference_price,
            )
        self._seen_funding_records = len(all_funding)

    def to_snapshot(self) -> PaperSessionSnapshot:
        """Serialize current session state to a deterministic `PaperSessionSnapshot`."""
        obs_sorted = tuple(
            self._observations_by_ts[ts] for ts in sorted(self._observations_by_ts)
        )
        funding_sorted = tuple(
            asdict(self._funding_by_ts[ts]) for ts in sorted(self._funding_by_ts)
        )
        return PaperSessionSnapshot(
            saved_at_utc=utc_now_iso(),
            config=self.config,
            last_processed_close_ts_ms=self._last_processed_close_ts_ms,
            forming_bars_discarded_total=self._forming_bars_discarded_total,
            closed_bars=tuple(asdict(b) for b in self._closed_bars),
            htf_closed_bars=tuple(asdict(b) for b in self._htf_closed_bars),
            funding_events=funding_sorted,
            observations=obs_sorted,
            events=tuple(self._events),
        )

    def save(self, path: Path | str) -> tuple[Path, str]:
        """Persist session snapshot to disk with SHA-256 verification envelope."""
        return save_paper_snapshot(self.to_snapshot(), path)

    @classmethod
    def resume(
        cls,
        path: Path | str,
        *,
        contract: ContractSpec,
        profile: AccountProfile,
        candle_config: CandlePatternConfig | None = None,
    ) -> PaperTradingSession:
        """Load a persisted snapshot from disk and deterministically restore paper state."""
        snap = load_paper_snapshot(path)
        session = cls(
            config=snap.config,
            contract=contract,
            profile=profile,
            candle_config=candle_config,
        )
        session._closed_bars = [OHLCVBar(**row) for row in snap.closed_bars]
        session._htf_closed_bars = [OHLCVBar(**row) for row in snap.htf_closed_bars]
        session._funding_by_ts = {
            int(row["timestamp_ms"]): FundingEvent(**row) for row in snap.funding_events
        }
        session._observations_by_ts = {o.timestamp_ms: o for o in snap.observations}
        session._events = list(snap.events)
        session._last_processed_close_ts_ms = snap.last_processed_close_ts_ms
        session._forming_bars_discarded_total = snap.forming_bars_discarded_total
        session._recompute_simulation_state(record_new_events=False)
        return session

    def _lookup_observation(
        self,
        timestamp_ms: int,
        bar_index: int,
    ) -> ObservedMarketSnapshot | None:
        if timestamp_ms in self._observations_by_ts:
            return self._observations_by_ts[timestamp_ms]
        if 0 <= bar_index < len(self._closed_bars):
            bar = self._closed_bars[bar_index]
            if bar.timestamp_ms in self._observations_by_ts:
                return self._observations_by_ts[bar.timestamp_ms]
            if bar.close_timestamp_ms in self._observations_by_ts:
                return self._observations_by_ts[bar.close_timestamp_ms]
            return ObservedMarketSnapshot(
                timestamp_ms=bar.close_timestamp_ms,
                observed_last_price=bar.close,
                observed_mark_price=bar.mark_close,
            )
        return None

    def build_reconciliation_report(self) -> ReconciliationReport:
        """Compare simulated fills and funding against observed public market prices."""
        sim = self._last_simulation
        if sim is None:
            sim = self._recompute_simulation_state(record_new_events=False)

        divergences: list[DivergenceRecord] = []
        funding_reconciled = 0

        for pos in sim.positions:
            # 1. Reconcile entry fill
            obs_entry = self._lookup_observation(pos.entry_timestamp_ms, pos.entry_bar)
            if obs_entry is not None:
                last_diff_bps = (
                    (obs_entry.observed_last_price - pos.entry_price) / pos.entry_price * 10_000.0
                )
                mark_diff_bps = (
                    (obs_entry.observed_mark_price - pos.entry_price) / pos.entry_price * 10_000.0
                    if obs_entry.observed_mark_price is not None
                    else None
                )
                divergences.append(
                    DivergenceRecord(
                        timestamp_ms=pos.entry_timestamp_ms,
                        bar_index=pos.entry_bar,
                        event_kind="ENTRY_FILL",
                        strategy_id=pos.strategy_id,
                        side=pos.side,
                        simulated_price=pos.entry_price,
                        observed_last_price=obs_entry.observed_last_price,
                        observed_mark_price=obs_entry.observed_mark_price,
                        last_price_diff_bps=last_diff_bps,
                        mark_price_diff_bps=mark_diff_bps,
                    )
                )

            # 2. Reconcile exit legs
            for leg in pos.exit_legs:
                obs_exit = self._lookup_observation(leg.timestamp_ms, leg.bar_index)
                if obs_exit is not None:
                    last_diff_bps = (
                        (obs_exit.observed_last_price - leg.exec_price) / leg.exec_price * 10_000.0
                    )
                    mark_diff_bps = (
                        (obs_exit.observed_mark_price - leg.exec_price) / leg.exec_price * 10_000.0
                        if obs_exit.observed_mark_price is not None
                        else None
                    )
                    divergences.append(
                        DivergenceRecord(
                            timestamp_ms=leg.timestamp_ms,
                            bar_index=leg.bar_index,
                            event_kind="EXIT_FILL",
                            strategy_id=pos.strategy_id,
                            side=pos.side,
                            simulated_price=leg.exec_price,
                            observed_last_price=obs_exit.observed_last_price,
                            observed_mark_price=obs_exit.observed_mark_price,
                            last_price_diff_bps=last_diff_bps,
                            mark_price_diff_bps=mark_diff_bps,
                        )
                    )

            # 3. Reconcile funding settlements
            for fp in pos.funding_payments:
                obs_fund = self._observations_by_ts.get(fp.timestamp_ms)
                obs_last = obs_fund.observed_last_price if obs_fund else fp.reference_price
                obs_mark = (
                    obs_fund.observed_mark_price if obs_fund else fp.reference_price
                )
                obs_rate = obs_fund.observed_funding_rate if obs_fund else fp.rate
                last_diff_bps = (obs_last - fp.reference_price) / fp.reference_price * 10_000.0
                mark_diff_bps = (
                    (obs_mark - fp.reference_price) / fp.reference_price * 10_000.0
                    if obs_mark is not None
                    else None
                )
                funding_reconciled += 1
                divergences.append(
                    DivergenceRecord(
                        timestamp_ms=fp.timestamp_ms,
                        bar_index=pos.entry_bar,
                        event_kind="FUNDING",
                        strategy_id=pos.strategy_id,
                        side=pos.side,
                        simulated_price=fp.reference_price,
                        observed_last_price=obs_last,
                        observed_mark_price=obs_mark,
                        last_price_diff_bps=last_diff_bps,
                        mark_price_diff_bps=mark_diff_bps,
                        simulated_funding_cashflow_usdt=fp.cashflow_usdt,
                        observed_funding_rate=obs_rate,
                    )
                )

        abs_last = [abs(d.last_price_diff_bps) for d in divergences]
        abs_mark = [
            abs(d.mark_price_diff_bps) for d in divergences if d.mark_price_diff_bps is not None
        ]

        armed_count = sum(1 for o in sim.orders if o.state == OrderState.ARMED)
        open_pos_count = sum(1 for p in sim.positions if p.is_open)

        return ReconciliationReport(
            session_id=self.config.session_id,
            strategy_id=self.config.strategy_id,
            symbol=self.config.symbol,
            timeframe=self.config.timeframe,
            profile_id=self.profile.id,
            closed_bars_processed=len(self._closed_bars),
            forming_bars_discarded=self._forming_bars_discarded_total,
            orders_total=len(sim.orders),
            armed_orders_count=armed_count,
            positions_total=len(sim.positions),
            open_positions_count=open_pos_count,
            final_realized_cash_usdt=sim.final_realized_cash_usdt,
            final_equity_usdt=sim.final_equity_usdt,
            records_count=len(divergences),
            mean_abs_last_diff_bps=(sum(abs_last) / len(abs_last)) if abs_last else 0.0,
            max_abs_last_diff_bps=max(abs_last) if abs_last else 0.0,
            mean_abs_mark_diff_bps=(sum(abs_mark) / len(abs_mark)) if abs_mark else None,
            funding_events_reconciled=funding_reconciled,
            divergences=tuple(divergences),
        )

    def export_reconciliation_report(self, output_dir: Path | str) -> Path:
        """Build and write the JSON reconciliation report into `output_dir`."""
        report = self.build_reconciliation_report()
        target = Path(output_dir) / f"paper_reconciliation_{self.config.session_id}.json"
        return save_reconciliation_report(report, target)
