"""Causal bar-by-bar simulated futures execution engine (zero look-ahead)."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Sequence

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog.profiles import AccountProfile
from bitget_lab.engine.types import (
    CONSERVATIVE_MARK_PROXY_NOTE,
    EntrySignal,
    ExecutionConfig,
    ExitFillLeg,
    ExitSignal,
    FundingEvent,
    FundingPaymentRecord,
    LiquidationPriceSource,
    OHLCVBar,
    OrderRecord,
    OrderState,
    PositionRecord,
    PositionState,
    SimulationResult,
    StateTransitionEvent,
)
from bitget_lab.indicators.volatility import atr as compute_wilder_atr
from bitget_lab.risk.contracts import (
    ContractSpec,
    apply_adverse_execution_price,
    floor_qty_to_lot,
    round_price_to_tick,
)
from bitget_lab.risk.sizing import size_position
from bitget_lab.risk.stops_targets import (
    compute_initial_stop_price,
    compute_r_target_price,
    update_trailing_stop_price,
)

OnBarCloseCallback = Callable[
    [int, OHLCVBar],
    tuple[Sequence[EntrySignal], Sequence[ExitSignal]],
]


class SimulatedExecutionEngine:
    """Strictly causal simulated execution engine for Bitget USDT-M futures research."""

    def __init__(
        self,
        *,
        contract: ContractSpec,
        profile: AccountProfile,
        config: ExecutionConfig | None = None,
        atr_period: int = 14,
    ) -> None:
        if LIVE_TRADING_ENABLED:
            raise RuntimeError("Live trading is permanently disabled in bitget-ai-trader-lab.")
        self.contract = contract
        self.profile = profile
        self.config = config or ExecutionConfig()
        if self.config.live_trading_enabled:
            raise RuntimeError("Live trading is permanently disabled in bitget-ai-trader-lab.")
        self.atr_period = atr_period

    def run(
        self,
        bars: Sequence[OHLCVBar],
        *,
        entry_signals: Sequence[EntrySignal] = (),
        exit_signals: Sequence[ExitSignal] = (),
        funding_events: Sequence[FundingEvent] = (),
        atr_series: Sequence[float] | None = None,
        on_bar_close: OnBarCloseCallback | None = None,
    ) -> SimulationResult:
        """Execute a deterministic causal simulation over closed `bars`."""
        n = len(bars)
        for idx in range(1, n):
            if bars[idx].timestamp_ms < bars[idx - 1].close_timestamp_ms:
                raise ValueError(
                    f"Non-monotonic or overlapping bar timestamps at index {idx}: "
                    f"{bars[idx].timestamp_ms} < {bars[idx - 1].close_timestamp_ms}."
                )

        atrs = self._prepare_atr_series(bars, atr_series)

        entries_by_bar: dict[int, list[EntrySignal]] = defaultdict(list)
        for sig in entry_signals:
            if sig.signal_bar_index >= n:
                raise ValueError(
                    f"EntrySignal signal_bar_index ({sig.signal_bar_index}) >= len(bars) ({n})."
                )
            entries_by_bar[sig.signal_bar_index].append(sig)

        exits_by_bar: dict[int, list[ExitSignal]] = defaultdict(list)
        for ex in exit_signals:
            if ex.signal_bar_index >= n:
                raise ValueError(
                    f"ExitSignal signal_bar_index ({ex.signal_bar_index}) >= len(bars) ({n})."
                )
            exits_by_bar[ex.signal_bar_index].append(ex)

        sorted_funding = sorted(funding_events, key=lambda e: e.timestamp_ms)
        funding_ptr = 0

        realized_cash = self.profile.capital_usdt
        orders: list[OrderRecord] = []
        positions: list[PositionRecord] = []
        pending_exit_signals: list[ExitSignal] = []
        equity_curve: list[float] = []
        ambiguous_bars_count = 0

        next_order_id = 1
        next_position_id = 1

        for i, bar in enumerate(bars):
            # 1. Execute strategy exit signals armed at close of bar `i - 1` at bar `i` OPEN
            if pending_exit_signals:
                realized_cash = self._process_pending_signal_exits(
                    bar_index=i,
                    bar=bar,
                    pending_exits=pending_exit_signals,
                    positions=positions,
                    realized_cash=realized_cash,
                )
                pending_exit_signals.clear()

            # 2. Evaluate pending ARMED entry orders (strictly `armed_at_bar < i`)
            for order in orders:
                if order.state != OrderState.ARMED:
                    continue
                if order.armed_at_bar >= i:
                    # Causal guard: order armed at close of bar `t` cannot fill on bar `<= t`
                    continue

                realized_cash, pos, amb_entry = self._evaluate_armed_order_on_bar(
                    bar_index=i,
                    bar=bar,
                    atr_val=atrs[i],
                    order=order,
                    positions=positions,
                    realized_cash=realized_cash,
                    next_position_id=next_position_id,
                )
                if amb_entry:
                    ambiguous_bars_count += 1
                if pos is not None:
                    positions.append(pos)
                    next_position_id += 1

            # 3. Apply funding settlements inside [bar.timestamp_ms, bar.close_timestamp_ms)
            while (
                funding_ptr < len(sorted_funding)
                and sorted_funding[funding_ptr].timestamp_ms < bar.timestamp_ms
            ):
                funding_ptr += 1

            scan_ptr = funding_ptr
            while (
                scan_ptr < len(sorted_funding)
                and sorted_funding[scan_ptr].timestamp_ms < bar.close_timestamp_ms
            ):
                fev = sorted_funding[scan_ptr]
                realized_cash = self._apply_funding_event(
                    bar=bar,
                    event=fev,
                    positions=positions,
                    realized_cash=realized_cash,
                )
                scan_ptr += 1
            funding_ptr = scan_ptr

            # 4. Evaluate open positions on bar `i` (MAE/MFE, Liquidation, Stop/TP, TimeStop, Trail)
            for pos in positions:
                if not pos.is_open:
                    continue
                realized_cash, amb_exit = self._evaluate_open_position_on_bar(
                    bar_index=i,
                    bar=bar,
                    atr_val=atrs[i],
                    pos=pos,
                    realized_cash=realized_cash,
                )
                if amb_exit:
                    ambiguous_bars_count += 1

            # 5. End of bar `i`: arm new entry/exit signals strictly AFTER bar `i` closes
            bar_entries = list(entries_by_bar.get(i, ()))
            bar_exits = list(exits_by_bar.get(i, ()))
            if on_bar_close is not None:
                cb_entries, cb_exits = on_bar_close(i, bar)
                for s in cb_entries:
                    if s.signal_bar_index != i:
                        raise ValueError(
                            f"on_bar_close at bar {i} emitted EntrySignal for bar "
                            f"{s.signal_bar_index}."
                        )
                    bar_entries.append(s)
                for x in cb_exits:
                    if x.signal_bar_index != i:
                        raise ValueError(
                            f"on_bar_close at bar {i} emitted ExitSignal for bar "
                            f"{x.signal_bar_index}."
                        )
                    bar_exits.append(x)

            for sig in bar_entries:
                trig = (
                    round_price_to_tick(sig.trigger_price, self.contract.tick_size, mode="nearest")
                    if sig.trigger_price is not None
                    else None
                )
                order_rec = OrderRecord(
                    order_id=next_order_id,
                    strategy_id=sig.strategy_id,
                    side=sig.side,
                    order_type=sig.order_type,
                    armed_at_bar=i,
                    armed_timestamp_ms=bar.close_timestamp_ms,
                    trigger_price=trig,
                    invalidation_price=sig.invalidation_price,
                    expiry_bars=sig.expiry_bars,
                    stop_config=sig.stop_config,
                    exit_config=sig.exit_config,
                    structural_stop_level=sig.structural_stop_level,
                    explicit_stop_price=sig.explicit_stop_price,
                    state=OrderState.ARMED,
                    transitions=[
                        StateTransitionEvent(
                            bar_index=i,
                            timestamp_ms=bar.close_timestamp_ms,
                            from_state="NEW",
                            to_state=OrderState.ARMED.value,
                            reason="Armed after signal candle close (zero look-ahead)",
                        )
                    ],
                )
                orders.append(order_rec)
                next_order_id += 1

            pending_exit_signals.extend(bar_exits)

            # 6. Mark-to-market account equity at close of bar `i`
            mtm_equity = self._compute_mtm_equity(bar, positions, realized_cash)
            equity_curve.append(mtm_equity)

        final_eq = equity_curve[-1] if equity_curve else realized_cash
        return SimulationResult(
            symbol=self.contract.symbol,
            profile_id=self.profile.id,
            initial_capital_usdt=self.profile.capital_usdt,
            final_realized_cash_usdt=realized_cash,
            final_equity_usdt=final_eq,
            orders=tuple(orders),
            positions=tuple(positions),
            equity_curve=tuple(equity_curve),
            ambiguous_bars_count=ambiguous_bars_count,
        )

    def _prepare_atr_series(
        self,
        bars: Sequence[OHLCVBar],
        atr_series: Sequence[float] | None,
    ) -> list[float]:
        if atr_series is not None:
            if len(atr_series) != len(bars):
                raise ValueError("atr_series length must match len(bars).")
            return [float(v) for v in atr_series]
        if not bars:
            return []
        highs = [b.high for b in bars]
        lows = [b.low for b in bars]
        closes = [b.close for b in bars]
        computed = compute_wilder_atr(highs, lows, closes, period=self.atr_period)
        out: list[float] = []
        for idx, val in enumerate(computed):
            if math.isfinite(val) and val > 0.0:
                out.append(val)
            else:
                out.append(max(self.contract.tick_size, bars[idx].high - bars[idx].low))
        return out

    def _open_positions(self, positions: Sequence[PositionRecord]) -> list[PositionRecord]:
        return [p for p in positions if p.is_open]

    def _current_open_risk(self, open_positions: Sequence[PositionRecord]) -> float:
        total = 0.0
        taker_fee = self.config.cost_model.effective_taker_fee(self.contract)
        for p in open_positions:
            if p.side == "LONG":
                price_risk = max(0.0, p.entry_price - p.current_stop_price) * p.open_qty
            else:
                price_risk = max(0.0, p.current_stop_price - p.entry_price) * p.open_qty
            fee_risk = p.open_qty * p.current_stop_price * taker_fee
            total += price_risk + fee_risk
        return total

    def _compute_mtm_equity(
        self,
        bar: OHLCVBar,
        positions: Sequence[PositionRecord],
        realized_cash: float,
    ) -> float:
        ref_px = bar.mark_close if bar.mark_close is not None else bar.close
        unrealized = 0.0
        for p in positions:
            if not p.is_open:
                continue
            if p.side == "LONG":
                unrealized += p.open_qty * (ref_px - p.entry_price)
            else:
                unrealized += p.open_qty * (p.entry_price - ref_px)
        return realized_cash + unrealized

    def _process_pending_signal_exits(
        self,
        *,
        bar_index: int,
        bar: OHLCVBar,
        pending_exits: Sequence[ExitSignal],
        positions: Sequence[PositionRecord],
        realized_cash: float,
    ) -> float:
        for ex in pending_exits:
            for pos in positions:
                if not pos.is_open or not pos.exit_config.allow_signal_exit:
                    continue
                if pos.strategy_id != ex.strategy_id:
                    continue
                if ex.side is not None and pos.side != ex.side:
                    continue
                realized_cash = self._close_position_leg(
                    pos=pos,
                    bar_index=bar_index,
                    timestamp_ms=bar.timestamp_ms,
                    leg_qty=pos.open_qty,
                    raw_exit_price=bar.open,
                    is_maker=False,
                    new_state=PositionState.CLOSED_SIGNAL,
                    reason="Signal exit at next candle open",
                    via_gap=False,
                    ambiguous_bar=False,
                    realized_cash=realized_cash,
                )
        return realized_cash

    def _evaluate_armed_order_on_bar(
        self,
        *,
        bar_index: int,
        bar: OHLCVBar,
        atr_val: float,
        order: OrderRecord,
        positions: Sequence[PositionRecord],
        realized_cash: float,
        next_position_id: int,
    ) -> tuple[float, PositionRecord | None, bool]:
        raw_fill_price: float | None = None
        via_gap = False
        entry_ts = bar.timestamp_ms

        if order.order_type == "MARKET_NEXT_OPEN":
            raw_fill_price = bar.open
        else:
            assert order.trigger_price is not None
            if order.side == "LONG":
                invalidated = (
                    order.invalidation_price is not None and bar.low <= order.invalidation_price
                )
                triggered = bar.high >= order.trigger_price
                if invalidated:
                    amb = bool(triggered)
                    order.state = OrderState.CANCELLED_INVALIDATED
                    order.ambiguous_bar = amb
                    order.transitions.append(
                        StateTransitionEvent(
                            bar_index=bar_index,
                            timestamp_ms=bar.close_timestamp_ms,
                            from_state=OrderState.ARMED.value,
                            to_state=OrderState.CANCELLED_INVALIDATED.value,
                            reason=(
                                "Invalidation breached on ambiguous trigger bar (conservative)"
                                if amb
                                else "Invalidation level breached before trigger"
                            ),
                            ambiguous_bar=amb,
                        )
                    )
                    return realized_cash, None, amb
                if triggered:
                    via_gap = bar.open > order.trigger_price
                    raw_fill_price = max(bar.open, order.trigger_price)
                    entry_ts = bar.timestamp_ms if via_gap else (bar.timestamp_ms + 1)
            else:
                invalidated = (
                    order.invalidation_price is not None and bar.high >= order.invalidation_price
                )
                triggered = bar.low <= order.trigger_price
                if invalidated:
                    amb = bool(triggered)
                    order.state = OrderState.CANCELLED_INVALIDATED
                    order.ambiguous_bar = amb
                    order.transitions.append(
                        StateTransitionEvent(
                            bar_index=bar_index,
                            timestamp_ms=bar.close_timestamp_ms,
                            from_state=OrderState.ARMED.value,
                            to_state=OrderState.CANCELLED_INVALIDATED.value,
                            reason=(
                                "Invalidation breached on ambiguous trigger bar (conservative)"
                                if amb
                                else "Invalidation level breached before trigger"
                            ),
                            ambiguous_bar=amb,
                        )
                    )
                    return realized_cash, None, amb
                if triggered:
                    via_gap = bar.open < order.trigger_price
                    raw_fill_price = min(bar.open, order.trigger_price)
                    entry_ts = bar.timestamp_ms if via_gap else (bar.timestamp_ms + 1)

        if raw_fill_price is None:
            bars_elapsed = bar_index - order.armed_at_bar
            if bars_elapsed >= order.expiry_bars:
                order.state = OrderState.EXPIRED
                order.transitions.append(
                    StateTransitionEvent(
                        bar_index=bar_index,
                        timestamp_ms=bar.close_timestamp_ms,
                        from_state=OrderState.ARMED.value,
                        to_state=OrderState.EXPIRED.value,
                        reason=f"Pending order expired after {order.expiry_bars} bars",
                    )
                )
            return realized_cash, None, False

        # Order triggered: compute initial stop, apply adverse friction, and size position
        action = "BUY" if order.side == "LONG" else "SELL"
        exec_entry_price = apply_adverse_execution_price(
            raw_fill_price,
            action=action,
            cost_config=self.config.cost_model,
        )

        try:
            init_stop = compute_initial_stop_price(
                side=order.side,
                entry_price=exec_entry_price,
                tick_size=self.contract.tick_size,
                stop_config=order.stop_config,
                atr_value=atr_val,
                structural_level=order.structural_stop_level,
                explicit_stop_price=order.explicit_stop_price,
            )
        except ValueError as exc:
            order.state = OrderState.CANCELLED_RISK
            order.rejection_reason = str(exc)
            order.transitions.append(
                StateTransitionEvent(
                    bar_index=bar_index,
                    timestamp_ms=entry_ts,
                    from_state=OrderState.ARMED.value,
                    to_state=OrderState.CANCELLED_RISK.value,
                    reason=f"Invalid stop configuration at fill: {exc}",
                )
            )
            return realized_cash, None, False

        open_pos = self._open_positions(positions)
        locked_margin = sum(p.allocated_margin_usdt for p in open_pos)
        avail_margin = max(0.0, realized_cash - locked_margin)
        open_risk = self._current_open_risk(open_pos)
        mtm_equity = self._compute_mtm_equity(bar, positions, realized_cash)

        sizing = size_position(
            side=order.side,
            entry_price=exec_entry_price,
            stop_price=init_stop,
            equity_usdt=mtm_equity,
            available_margin_usdt=avail_margin,
            open_positions_count=len(open_pos),
            current_open_risk_usdt=open_risk,
            profile=self.profile,
            contract=self.contract,
            cost_config=self.config.cost_model,
            entry_is_maker=False,
            reject_stop_beyond_liquidation=self.config.reject_stop_beyond_liquidation,
        )

        if not sizing.approved:
            order.state = OrderState.CANCELLED_RISK
            order.rejection_reason = sizing.rejection_reason
            order.transitions.append(
                StateTransitionEvent(
                    bar_index=bar_index,
                    timestamp_ms=entry_ts,
                    from_state=OrderState.ARMED.value,
                    to_state=OrderState.CANCELLED_RISK.value,
                    reason=f"Rejected by risk/contract guardrail: {sizing.rejection_reason}",
                )
            )
            return realized_cash, None, False

        taker_fee_rate = self.config.cost_model.effective_taker_fee(self.contract)
        entry_fee = sizing.qty * exec_entry_price * taker_fee_rate
        entry_slip_cost = sizing.qty * abs(exec_entry_price - raw_fill_price)
        allocated_margin = (sizing.qty * exec_entry_price) / sizing.effective_leverage

        realized_cash -= entry_fee

        target_px = (
            compute_r_target_price(
                side=order.side,
                entry_price=exec_entry_price,
                initial_stop_price=sizing.stop_price,
                r_multiple=order.exit_config.target_r_multiple,
                tick_size=self.contract.tick_size,
            )
            if order.exit_config.target_r_multiple is not None
            else None
        )
        partial_px = (
            compute_r_target_price(
                side=order.side,
                entry_price=exec_entry_price,
                initial_stop_price=sizing.stop_price,
                r_multiple=order.exit_config.partial_exit_r_multiple,
                tick_size=self.contract.tick_size,
            )
            if order.exit_config.partial_exit_r_multiple is not None
            else None
        )

        order.state = OrderState.FILLED
        order.fill_bar = bar_index
        order.fill_timestamp_ms = entry_ts
        order.raw_fill_price = raw_fill_price
        order.fill_price = exec_entry_price
        order.filled_via_gap = via_gap
        order.transitions.append(
            StateTransitionEvent(
                bar_index=bar_index,
                timestamp_ms=entry_ts,
                from_state=OrderState.ARMED.value,
                to_state=OrderState.FILLED.value,
                reason="Order filled via gap open" if via_gap else "Order filled",
                gap_fill=via_gap,
            )
        )

        pos = PositionRecord(
            position_id=next_position_id,
            order_id=order.order_id,
            strategy_id=order.strategy_id,
            symbol=self.contract.symbol,
            side=order.side,
            entry_order_type=order.order_type,
            state=PositionState.OPEN,
            entry_bar=bar_index,
            entry_timestamp_ms=entry_ts,
            raw_entry_price=raw_fill_price,
            entry_price=exec_entry_price,
            initial_qty=sizing.qty,
            open_qty=sizing.qty,
            effective_leverage=sizing.effective_leverage,
            allocated_margin_usdt=allocated_margin,
            initial_stop_price=sizing.stop_price,
            current_stop_price=sizing.stop_price,
            target_price=target_px,
            partial_target_price=partial_px,
            exit_config=order.exit_config,
            liquidation_price=sizing.liquidation_price,
            initial_risk_usdt=sizing.estimated_risk_usdt,
            entry_fee_usdt=entry_fee,
            slippage_spread_cost_usdt=entry_slip_cost,
            net_pnl_usdt=-entry_fee,
            filled_via_gap=via_gap,
            transitions=[
                StateTransitionEvent(
                    bar_index=bar_index,
                    timestamp_ms=entry_ts,
                    from_state="NONE",
                    to_state=PositionState.OPEN.value,
                    reason="Position opened",
                    gap_fill=via_gap,
                )
            ],
        )
        return realized_cash, pos, False

    def _apply_funding_event(
        self,
        *,
        bar: OHLCVBar,
        event: FundingEvent,
        positions: Sequence[PositionRecord],
        realized_cash: float,
    ) -> float:
        for pos in positions:
            if not pos.is_open:
                continue
            # Only apply funding if position was ALREADY open at `event.timestamp_ms`
            if pos.entry_timestamp_ms > event.timestamp_ms:
                continue

            if event.mark_price is not None:
                ref_px = event.mark_price
            elif event.timestamp_ms == bar.timestamp_ms:
                ref_px = bar.mark_open if bar.mark_open is not None else bar.open
            else:
                ref_px = bar.mark_close if bar.mark_close is not None else bar.close

            notional = pos.open_qty * ref_px
            # Positive rate: LONG pays (<0), SHORT receives (>0)
            cashflow = (-notional * event.rate) if pos.side == "LONG" else (notional * event.rate)
            realized_cash += cashflow
            pos.funding_pnl_usdt += cashflow
            pos.net_pnl_usdt += cashflow
            pos.funding_payments.append(
                FundingPaymentRecord(
                    timestamp_ms=event.timestamp_ms,
                    rate=event.rate,
                    qty_open=pos.open_qty,
                    reference_price=ref_px,
                    cashflow_usdt=cashflow,
                )
            )
        return realized_cash

    def _evaluate_open_position_on_bar(
        self,
        *,
        bar_index: int,
        bar: OHLCVBar,
        atr_val: float,
        pos: PositionRecord,
        realized_cash: float,
    ) -> tuple[float, bool]:
        # 1. Update MAE / MFE excursions
        if pos.side == "LONG":
            adverse = max(0.0, (pos.entry_price - bar.low) * pos.open_qty)
            favorable = max(0.0, (bar.high - pos.entry_price) * pos.open_qty)
        else:
            adverse = max(0.0, (bar.high - pos.entry_price) * pos.open_qty)
            favorable = max(0.0, (pos.entry_price - bar.low) * pos.open_qty)
        pos.mae_usdt = max(pos.mae_usdt, adverse)
        pos.mfe_usdt = max(pos.mfe_usdt, favorable)

        intrabar_stop_entry = (
            bar_index == pos.entry_bar
            and pos.entry_order_type == "STOP_ENTRY"
            and not pos.filled_via_gap
        )

        # 2. Check isolated-margin liquidation via mark price (or conservative OHLC proxy)
        liq_hit, liq_src = self._check_liquidation_on_bar(bar, pos, intrabar_stop_entry)
        if liq_hit:
            pos.liquidation_source_used = liq_src
            if liq_src == "conservative_ohlc_proxy":
                pos.liquidation_note = CONSERVATIVE_MARK_PROXY_NOTE
            realized_cash = self._liquidate_position(
                pos=pos,
                bar_index=bar_index,
                timestamp_ms=bar.close_timestamp_ms,
                realized_cash=realized_cash,
            )
            return realized_cash, False

        # 3. Check stop-loss, partial take-profit, and full take-profit
        if pos.side == "LONG":
            stop_hit = bar.low <= pos.current_stop_price
            target_hit = pos.target_price is not None and bar.high >= pos.target_price
            partial_hit = (
                not pos.partial_executed
                and pos.partial_target_price is not None
                and bar.high >= pos.partial_target_price
            )
        else:
            stop_hit = bar.high >= pos.current_stop_price
            target_hit = pos.target_price is not None and bar.low <= pos.target_price
            partial_hit = (
                not pos.partial_executed
                and pos.partial_target_price is not None
                and bar.low <= pos.partial_target_price
            )

        # Conservative Stop-First rule when stop and target/partial are touched on the same bar
        if stop_hit:
            ambiguous = bool(target_hit or partial_hit)
            if pos.side == "LONG":
                via_gap = (not intrabar_stop_entry) and (bar.open < pos.current_stop_price)
                raw_stop_px = min(bar.open, pos.current_stop_price) if via_gap else (
                    pos.current_stop_price
                )
            else:
                via_gap = (not intrabar_stop_entry) and (bar.open > pos.current_stop_price)
                raw_stop_px = max(bar.open, pos.current_stop_price) if via_gap else (
                    pos.current_stop_price
                )

            exit_state = (
                PositionState.CLOSED_TRAILING_STOP
                if pos.trailing_activated
                else PositionState.CLOSED_STOP
            )
            reason = (
                "Conservative stop-first on ambiguous stop/target bar"
                if ambiguous
                else ("Trailing ATR stop hit" if pos.trailing_activated else "Stop-loss hit")
            )
            realized_cash = self._close_position_leg(
                pos=pos,
                bar_index=bar_index,
                timestamp_ms=bar.close_timestamp_ms,
                leg_qty=pos.open_qty,
                raw_exit_price=raw_stop_px,
                is_maker=False,
                new_state=exit_state,
                reason=reason,
                via_gap=via_gap,
                ambiguous_bar=ambiguous,
                realized_cash=realized_cash,
            )
            return realized_cash, ambiguous

        # 4. Partial Take-Profit (if not stopped out on this bar)
        if partial_hit and pos.partial_target_price is not None:
            part_qty = floor_qty_to_lot(
                pos.open_qty * pos.exit_config.partial_exit_fraction,
                self.contract.lot_size,
            )
            rem_qty = round(pos.open_qty - part_qty, 12)
            if part_qty >= self.contract.min_qty and rem_qty >= self.contract.min_qty:
                if pos.side == "LONG":
                    via_gap = (not intrabar_stop_entry) and (bar.open > pos.partial_target_price)
                    raw_part_px = (
                        max(bar.open, pos.partial_target_price)
                        if via_gap
                        else pos.partial_target_price
                    )
                else:
                    via_gap = (not intrabar_stop_entry) and (bar.open < pos.partial_target_price)
                    raw_part_px = (
                        min(bar.open, pos.partial_target_price)
                        if via_gap
                        else pos.partial_target_price
                    )

                realized_cash = self._close_position_leg(
                    pos=pos,
                    bar_index=bar_index,
                    timestamp_ms=bar.close_timestamp_ms,
                    leg_qty=part_qty,
                    raw_exit_price=raw_part_px,
                    is_maker=self.config.cost_model.tp_uses_maker_fee,
                    new_state=PositionState.PARTIALLY_CLOSED,
                    reason="Partial take-profit executed",
                    via_gap=via_gap,
                    ambiguous_bar=False,
                    realized_cash=realized_cash,
                )
                pos.partial_executed = True
                if pos.exit_config.move_stop_to_breakeven_on_partial:
                    if pos.side == "LONG":
                        be_px = round_price_to_tick(
                            pos.entry_price, self.contract.tick_size, mode="up"
                        )
                        pos.current_stop_price = max(pos.current_stop_price, be_px)
                    else:
                        be_px = round_price_to_tick(
                            pos.entry_price, self.contract.tick_size, mode="down"
                        )
                        pos.current_stop_price = min(pos.current_stop_price, be_px)

        # 5. Full Take-Profit (on remaining open quantity)
        if target_hit and pos.target_price is not None and pos.is_open:
            if pos.side == "LONG":
                via_gap = (not intrabar_stop_entry) and (bar.open > pos.target_price)
                raw_tp_px = max(bar.open, pos.target_price) if via_gap else pos.target_price
            else:
                via_gap = (not intrabar_stop_entry) and (bar.open < pos.target_price)
                raw_tp_px = min(bar.open, pos.target_price) if via_gap else pos.target_price

            realized_cash = self._close_position_leg(
                pos=pos,
                bar_index=bar_index,
                timestamp_ms=bar.close_timestamp_ms,
                leg_qty=pos.open_qty,
                raw_exit_price=raw_tp_px,
                is_maker=self.config.cost_model.tp_uses_maker_fee,
                new_state=PositionState.CLOSED_TARGET,
                reason="Fixed R-multiple target hit",
                via_gap=via_gap,
                ambiguous_bar=False,
                realized_cash=realized_cash,
            )
            return realized_cash, False

        # 6. Time Stop at close of bar `i`
        if pos.is_open and pos.exit_config.time_stop_bars is not None:
            bars_held = bar_index - pos.entry_bar + 1
            if bars_held >= pos.exit_config.time_stop_bars:
                realized_cash = self._close_position_leg(
                    pos=pos,
                    bar_index=bar_index,
                    timestamp_ms=bar.close_timestamp_ms,
                    leg_qty=pos.open_qty,
                    raw_exit_price=bar.close,
                    is_maker=False,
                    new_state=PositionState.CLOSED_TIME_STOP,
                    reason=f"Time stop reached ({bars_held} bars held)",
                    via_gap=False,
                    ambiguous_bar=False,
                    realized_cash=realized_cash,
                )
                return realized_cash, False

        # 7. Causal Trailing ATR ratchet at close of bar `i` (active from bar `i + 1` onward)
        if pos.is_open and pos.exit_config.trailing_atr_multiplier is not None:
            updated_stop = update_trailing_stop_price(
                side=pos.side,
                current_stop_price=pos.current_stop_price,
                reference_close=bar.close,
                atr_value=atr_val,
                trailing_atr_multiplier=pos.exit_config.trailing_atr_multiplier,
                tick_size=self.contract.tick_size,
            )
            if (pos.side == "LONG" and updated_stop > pos.current_stop_price) or (
                pos.side == "SHORT" and updated_stop < pos.current_stop_price
            ):
                pos.current_stop_price = updated_stop
                pos.trailing_activated = True

        return realized_cash, False

    def _check_liquidation_on_bar(
        self,
        bar: OHLCVBar,
        pos: PositionRecord,
        intrabar_stop_entry: bool,
    ) -> tuple[bool, LiquidationPriceSource]:
        if pos.side == "LONG":
            if bar.mark_low is not None:
                mark_extreme = bar.mark_low
                mark_open = bar.mark_open if bar.mark_open is not None else bar.open
                src: LiquidationPriceSource = "mark_price"
            else:
                mark_extreme = bar.low
                mark_open = bar.open
                src = "conservative_ohlc_proxy"

            if mark_extreme > pos.liquidation_price:
                return False, src

            # Liquidates before stop if:
            # (a) stop is at/below liquidation price,
            # (b) market gapped open at/below liquidation price, or
            # (c) mark price reached liquidation while last-price low never triggered stop.
            gapped_past_liq = (not intrabar_stop_entry) and (mark_open <= pos.liquidation_price)
            stop_beyond_liq = pos.current_stop_price <= pos.liquidation_price
            last_missed_stop = bar.low > pos.current_stop_price
            return bool(gapped_past_liq or stop_beyond_liq or last_missed_stop), src

        if bar.mark_high is not None:
            mark_extreme = bar.mark_high
            mark_open = bar.mark_open if bar.mark_open is not None else bar.open
            src = "mark_price"
        else:
            mark_extreme = bar.high
            mark_open = bar.open
            src = "conservative_ohlc_proxy"

        if mark_extreme < pos.liquidation_price:
            return False, src

        gapped_past_liq = (not intrabar_stop_entry) and (mark_open >= pos.liquidation_price)
        stop_beyond_liq = pos.current_stop_price >= pos.liquidation_price
        last_missed_stop = bar.high < pos.current_stop_price
        return bool(gapped_past_liq or stop_beyond_liq or last_missed_stop), src

    def _liquidate_position(
        self,
        *,
        pos: PositionRecord,
        bar_index: int,
        timestamp_ms: int,
        realized_cash: float,
    ) -> float:
        """Execute isolated-margin liquidation, capping leg loss at remaining isolated margin."""
        prev_state = pos.state.value
        qty = pos.open_qty
        liq_px = pos.liquidation_price
        taker_fee = qty * liq_px * self.config.cost_model.effective_taker_fee(self.contract)
        # In isolated margin, total equity lost on the liquidated leg equals remaining margin
        net_leg_loss = -pos.allocated_margin_usdt
        gross_leg_pnl = net_leg_loss + taker_fee

        realized_cash += net_leg_loss
        pos.exit_fees_usdt += taker_fee
        pos.gross_pnl_usdt += gross_leg_pnl
        pos.net_pnl_usdt += net_leg_loss
        pos.allocated_margin_usdt = 0.0
        pos.open_qty = 0.0
        pos.state = PositionState.CLOSED_LIQUIDATION
        pos.exit_bar = bar_index
        pos.exit_timestamp_ms = timestamp_ms
        pos.exit_legs.append(
            ExitFillLeg(
                bar_index=bar_index,
                timestamp_ms=timestamp_ms,
                qty=qty,
                raw_price=liq_px,
                exec_price=liq_px,
                fee_usdt=taker_fee,
                gross_pnl_usdt=gross_leg_pnl,
                net_leg_pnl_usdt=net_leg_loss,
                reason=f"Isolated liquidation ({pos.liquidation_source_used})",
            )
        )
        pos.transitions.append(
            StateTransitionEvent(
                bar_index=bar_index,
                timestamp_ms=timestamp_ms,
                from_state=prev_state,
                to_state=PositionState.CLOSED_LIQUIDATION.value,
                reason=f"Liquidated via {pos.liquidation_source_used}",
            )
        )
        return realized_cash

    def _close_position_leg(
        self,
        *,
        pos: PositionRecord,
        bar_index: int,
        timestamp_ms: int,
        leg_qty: float,
        raw_exit_price: float,
        is_maker: bool,
        new_state: PositionState,
        reason: str,
        via_gap: bool,
        ambiguous_bar: bool,
        realized_cash: float,
    ) -> float:
        prev_state = pos.state.value
        close_action = "SELL" if pos.side == "LONG" else "BUY"

        if is_maker:
            exec_px = raw_exit_price
            fee_rate = self.config.cost_model.effective_maker_fee(self.contract)
        else:
            exec_px = apply_adverse_execution_price(
                raw_exit_price,
                action=close_action,
                cost_config=self.config.cost_model,
            )
            fee_rate = self.config.cost_model.effective_taker_fee(self.contract)

        slip_cost = leg_qty * abs(exec_px - raw_exit_price)
        fee_usdt = leg_qty * exec_px * fee_rate
        if pos.side == "LONG":
            gross_pnl = leg_qty * (exec_px - pos.entry_price)
        else:
            gross_pnl = leg_qty * (pos.entry_price - exec_px)

        net_leg_pnl = gross_pnl - fee_usdt
        # Isolated-margin bankruptcy floor: leg loss cannot exceed allocated margin of that leg
        leg_margin_share = pos.allocated_margin_usdt * (leg_qty / pos.open_qty)
        if net_leg_pnl < -leg_margin_share:
            net_leg_pnl = -leg_margin_share
            gross_pnl = net_leg_pnl + fee_usdt

        realized_cash += net_leg_pnl
        pos.allocated_margin_usdt = max(0.0, pos.allocated_margin_usdt - leg_margin_share)
        pos.open_qty = max(0.0, round(pos.open_qty - leg_qty, 12))
        pos.exit_fees_usdt += fee_usdt
        pos.slippage_spread_cost_usdt += slip_cost
        pos.gross_pnl_usdt += gross_pnl
        pos.net_pnl_usdt += net_leg_pnl
        pos.state = new_state

        if ambiguous_bar:
            pos.ambiguous_exit_bar = True
        if via_gap and not pos.is_open:
            pos.exited_via_gap = True
        if not pos.is_open:
            pos.open_qty = 0.0
            pos.allocated_margin_usdt = 0.0
            pos.exit_bar = bar_index
            pos.exit_timestamp_ms = timestamp_ms

        pos.exit_legs.append(
            ExitFillLeg(
                bar_index=bar_index,
                timestamp_ms=timestamp_ms,
                qty=leg_qty,
                raw_price=raw_exit_price,
                exec_price=exec_px,
                fee_usdt=fee_usdt,
                gross_pnl_usdt=gross_pnl,
                net_leg_pnl_usdt=net_leg_pnl,
                reason=reason,
                via_gap=via_gap,
                ambiguous_bar=ambiguous_bar,
            )
        )
        pos.transitions.append(
            StateTransitionEvent(
                bar_index=bar_index,
                timestamp_ms=timestamp_ms,
                from_state=prev_state,
                to_state=new_state.value,
                reason=reason,
                ambiguous_bar=ambiguous_bar,
                gap_fill=via_gap,
            )
        )
        return realized_cash
