"""Testes unitários offline do Lote Empírico 31 (PORT_ALL_6 e MAX_NOTIONAL_1_5X_EQUITY)."""

from __future__ import annotations

import pytest

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import load_lab_config
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch11_exits import ExitModeSpec
from bitget_lab.research.batch29_new_templates import PortfolioMember29
from bitget_lab.research.batch30_stress_8h import simulate_batch30_portfolio
from bitget_lab.research.batch31_port_all_6 import (
    PORTFOLIO_ORDER_31,
    SLIP_SCENARIOS_31,
    simulate_batch31_portfolio,
)
from bitget_lab.risk import ContractSpec, StopModelConfig

EIGHT_HOURS = 8 * 3_600_000
BASE_TS = 1_750_003_200_000  # múltiplo exato de 24h UTC


def _contract(sym: str) -> ContractSpec:
    return ContractSpec(
        symbol=sym,
        tick_size=0.01,
        lot_size=0.01,
        min_qty=0.01,
        min_notional_usdt=5.0,
        max_leverage=50.0,
        maker_fee_rate=0.0002,
        taker_fee_rate=0.0006,
    )


def _bar(i: int, o: float, h: float, lo: float, c: float) -> OHLCVBar:
    ts = BASE_TS + i * EIGHT_HOURS
    return OHLCVBar(
        timestamp_ms=ts,
        close_timestamp_ms=ts + EIGHT_HOURS,
        open=o,
        high=h,
        low=lo,
        close=c,
        volume=1000.0,
        mark_open=o,
        mark_high=h,
        mark_low=lo,
        mark_close=c,
    )


def test_batch31_specs_and_safety_lock() -> None:
    assert LIVE_TRADING_ENABLED is False
    assert PORTFOLIO_ORDER_31 == (
        "PORT_ALL_4",
        "PORT_ALL_4_PLUS_C01",
        "PORT_ALL_4_PLUS_S54",
        "PORT_ALL_6",
        "PORT_ALL_6_NOTIONAL_1_5X",
    )
    assert [s[0] for s in SLIP_SCENARIOS_31] == ["SLIP_1X", "SLIP_2X", "SLIP_3X"]


def test_batch31_matches_batch30_and_notional_cap_reduces_exposure() -> None:
    cfg = load_lab_config()
    _, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    fixed_2r = ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0)

    bars = [
        _bar(0, 100.0, 100.2, 99.8, 100.0),
        _bar(1, 100.0, 102.5, 99.9, 102.0),  # bate TP 2.0R (stop em 99.6 -> tight stop)
        _bar(2, 102.0, 102.5, 101.5, 102.0),
    ]
    member = PortfolioMember29(
        champion_id="C01_LONG_8H",
        timeframe="8H",
        exit_mode=fixed_2r,
        stop_override="native",
        assets_data={"AAAUSDT": (_contract("AAAUSDT"), bars)},
        signals_by_sym={
            "AAAUSDT": [
                EntrySignal(
                    strategy_id="C01",
                    signal_bar_index=0,
                    side="LONG",
                    order_type="MARKET_NEXT_OPEN",
                    stop_config=StopModelConfig(mode="explicit"),
                    explicit_stop_price=99.6,
                )
            ]
        },
        atr_by_sym={"AAAUSDT": [0.5, 0.5, 0.5]},
        qvol_by_sym={"AAAUSDT": [0.0, 1000.0, 2000.0, 3000.0]},
    )

    r30 = simulate_batch30_portfolio(members=[member], profile=p50)["rows"][0]
    r31_base = simulate_batch31_portfolio(members=[member], profile=p50)["rows"][0]
    r31_cap = simulate_batch31_portfolio(
        members=[member], profile=p50, max_notional_equity_mult=1.5
    )["rows"][0]

    assert r31_base["trades_closed"] == r30["trades_closed"] == 1
    assert r31_base["net_return_usdt"] == pytest.approx(r30["net_return_usdt"])
    assert r31_base["max_drawdown_pct"] == pytest.approx(r30["max_drawdown_pct"])
    # 1.5x equity (75 USDT) < 50% margin * 5x (125 USDT) -> menor qty e menor retorno absoluto
    assert r31_cap["cap_scaled_count"] == 1
    assert r31_cap["net_return_usdt"] < r31_base["net_return_usdt"]


def test_batch31_slippage_monotonicity_and_subperiod_causality() -> None:
    cfg = load_lab_config()
    _, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    fixed_2r = ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0)

    bars = [
        _bar(0, 100.0, 100.4, 99.6, 100.0),
        _bar(1, 100.0, 104.8, 99.8, 104.2),
        _bar(2, 104.2, 104.8, 103.5, 104.2),
        _bar(3, 104.2, 104.8, 103.5, 104.2),
        _bar(4, 104.2, 110.0, 103.5, 109.0),
        _bar(5, 109.0, 110.0, 108.0, 109.0),
    ]
    bars_pert = [
        *bars[:3],
        _bar(3, 104.2, 200.0, 10.0, 20.0),
        _bar(4, 20.0, 300.0, 5.0, 250.0),
        _bar(5, 250.0, 260.0, 240.0, 250.0),
    ]
    sigs = {
        "AAAUSDT": [
            EntrySignal(
                strategy_id="S54",
                signal_bar_index=0,
                side="LONG",
                order_type="MARKET_NEXT_OPEN",
                stop_config=StopModelConfig(mode="explicit"),
                explicit_stop_price=98.0,
            ),
            EntrySignal(
                strategy_id="S54",
                signal_bar_index=3,
                side="LONG",
                order_type="MARKET_NEXT_OPEN",
                stop_config=StopModelConfig(mode="explicit"),
                explicit_stop_price=102.0,
            ),
        ]
    }
    m = PortfolioMember29(
        champion_id="S54_LONG_8H",
        timeframe="8H",
        exit_mode=fixed_2r,
        stop_override="native",
        assets_data={"AAAUSDT": (_contract("AAAUSDT"), bars)},
        signals_by_sym=sigs,
        atr_by_sym={"AAAUSDT": [1.0] * 6},
        qvol_by_sym={"AAAUSDT": [1000.0 * i for i in range(7)]},
    )
    m_pert = PortfolioMember29(
        champion_id="S54_LONG_8H",
        timeframe="8H",
        exit_mode=fixed_2r,
        stop_override="native",
        assets_data={"AAAUSDT": (_contract("AAAUSDT"), bars_pert)},
        signals_by_sym=sigs,
        atr_by_sym={"AAAUSDT": [1.0] * 6},
        qvol_by_sym={"AAAUSDT": [1000.0 * i for i in range(7)]},
    )

    s1 = simulate_batch31_portfolio(members=[m], profile=p50, exit_slip_mult=1.0)["rows"][0]
    s2 = simulate_batch31_portfolio(members=[m], profile=p50, exit_slip_mult=2.0)["rows"][0]
    s3 = simulate_batch31_portfolio(members=[m], profile=p50, exit_slip_mult=3.0)["rows"][0]
    assert s3["net_return_usdt"] < s2["net_return_usdt"] < s1["net_return_usdt"]

    cut = BASE_TS + 3 * EIGHT_HOURS
    r_orig = simulate_batch31_portfolio(
        members=[m], profile=p50, bar_start_ms=BASE_TS, bar_end_ms_exclusive=cut
    )["rows"][0]
    r_pert = simulate_batch31_portfolio(
        members=[m_pert], profile=p50, bar_start_ms=BASE_TS, bar_end_ms_exclusive=cut
    )["rows"][0]
    assert r_orig == r_pert
    assert r_orig["trades_closed"] == 1
