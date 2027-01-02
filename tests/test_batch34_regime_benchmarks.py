"""Testes unitários offline do Lote Empírico 34 (Regime BTC e controle de DD)."""

from __future__ import annotations

import pytest

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import load_lab_config
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch11_exits import ExitModeSpec
from bitget_lab.research.batch29_new_templates import PortfolioMember29
from bitget_lab.research.batch31_port_all_6 import simulate_batch31_portfolio
from bitget_lab.research.batch34_regime_benchmarks import (
    BENCHMARKS_34,
    DEFAULT_MC_ITERATIONS_34,
    DEFAULT_MC_SEED_34,
    RULE_ORDER_34,
    RULES_34,
    RuleSpec34,
    apply_c43_btc_regime_filter,
    simulate_batch34_portfolio,
)
from bitget_lab.risk import ContractSpec, StopModelConfig

TWO_HOURS = 2 * 3_600_000
FOUR_HOURS = 4 * 3_600_000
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


def _bar(i: int, o: float, h: float, lo: float, c: float, step_ms: int = TWO_HOURS) -> OHLCVBar:
    ts = BASE_TS + i * step_ms
    return OHLCVBar(
        timestamp_ms=ts,
        close_timestamp_ms=ts + step_ms,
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


def test_batch34_specs_and_safety_lock() -> None:
    assert LIVE_TRADING_ENABLED is False
    assert DEFAULT_MC_ITERATIONS_34 == 10_000
    assert DEFAULT_MC_SEED_34 == 340001
    assert [b.portfolio_id for b in BENCHMARKS_34] == [
        "PORT_ALL_4_PLUS_C01",
        "PORT_ALL_6_NOTIONAL_1_5X",
    ]
    assert RULE_ORDER_34 == (
        "BASELINE",
        "DD_PAUSE_15_HALF_RISK",
        "DD_PAUSE_20_HALF_RISK",
        "LOSS_STREAK_4_HALF_RISK",
        "NO_C43_AGAINST_BTC_EMA200",
    )


def test_batch34_baseline_matches_batch31_and_loss_streak_halves_risk() -> None:
    cfg = load_lab_config()
    _, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    fixed_2r = ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0)

    # 5 trades seguidos: 4 stops (perdem 2% cada) + 1 stop final (com risco pela metade no LS4)
    bars: list[OHLCVBar] = []
    sigs: list[EntrySignal] = []
    for k in range(5):
        s_idx = k * 2
        e_idx = s_idx + 1
        bars.append(_bar(s_idx, 100.0, 100.2, 99.8, 100.0))
        bars.append(_bar(e_idx, 100.0, 100.1, 96.0, 96.5))  # atinge stop em 98.0
        sigs.append(
            EntrySignal(
                strategy_id="C43",
                signal_bar_index=s_idx,
                side="LONG",
                order_type="MARKET_NEXT_OPEN",
                stop_config=StopModelConfig(mode="explicit"),
                explicit_stop_price=98.0,
            )
        )
    bars.append(_bar(10, 96.5, 97.0, 96.0, 96.5))
    member = PortfolioMember29(
        champion_id="C43_LS_2R",
        timeframe="2H",
        exit_mode=fixed_2r,
        stop_override="native",
        assets_data={"AAAUSDT": (_contract("AAAUSDT"), bars)},
        signals_by_sym={"AAAUSDT": sigs},
        atr_by_sym={"AAAUSDT": [1.0] * len(bars)},
        qvol_by_sym={"AAAUSDT": [1000.0 * i for i in range(len(bars) + 1)]},
    )

    r31 = simulate_batch31_portfolio(members=[member], profile=p50)["rows"][0]
    r34_base = simulate_batch34_portfolio(
        members=[member], profile=p50, rule=RULES_34[0]
    )["rows"][0]
    r34_ls4 = simulate_batch34_portfolio(
        members=[member],
        profile=p50,
        rule=RuleSpec34(
            "LOSS_STREAK_4_HALF_RISK", loss_streak_trigger=4, loss_streak_cooldown_trades=5
        ),
    )["rows"][0]

    assert r34_base["trades_closed"] == r31["trades_closed"] == 5
    assert r34_base["net_return_usdt"] == pytest.approx(r31["net_return_usdt"])
    assert r34_base["half_risk_entries_count"] == 0
    # 5º trade roda com risco pela metade -> perda total menor que baseline
    assert r34_ls4["half_risk_entries_count"] == 1
    assert r34_ls4["net_return_usdt"] > r34_base["net_return_usdt"]


def test_batch34_dd_pause_halves_risk_above_threshold() -> None:
    cfg = load_lab_config()
    _, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    fixed_2r = ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0)

    # 10 stops seguidos de 2% levam DD para > 15% e ativam DD_PAUSE_15_HALF_RISK
    bars: list[OHLCVBar] = []
    sigs: list[EntrySignal] = []
    for k in range(10):
        s_idx = k * 2
        e_idx = s_idx + 1
        bars.append(_bar(s_idx, 100.0, 100.2, 99.8, 100.0))
        bars.append(_bar(e_idx, 100.0, 100.1, 96.0, 96.5))
        sigs.append(
            EntrySignal(
                strategy_id="C43",
                signal_bar_index=s_idx,
                side="LONG",
                order_type="MARKET_NEXT_OPEN",
                stop_config=StopModelConfig(mode="explicit"),
                explicit_stop_price=98.0,
            )
        )
    bars.append(_bar(20, 96.5, 97.0, 96.0, 96.5))
    member = PortfolioMember29(
        champion_id="C43_LS_2R",
        timeframe="2H",
        exit_mode=fixed_2r,
        stop_override="native",
        assets_data={"AAAUSDT": (_contract("AAAUSDT"), bars)},
        signals_by_sym={"AAAUSDT": sigs},
        atr_by_sym={"AAAUSDT": [1.0] * len(bars)},
        qvol_by_sym={"AAAUSDT": [1000.0 * i for i in range(len(bars) + 1)]},
    )

    base = simulate_batch34_portfolio(members=[member], profile=p50, rule=RULES_34[0])["rows"][0]
    dd15 = simulate_batch34_portfolio(
        members=[member],
        profile=p50,
        rule=RuleSpec34("DD_PAUSE_15_HALF_RISK", dd_half_risk_threshold_pct=15.0),
    )["rows"][0]
    assert dd15["half_risk_entries_count"] >= 1
    assert dd15["max_drawdown_pct"] < base["max_drawdown_pct"]


def test_batch34_btc_regime_filter_and_universe_fallback() -> None:
    # BTCUSDT em alta (acima da EMA200 4H) -> mantém LONG, bloqueia SHORT
    btc_4h = [_bar(i, 100.0 + i, 101.0 + i, 99.0 + i, 100.5 + i, FOUR_HOURS) for i in range(210)]
    ltf_bars = [
        OHLCVBar(
            timestamp_ms=btc_4h[-1].timestamp_ms,
            close_timestamp_ms=btc_4h[-1].close_timestamp_ms,
            open=10.0,
            high=10.5,
            low=9.5,
            close=10.2,
            volume=100.0,
        )
    ]
    sigs_map = {
        "AAAUSDT": [
            EntrySignal(
                strategy_id="C43",
                signal_bar_index=0,
                side="LONG",
                order_type="MARKET_NEXT_OPEN",
                stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
            ),
            EntrySignal(
                strategy_id="C43",
                signal_bar_index=0,
                side="SHORT",
                order_type="MARKET_NEXT_OPEN",
                stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
            ),
        ]
    }
    assets = {"AAAUSDT": (_contract("AAAUSDT"), ltf_bars)}

    kept_btc, src_btc, blk_btc = apply_c43_btc_regime_filter(
        sigs_map, assets, {"BTCUSDT": btc_4h}
    )
    assert src_btc == "BTCUSDT_4H_EMA200_CAUSAL"
    assert blk_btc == 1
    assert [s.side for s in kept_btc["AAAUSDT"]] == ["LONG"]

    # Sem BTCUSDT -> fallback pela amplitude causal do universo (tudo em alta -> só LONG)
    kept_fb, src_fb, blk_fb = apply_c43_btc_regime_filter(
        sigs_map, assets, {"ETHUSDT": btc_4h, "SOLUSDT": btc_4h}
    )
    assert src_fb == "UNIVERSE_BREADTH_4H_EMA200_CAUSAL"
    assert blk_fb == 1
    assert [s.side for s in kept_fb["AAAUSDT"]] == ["LONG"]
