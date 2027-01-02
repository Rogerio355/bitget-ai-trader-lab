"""Testes unitários offline do Lote Empírico 29 (novos templates e impacto no PORT_ALL_4)."""

from __future__ import annotations

import pytest

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import load_lab_config
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch11_exits import ExitModeSpec
from bitget_lab.research.batch28_portfolio_exits import (
    PortfolioMemberInput,
    simulate_batch28_portfolio,
)
from bitget_lab.research.batch29_new_templates import (
    EXCLUDED_PROMOTED_TEMPLATES,
    PortfolioMember29,
    build_single_tf_index,
    get_batch29_templates,
    passes_survivor_gate,
    simulate_batch29_portfolio,
    simulate_batch29_single_tf_indexed,
)
from bitget_lab.risk import ContractSpec, StopModelConfig

ONE_HOUR = 3_600_000
TWO_HOURS = 2 * ONE_HOUR
SIX_HOURS = 6 * ONE_HOUR
EIGHT_HOURS = 8 * ONE_HOUR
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


def _bar(i: int, span_ms: int, o: float, h: float, lo: float, c: float) -> OHLCVBar:
    ts = BASE_TS + i * span_ms
    return OHLCVBar(
        timestamp_ms=ts,
        close_timestamp_ms=ts + span_ms,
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


def test_template_selection_excludes_promoted_and_mtf() -> None:
    assert LIVE_TRADING_ENABLED is False
    kept, promoted, skipped_mtf = get_batch29_templates()
    assert len(promoted) == 10
    assert set(promoted) == EXCLUDED_PROMOTED_TEMPLATES
    assert sorted(skipped_mtf) == ["S67", "S68", "S69", "S70", "S71"]
    assert len(kept) == 107
    assert not (set(kept) & set(promoted))
    assert not (set(kept) & set(skipped_mtf))
    assert len(kept) + len(promoted) + len(skipped_mtf) == 122


def test_passes_survivor_gate_enforces_all_thresholds() -> None:
    ok = {
        "trades_closed": 30,
        "stress_003_net_pct": 0.01,
        "profit_factor": 1.25,
        "max_drawdown_pct": 30.0,
    }
    assert passes_survivor_gate(ok, ok) is True
    assert passes_survivor_gate({**ok, "trades_closed": 29}, ok) is False
    assert passes_survivor_gate(ok, {**ok, "stress_003_net_pct": 0.0}) is False
    assert passes_survivor_gate({**ok, "profit_factor": 1.249}, ok) is False
    assert passes_survivor_gate(ok, {**ok, "profit_factor": None}) is False
    assert passes_survivor_gate({**ok, "max_drawdown_pct": 30.01}, ok) is False


def test_batch29_matches_batch28_exact_parity_multi_tf() -> None:
    cfg = load_lab_config()
    _, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    fixed_2r = ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0)

    bars_6h = {
        "AAAUSDT": (
            _contract("AAAUSDT"),
            [
                _bar(0, SIX_HOURS, 100.0, 100.5, 99.5, 100.0),
                _bar(1, SIX_HOURS, 100.0, 102.5, 99.8, 102.0),
                _bar(2, SIX_HOURS, 102.0, 103.0, 101.0, 102.5),
            ],
        )
    }
    sigs_6h = {
        "AAAUSDT": [
            EntrySignal(
                strategy_id="S14",
                signal_bar_index=0,
                side="LONG",
                order_type="MARKET_NEXT_OPEN",
                stop_config=StopModelConfig(mode="explicit"),
                explicit_stop_price=99.0,
            )
        ]
    }
    bars_2h = {
        "BBBUSDT": (
            _contract("BBBUSDT"),
            [
                _bar(i, TWO_HOURS, 100.0, 100.5 + (0.4 if i == 5 else 0.0), 99.5, 100.1)
                for i in range(10)
            ],
        )
    }
    sigs_2h = {
        "BBBUSDT": [
            EntrySignal(
                strategy_id="C43",
                signal_bar_index=2,
                side="LONG",
                order_type="MARKET_NEXT_OPEN",
                stop_config=StopModelConfig(mode="explicit"),
                explicit_stop_price=99.0,
            )
        ]
    }

    r28 = simulate_batch28_portfolio(
        members=[
            PortfolioMemberInput(
                champion_id="S14_LS_2R",
                timeframe="6H",
                exit_mode=fixed_2r,
                stop_override="native",
                assets_data=bars_6h,
                signals_by_sym=sigs_6h,
                atr_by_sym={"AAAUSDT": [0.8] * 3},
                qvol_by_sym={"AAAUSDT": [1000.0 * i for i in range(4)]},
            ),
            PortfolioMemberInput(
                champion_id="C43_LS_2R",
                timeframe="2H",
                exit_mode=fixed_2r,
                stop_override="native",
                assets_data=bars_2h,
                signals_by_sym=sigs_2h,
                atr_by_sym={"BBBUSDT": [0.5] * 10},
                qvol_by_sym={"BBBUSDT": [1000.0 * i for i in range(11)]},
            ),
        ],
        profile=p50,
    )["rows"][0]

    r29 = simulate_batch29_portfolio(
        members=[
            PortfolioMember29(
                champion_id="S14_LS_2R",
                timeframe="6H",
                exit_mode=fixed_2r,
                stop_override="native",
                assets_data=bars_6h,
                signals_by_sym=sigs_6h,
                atr_by_sym={"AAAUSDT": [0.8] * 3},
                qvol_by_sym={"AAAUSDT": [1000.0 * i for i in range(4)]},
            ),
            PortfolioMember29(
                champion_id="C43_LS_2R",
                timeframe="2H",
                exit_mode=fixed_2r,
                stop_override="native",
                assets_data=bars_2h,
                signals_by_sym=sigs_2h,
                atr_by_sym={"BBBUSDT": [0.5] * 10},
                qvol_by_sym={"BBBUSDT": [1000.0 * i for i in range(11)]},
            ),
        ],
        profile=p50,
    )["rows"][0]

    assert r29["trades_closed"] == r28["trades_closed"]
    assert r29["net_return_usdt"] == pytest.approx(r28["net_return_usdt"])
    assert r29["max_drawdown_pct"] == pytest.approx(r28["max_drawdown_pct"])


def test_batch29_supports_1h_and_8h_shared_portfolio() -> None:
    cfg = load_lab_config()
    _, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    fixed_2r = ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0)

    bars_1h = {
        "AAAUSDT": (
            _contract("AAAUSDT"),
            [_bar(i, ONE_HOUR, 100.0, 103.0 if i == 2 else 100.5, 99.5, 100.2) for i in range(12)],
        )
    }
    bars_8h = {
        "BBBUSDT": (
            _contract("BBBUSDT"),
            [
                _bar(i, EIGHT_HOURS, 100.0, 103.0 if i == 1 else 100.5, 99.5, 100.2)
                for i in range(3)
            ],
        )
    }
    res = simulate_batch29_portfolio(
        members=[
            PortfolioMember29(
                champion_id="T1_1H",
                timeframe="1H",
                exit_mode=fixed_2r,
                stop_override="native",
                assets_data=bars_1h,
                signals_by_sym={
                    "AAAUSDT": [
                        EntrySignal(
                            strategy_id="S01",
                            signal_bar_index=0,
                            side="LONG",
                            order_type="MARKET_NEXT_OPEN",
                            stop_config=StopModelConfig(mode="explicit"),
                            explicit_stop_price=99.0,
                        )
                    ]
                },
                atr_by_sym={"AAAUSDT": [0.5] * 12},
                qvol_by_sym={"AAAUSDT": [1000.0 * i for i in range(13)]},
            ),
            PortfolioMember29(
                champion_id="T2_8H",
                timeframe="8H",
                exit_mode=fixed_2r,
                stop_override="native",
                assets_data=bars_8h,
                signals_by_sym={
                    "BBBUSDT": [
                        EntrySignal(
                            strategy_id="S02",
                            signal_bar_index=0,
                            side="LONG",
                            order_type="MARKET_NEXT_OPEN",
                            stop_config=StopModelConfig(mode="explicit"),
                            explicit_stop_price=99.0,
                        )
                    ]
                },
                atr_by_sym={"BBBUSDT": [0.5] * 3},
                qvol_by_sym={"BBBUSDT": [1000.0 * i for i in range(4)]},
            ),
        ],
        profile=p50,
    )["rows"][0]
    assert res["trades_closed"] == 2
    assert res["net_return_usdt"] > 0.0


def test_single_tf_indexed_matches_batch29_portfolio_exact_parity() -> None:
    cfg = load_lab_config()
    _, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    fixed_2r = ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0)

    bars = {
        "AAAUSDT": (
            _contract("AAAUSDT"),
            [
                _bar(i, ONE_HOUR, 100.0, 103.0 if i == 3 else 100.6, 99.4, 100.1)
                for i in range(10)
            ],
        ),
        "BBBUSDT": (
            _contract("BBBUSDT"),
            [
                _bar(i, ONE_HOUR, 100.0, 100.4, 98.5 if i == 4 else 99.6, 99.9)
                for i in range(10)
            ],
        ),
    }
    sigs = {
        "AAAUSDT": [
            EntrySignal(
                strategy_id="S01",
                signal_bar_index=0,
                side="LONG",
                order_type="MARKET_NEXT_OPEN",
                stop_config=StopModelConfig(mode="explicit"),
                explicit_stop_price=99.0,
            )
        ],
        "BBBUSDT": [
            EntrySignal(
                strategy_id="S01",
                signal_bar_index=1,
                side="LONG",
                order_type="MARKET_NEXT_OPEN",
                stop_config=StopModelConfig(mode="explicit"),
                explicit_stop_price=99.0,
            )
        ],
    }
    atrs = {s: [0.5] * 10 for s in bars}
    qvols = {s: [1000.0 * i for i in range(11)] for s in bars}
    idx = build_single_tf_index(
        timeframe="1H", assets_data=bars, atr_by_sym=atrs, qvol_by_sym=qvols
    )
    fast = simulate_batch29_single_tf_indexed(
        index=idx, signals_by_sym=sigs, profile=p50
    )["rows"][0]
    ref = simulate_batch29_portfolio(
        members=[
            PortfolioMember29(
                champion_id="S01",
                timeframe="1H",
                exit_mode=fixed_2r,
                stop_override="native",
                assets_data=bars,
                signals_by_sym=sigs,
                atr_by_sym=atrs,
                qvol_by_sym=qvols,
            )
        ],
        profile=p50,
    )["rows"][0]
    assert fast["trades_closed"] == ref["trades_closed"] == 2
    assert fast["net_return_usdt"] == pytest.approx(ref["net_return_usdt"])
    assert fast["max_drawdown_pct"] == pytest.approx(ref["max_drawdown_pct"])
    assert fast["stress_003_net_pct"] == pytest.approx(ref["stress_003_net_pct"])

