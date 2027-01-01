"""Testes unitários offline do Lote Empírico 28 (portfólio multi-estratégia e saídas HTF)."""

from __future__ import annotations

import pytest

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import load_lab_config
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch11_exits import ExitModeSpec
from bitget_lab.research.batch27_walkforward_mc import simulate_batch27_portfolio
from bitget_lab.research.batch28_portfolio_exits import (
    BLOCK_A_GROUPS,
    BLOCK_B_EXIT_RULES,
    PortfolioMemberInput,
    simulate_batch28_portfolio,
)
from bitget_lab.risk import ContractSpec, StopModelConfig

TWO_HOURS = 2 * 3_600_000
FOUR_HOURS = 4 * 3_600_000
SIX_HOURS = 6 * 3_600_000
BASE_TS = 1_750_003_200_000  # múltiplo exato de 24h UTC (para alinhamento 2H/4H/6H)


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


def test_batch28_specs_and_safety_lock() -> None:
    assert LIVE_TRADING_ENABLED is False
    assert [g[0] for g in BLOCK_A_GROUPS] == [
        "IND_C43_LS_2R",
        "IND_C05_SWING5",
        "IND_S32_LS_HYBRID",
        "IND_S14_LS_2R",
        "PORT_HTF_CORE",
        "PORT_ALL_4",
        "PORT_DUO_C05_S32",
        "PORT_DUO_C05_S14",
    ]
    assert BLOCK_B_EXIT_RULES == (
        "NATIVE",
        "BE_AT_1R",
        "TRAIL_ATR_2_0",
        "PARTIAL_50_AT_1_5R",
    )


def test_single_member_matches_batch27_exact_parity() -> None:
    cfg = load_lab_config()
    _, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    bars = [
        _bar(0, SIX_HOURS, 100.0, 100.5, 99.5, 100.0),
        _bar(1, SIX_HOURS, 100.0, 102.5, 99.8, 102.0),  # parcial 2R (stop 99.0)
        _bar(2, SIX_HOURS, 102.0, 104.0, 101.5, 103.5),
        _bar(3, SIX_HOURS, 103.5, 103.8, 100.0, 100.2),  # stop trailing
    ]
    sig = EntrySignal(
        strategy_id="S32",
        signal_bar_index=0,
        side="LONG",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="explicit"),
        explicit_stop_price=99.0,
    )
    ex = ExitModeSpec(
        "hybrid_p50_2_0r_be_trail",
        "4_hybrid",
        "Híbrido",
        partial_exit_r_multiple=2.0,
        partial_exit_fraction=0.5,
        move_stop_to_breakeven_on_partial=True,
        trailing_atr_multiplier=2.0,
    )
    assets = {"AAAUSDT": (_contract("AAAUSDT"), bars)}
    sigs = {"AAAUSDT": [sig]}
    atrs = {"AAAUSDT": [0.8] * 4}
    qvols = {"AAAUSDT": [1000.0 * i for i in range(5)]}

    b27 = simulate_batch27_portfolio(
        assets_data=assets,
        signals_by_sym=sigs,
        atr_by_sym=atrs,
        qvol_by_sym=qvols,
        exit_mode=ex,
        timeframe="6H",
        profile=p50,
    )["rows"][0]
    b28 = simulate_batch28_portfolio(
        members=[
            PortfolioMemberInput(
                champion_id="S32_LS_HYBRID",
                timeframe="6H",
                exit_mode=ex,
                stop_override="native",
                assets_data=assets,
                signals_by_sym=sigs,
                atr_by_sym=atrs,
                qvol_by_sym=qvols,
            )
        ],
        profile=p50,
    )["rows"][0]
    assert b28["trades_closed"] == b27["trades_closed"]
    assert b28["net_return_usdt"] == pytest.approx(b27["net_return_usdt"])
    assert b28["max_drawdown_pct"] == pytest.approx(b27["max_drawdown_pct"])


def test_multi_tf_portfolio_enforces_max_one_per_symbol_and_two_global_slots() -> None:
    cfg = load_lab_config()
    _, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    fixed_2r = ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0)

    # S14 (6H) abre AAAUSDT no t=6h (fica aberta até t=12h)
    bars_6h = {
        "AAAUSDT": (
            _contract("AAAUSDT"),
            [
                _bar(0, SIX_HOURS, 100.0, 100.5, 99.5, 100.0),
                _bar(1, SIX_HOURS, 100.0, 100.8, 99.6, 100.5),
                _bar(2, SIX_HOURS, 100.5, 101.0, 99.8, 100.5),
            ],
        ),
        "BBBUSDT": (
            _contract("BBBUSDT"),
            [
                _bar(0, SIX_HOURS, 100.0, 100.5, 99.5, 100.0),
                _bar(1, SIX_HOURS, 100.0, 100.8, 99.6, 100.5),
                _bar(2, SIX_HOURS, 100.5, 101.0, 99.8, 100.5),
            ],
        ),
    }
    sigs_6h = {
        "AAAUSDT": [
            EntrySignal(
                strategy_id="S14",
                signal_bar_index=0,
                side="LONG",
                order_type="MARKET_NEXT_OPEN",
                stop_config=StopModelConfig(mode="explicit"),
                explicit_stop_price=98.0,
            )
        ],
        "BBBUSDT": [
            EntrySignal(
                strategy_id="S14",
                signal_bar_index=0,
                side="LONG",
                order_type="MARKET_NEXT_OPEN",
                stop_config=StopModelConfig(mode="explicit"),
                explicit_stop_price=98.0,
            )
        ],
    }

    # C43 (2H) dispara em t=8h (enquanto ambos os slots 6H estão abertos)
    bars_2h = {
        "CCCUSDT": (
            _contract("CCCUSDT"),
            [_bar(i, TWO_HOURS, 100.0, 100.5, 99.5, 100.0) for i in range(8)],
        ),
        "AAAUSDT": (
            _contract("AAAUSDT"),
            [_bar(i, TWO_HOURS, 100.0, 100.5, 99.5, 100.0) for i in range(8)],
        ),
    }
    sigs_2h = {
        "CCCUSDT": [
            EntrySignal(
                strategy_id="C43",
                signal_bar_index=3,  # fecha em t=8h
                side="LONG",
                order_type="MARKET_NEXT_OPEN",
                stop_config=StopModelConfig(mode="explicit"),
                explicit_stop_price=98.0,
            )
        ],
        "AAAUSDT": [
            EntrySignal(
                strategy_id="C43",
                signal_bar_index=3,
                side="LONG",
                order_type="MARKET_NEXT_OPEN",
                stop_config=StopModelConfig(mode="explicit"),
                explicit_stop_price=98.0,
            )
        ],
    }

    res = simulate_batch28_portfolio(
        members=[
            PortfolioMemberInput(
                champion_id="S14_LS_2R",
                timeframe="6H",
                exit_mode=fixed_2r,
                stop_override="native",
                assets_data=bars_6h,
                signals_by_sym=sigs_6h,
                atr_by_sym={s: [1.0] * 3 for s in bars_6h},
                qvol_by_sym={s: [1000.0 * i for i in range(4)] for s in bars_6h},
            ),
            PortfolioMemberInput(
                champion_id="C43_LS_2R",
                timeframe="2H",
                exit_mode=fixed_2r,
                stop_override="native",
                assets_data=bars_2h,
                signals_by_sym=sigs_2h,
                atr_by_sym={s: [1.0] * 8 for s in bars_2h},
                qvol_by_sym={s: [1000.0 * i for i in range(9)] for s in bars_2h},
            ),
        ],
        profile=p50,
    )["rows"][0]
    assert res["rej_maxP"] == 2

    # Agora apenas 1 posição 6H aberta em AAAUSDT; sinal 2H em AAAUSDT deve cair em rej_symBusy
    res_sym = simulate_batch28_portfolio(
        members=[
            PortfolioMemberInput(
                champion_id="S14_LS_2R",
                timeframe="6H",
                exit_mode=fixed_2r,
                stop_override="native",
                assets_data={"AAAUSDT": bars_6h["AAAUSDT"]},
                signals_by_sym={"AAAUSDT": sigs_6h["AAAUSDT"]},
                atr_by_sym={"AAAUSDT": [1.0] * 3},
                qvol_by_sym={"AAAUSDT": [1000.0 * i for i in range(4)]},
            ),
            PortfolioMemberInput(
                champion_id="C43_LS_2R",
                timeframe="2H",
                exit_mode=fixed_2r,
                stop_override="native",
                assets_data={"AAAUSDT": bars_2h["AAAUSDT"]},
                signals_by_sym={"AAAUSDT": sigs_2h["AAAUSDT"]},
                atr_by_sym={"AAAUSDT": [1.0] * 8},
                qvol_by_sym={"AAAUSDT": [1000.0 * i for i in range(9)]},
            ),
        ],
        profile=p50,
    )["rows"][0]
    assert res_sym["rej_symBusy"] == 1


def test_block_b_exit_rules_causal_be_trail_and_partial_1_5r() -> None:
    cfg = load_lab_config()
    _, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    fixed_2r = ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R", target_r_multiple=2.0)

    # Stop inicial 98.0 (1R = ~2.02 -> +1R ~= 102.04, +1.5R ~= 103.05, +2R ~= 104.06)
    bars = [
        _bar(0, FOUR_HOURS, 100.0, 100.2, 99.8, 100.0),
        _bar(1, FOUR_HOURS, 100.0, 102.5, 99.5, 102.0),  # atinge +1R no fechamento
        _bar(2, FOUR_HOURS, 102.0, 102.2, 99.9, 101.0),  # volta abaixo da entrada (BE aciona)
        _bar(3, FOUR_HOURS, 101.0, 101.2, 97.5, 98.0),  # stop original se não houver BE
    ]
    assets = {"AAAUSDT": (_contract("AAAUSDT"), bars)}
    sigs = {
        "AAAUSDT": [
            EntrySignal(
                strategy_id="S14",
                signal_bar_index=0,
                side="LONG",
                order_type="MARKET_NEXT_OPEN",
                stop_config=StopModelConfig(mode="explicit"),
                explicit_stop_price=98.0,
            )
        ]
    }

    def _run(rule: str) -> dict:
        return simulate_batch28_portfolio(
            members=[
                PortfolioMemberInput(
                    champion_id="S14_LS_2R",
                    timeframe="4H",
                    exit_mode=fixed_2r,
                    stop_override="native",
                    assets_data=assets,
                    signals_by_sym=sigs,
                    atr_by_sym={"AAAUSDT": [0.5] * 4},
                    qvol_by_sym={"AAAUSDT": [1000.0 * i for i in range(5)]},
                    exit_rule=rule,  # type: ignore[arg-type]
                )
            ],
            profile=p50,
        )["rows"][0]

    r_nat = _run("NATIVE")
    r_be = _run("BE_AT_1R")
    r_tr = _run("TRAIL_ATR_2_0")
    assert r_be["net_return_usdt"] > r_nat["net_return_usdt"]
    assert r_tr["net_return_usdt"] > r_be["net_return_usdt"]

    # Teste PARTIAL_50_AT_1_5R: bate +1.5R na barra 1 e volta para BE na barra 2
    bars_p = [
        _bar(0, FOUR_HOURS, 100.0, 100.2, 99.8, 100.0),
        _bar(1, FOUR_HOURS, 100.0, 103.3, 99.5, 102.0),  # bate +1.5R (sem bater +2R)
        _bar(2, FOUR_HOURS, 102.0, 102.2, 99.5, 100.0),  # fecha restante no BE
        _bar(3, FOUR_HOURS, 100.0, 100.2, 97.0, 97.5),
    ]
    r_p15 = simulate_batch28_portfolio(
        members=[
            PortfolioMemberInput(
                champion_id="S14_LS_2R",
                timeframe="4H",
                exit_mode=fixed_2r,
                stop_override="native",
                assets_data={"AAAUSDT": (_contract("AAAUSDT"), bars_p)},
                signals_by_sym=sigs,
                atr_by_sym={"AAAUSDT": [0.5] * 4},
                qvol_by_sym={"AAAUSDT": [1000.0 * i for i in range(5)]},
                exit_rule="PARTIAL_50_AT_1_5R",
            )
        ],
        profile=p50,
    )["rows"][0]
    assert r_p15["trades_closed"] == 1
    assert r_p15["net_return_usdt"] > 0.0
