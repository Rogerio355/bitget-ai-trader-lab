"""Unit tests for Empirical Batch 32: slots, directional cap, and causal tie-breakers."""

from __future__ import annotations

import pytest

from bitget_lab.catalog import load_lab_config
from bitget_lab.engine import EntrySignal, OHLCVBar
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch29_new_templates import _FIXED_2R_SPEC, PortfolioMember29
from bitget_lab.research.batch31_port_all_6 import simulate_batch31_portfolio
from bitget_lab.research.batch32_slots_tiebreaker import (
    VARIANTS_32,
    simulate_batch32_portfolio,
)
from bitget_lab.risk import ContractSpec, ExitManagementConfig, StopModelConfig

ONE_HOUR_MS = 3_600_000
BASE_TS = 1_760_000_000_000


def _make_contract(symbol: str) -> ContractSpec:
    return ContractSpec(
        symbol=symbol,
        tick_size=0.01,
        lot_size=0.01,
        min_qty=0.01,
        min_notional_usdt=5.0,
        max_leverage=20.0,
        maker_fee_rate=0.0002,
        taker_fee_rate=0.0006,
    )


def _make_bars(
    hours: int,
    *,
    n_bars: int = 12,
    base_px: float = 100.0,
    spread: float = 1.0,
    vol: float = 1_000.0,
    drift: float = 0.0,
) -> tuple[OHLCVBar, ...]:
    step = hours * ONE_HOUR_MS
    bars: list[OHLCVBar] = []
    for i in range(n_bars):
        o = base_px + drift * i
        c = o + 0.1
        h = max(o, c) + spread
        lo = min(o, c) - spread
        bars.append(
            OHLCVBar(
                timestamp_ms=BASE_TS + i * step,
                close_timestamp_ms=BASE_TS + (i + 1) * step,
                open=o,
                high=h,
                low=lo,
                close=c,
                volume=vol,
                mark_open=o,
                mark_high=h,
                mark_low=lo,
                mark_close=c,
            )
        )
    return tuple(bars)


def _cum_qvol(bars: tuple[OHLCVBar, ...], q_per_bar: float) -> list[float]:
    out = [0.0]
    for _ in bars:
        out.append(out[-1] + q_per_bar)
    return out


def _mkt_sig(
    strategy_id: str,
    bar_idx: int,
    side: str,
) -> EntrySignal:
    return EntrySignal(
        strategy_id=strategy_id,
        signal_bar_index=bar_idx,
        side=side,  # type: ignore[arg-type]
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
        exit_config=ExitManagementConfig(target_r_multiple=2.0, allow_signal_exit=False),
        expiry_bars=1,
    )


def _variant(vid: str):
    return next(v for v in VARIANTS_32 if v.variant_id == vid)


def test_batch32_baseline_exact_parity_with_batch31() -> None:
    cfg = load_lab_config()
    prof_ref = cfg.account_profiles["reference_baseline"]
    _, p50 = _derive_batch3_profiles(prof_ref)

    b2 = _make_bars(2, n_bars=20, base_px=100.0, spread=2.0, drift=0.5)
    b8 = _make_bars(8, n_bars=5, base_px=100.0, spread=2.0, drift=2.0)

    m2 = PortfolioMember29(
        champion_id="C43_LS_2R",
        timeframe="2H",
        exit_mode=_FIXED_2R_SPEC,
        stop_override="native",
        assets_data={"AAAUSDT": (_make_contract("AAAUSDT"), b2)},
        signals_by_sym={"AAAUSDT": [_mkt_sig("C43", 3, "LONG")]},
        atr_by_sym={"AAAUSDT": [2.0] * len(b2)},
        qvol_by_sym={"AAAUSDT": _cum_qvol(b2, 5_000_000.0)},
    )
    m8 = PortfolioMember29(
        champion_id="C01_LONG_8H",
        timeframe="8H",
        exit_mode=_FIXED_2R_SPEC,
        stop_override="native",
        assets_data={"BBBUSDT": (_make_contract("BBBUSDT"), b8)},
        signals_by_sym={"BBBUSDT": [_mkt_sig("C01", 0, "LONG")]},
        atr_by_sym={"BBBUSDT": [2.5] * len(b8)},
        qvol_by_sym={"BBBUSDT": _cum_qvol(b8, 2_000_000.0)},
    )

    for notional_cap in (None, 1.5):
        r31 = simulate_batch31_portfolio(
            members=[m2, m8],
            profile=p50,
            max_margin_fraction_of_cash=0.50,
            max_notional_equity_mult=notional_cap,
            exit_slip_mult=2.0,
        )
        r32 = simulate_batch32_portfolio(
            members=[m2, m8],
            profile=p50,
            variant=_variant("BASELINE_2S_FREE_VOL"),
            max_margin_fraction_of_cash=0.50,
            max_notional_equity_mult=notional_cap,
            exit_slip_mult=2.0,
        )
        t31, t32 = r31["rows"][0], r32["rows"][0]
        assert t31["trades_closed"] == t32["trades_closed"]
        assert t31["net_return_usdt"] == t32["net_return_usdt"]
        assert t31["max_drawdown_pct"] == t32["max_drawdown_pct"]
        assert t31["cap_scaled_count"] == t32["cap_scaled_count"]


def test_variation_a_slots_and_variation_b_max_1_per_side() -> None:
    cfg = load_lab_config()
    prof_ref = cfg.account_profiles["reference_baseline"]
    _, p50 = _derive_batch3_profiles(prof_ref)

    b2 = _make_bars(2, n_bars=8, base_px=100.0, spread=1.0, drift=0.0)
    # 3 sinais LONG simultâneos fechando na barra 0 (abrem na barra 1)
    assets = {s: (_make_contract(s), b2) for s in ("AAAUSDT", "BBBUSDT", "CCCUSDT")}
    sigs = {s: [_mkt_sig("C43", 0, "LONG")] for s in assets}
    atrs = {s: [2.0] * len(b2) for s in assets}
    qvols = {
        "AAAUSDT": _cum_qvol(b2, 3_000_000.0),
        "BBBUSDT": _cum_qvol(b2, 2_000_000.0),
        "CCCUSDT": _cum_qvol(b2, 1_000_000.0),
    }
    m = PortfolioMember29(
        champion_id="C43_LS_2R",
        timeframe="2H",
        exit_mode=_FIXED_2R_SPEC,
        stop_override="native",
        assets_data=assets,
        signals_by_sym=sigs,
        atr_by_sym=atrs,
        qvol_by_sym=qvols,
    )

    # 1_SLOT -> apenas 1 abre, 2 rejeitadas por MAX_POSITIONS_REACHED
    r1 = simulate_batch32_portfolio(members=[m], profile=p50, variant=_variant("1_SLOT"))
    assert r1["rows"][0]["rej_maxP"] == 2

    # 2_SLOTS baseline -> 2 abrem, 1 rejeitada por MAX_POSITIONS_REACHED
    r2 = simulate_batch32_portfolio(
        members=[m], profile=p50, variant=_variant("BASELINE_2S_FREE_VOL")
    )
    assert r2["rows"][0]["rej_maxP"] == 1
    assert r2["rows"][0]["rej_maxSide"] == 0

    # 3_SLOTS_RAW e 3_SLOTS_SCALED -> 0 rejeitadas por MAX_POSITIONS_REACHED
    r3_raw = simulate_batch32_portfolio(members=[m], profile=p50, variant=_variant("3_SLOTS_RAW"))
    r3_scl = simulate_batch32_portfolio(
        members=[m], profile=p50, variant=_variant("3_SLOTS_SCALED")
    )
    assert r3_raw["rows"][0]["rej_maxP"] == 0
    assert r3_scl["rows"][0]["rej_maxP"] == 0

    # MAX_1_PER_SIDE em 3 sinais LONG -> 2 rejeitadas por MAX_SIDE_POSITIONS_REACHED
    rmax = simulate_batch32_portfolio(members=[m], profile=p50, variant=_variant("MAX_1_PER_SIDE"))
    assert rmax["rows"][0]["rej_maxSide"] == 2
    assert rmax["rows"][0]["rej_maxP"] == 0

    # Com 1 LONG + 1 SHORT -> ambos abrem sem rejeição
    sigs_ls = {
        "AAAUSDT": [_mkt_sig("C43", 0, "LONG")],
        "BBBUSDT": [_mkt_sig("C43", 0, "SHORT")],
    }
    m_ls = PortfolioMember29(
        champion_id="C43_LS_2R",
        timeframe="2H",
        exit_mode=_FIXED_2R_SPEC,
        stop_override="native",
        assets_data={k: assets[k] for k in sigs_ls},
        signals_by_sym=sigs_ls,
        atr_by_sym={k: atrs[k] for k in sigs_ls},
        qvol_by_sym={k: qvols[k] for k in sigs_ls},
    )
    rmax_ls = simulate_batch32_portfolio(
        members=[m_ls], profile=p50, variant=_variant("MAX_1_PER_SIDE")
    )
    assert rmax_ls["rows"][0]["rej_maxSide"] == 0


def test_variation_c_tie_breakers_htf_first_and_low_atr_pct() -> None:
    cfg = load_lab_config()
    prof_ref = cfg.account_profiles["reference_baseline"]
    _, p50 = _derive_batch3_profiles(prof_ref)
    # Restringe a 1 slot via profile para testar desempate diretamente
    p50_1s = p50.model_copy(update={"max_simultaneous_positions": 1})

    # Alinha fechamento da barra 0 de 8H (ts+8h) com barra 3 de 2H (ts+8h)
    b2 = _make_bars(2, n_bars=8, base_px=100.0, spread=1.0, drift=0.0)
    b8 = _make_bars(8, n_bars=3, base_px=100.0, spread=1.0, drift=0.0)
    # Força TP na barra seguinte para ambos fecharem como trade mensurável
    b2_tp = tuple(
        OHLCVBar(
            timestamp_ms=b.timestamp_ms,
            close_timestamp_ms=b.close_timestamp_ms,
            open=b.open,
            high=b.open + (30.0 if i == 5 else 1.0),
            low=b.low,
            close=b.close,
            volume=b.volume,
            mark_open=b.mark_open,
            mark_high=b.mark_high,
            mark_low=b.mark_low,
            mark_close=b.mark_close,
        )
        for i, b in enumerate(b2)
    )
    b8_tp = tuple(
        OHLCVBar(
            timestamp_ms=b.timestamp_ms,
            close_timestamp_ms=b.close_timestamp_ms,
            open=b.open,
            high=b.open + (30.0 if i == 1 else 1.0),
            low=b.low,
            close=b.close,
            volume=b.volume,
            mark_open=b.mark_open,
            mark_high=b.mark_high,
            mark_low=b.mark_low,
            mark_close=b.mark_close,
        )
        for i, b in enumerate(b8)
    )

    m_2h = PortfolioMember29(
        champion_id="C43_LS_2R",
        timeframe="2H",
        exit_mode=_FIXED_2R_SPEC,
        stop_override="native",
        assets_data={"VOLUSDT": (_make_contract("VOLUSDT"), b2_tp)},
        signals_by_sym={"VOLUSDT": [_mkt_sig("C43", 3, "LONG")]},
        atr_by_sym={"VOLUSDT": [5.0] * len(b2_tp)},  # ATR% alto (5%)
        qvol_by_sym={"VOLUSDT": _cum_qvol(b2_tp, 10_000_000.0)},  # volume maior
    )
    m_8h = PortfolioMember29(
        champion_id="C01_LONG_8H",
        timeframe="8H",
        exit_mode=_FIXED_2R_SPEC,
        stop_override="native",
        assets_data={"HTFUSDT": (_make_contract("HTFUSDT"), b8_tp)},
        signals_by_sym={"HTFUSDT": [_mkt_sig("C01", 0, "LONG")]},
        atr_by_sym={"HTFUSDT": [1.0] * len(b8_tp)},  # ATR% baixo (1%)
        qvol_by_sym={"HTFUSDT": _cum_qvol(b8_tp, 1_000_000.0)},  # volume menor
    )

    v_vol = _variant("BASELINE_2S_FREE_VOL")
    v_htf = _variant("HTF_FIRST")
    v_atr = _variant("LOW_ATR_PCT")

    # Simula usando perfil de 1 slot mantendo apenas o critério de tie_breaker
    from bitget_lab.research.batch32_slots_tiebreaker import VariantSpec32

    r_vol = simulate_batch32_portfolio(
        members=[m_2h, m_8h],
        profile=p50_1s,
        variant=VariantSpec32("T_VOL", "BASELINE", 1, None, None, None, v_vol.tie_breaker),
    )
    r_htf = simulate_batch32_portfolio(
        members=[m_2h, m_8h],
        profile=p50_1s,
        variant=VariantSpec32("T_HTF", "C_TIEBREAKER", 1, None, None, None, v_htf.tie_breaker),
    )
    r_atr = simulate_batch32_portfolio(
        members=[m_2h, m_8h],
        profile=p50_1s,
        variant=VariantSpec32("T_ATR", "C_TIEBREAKER", 1, None, None, None, v_atr.tie_breaker),
    )

    assert [t.symbol for t in r_vol["trades"]] == ["VOLUSDT"]
    assert [t.symbol for t in r_htf["trades"]] == ["HTFUSDT"]
    assert [t.symbol for t in r_atr["trades"]] == ["HTFUSDT"]
    assert pytest.approx(r_htf["rows"][0]["net_return_usdt"], rel=1e-6) == (
        r_atr["rows"][0]["net_return_usdt"]
    )
