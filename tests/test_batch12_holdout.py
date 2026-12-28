"""Testes unitários offline do holdout de uso único do Lote Empírico 12."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from bitget_lab.catalog import load_lab_config
from bitget_lab.engine import EntrySignal, FundingEvent, OHLCVBar
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.risk import ContractSpec, ExitManagementConfig, StopModelConfig

_SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "run_batch12_holdout.py"
_SPEC = importlib.util.spec_from_file_location("run_batch12_holdout", _SCRIPT_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_MOD = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MOD
_SPEC.loader.exec_module(_MOD)
BATCH12_FINALISTS = _MOD.BATCH12_FINALISTS
simulate_holdout_portfolio = _MOD.simulate_holdout_portfolio
simulate_holdout_single_symbol = _MOD.simulate_holdout_single_symbol


def _bars(closes: list[float], *, t0: int = 1_791_849_600_000) -> tuple[OHLCVBar, ...]:
    tf_ms = 1_800_000
    out: list[OHLCVBar] = []
    for i, c in enumerate(closes):
        o = closes[i - 1] if i > 0 else c
        hi = max(o, c) + 0.5
        lo = min(o, c) - 0.5
        out.append(
            OHLCVBar(
                timestamp_ms=t0 + i * tf_ms,
                close_timestamp_ms=t0 + (i + 1) * tf_ms,
                open=o,
                high=hi,
                low=lo,
                close=c,
                volume=1000.0,
                mark_open=o,
                mark_high=hi,
                mark_low=lo,
                mark_close=c,
            )
        )
    return tuple(out)


def _contract() -> ContractSpec:
    return ContractSpec(
        symbol="TESTUSDT",
        tick_size=0.01,
        lot_size=0.1,
        min_qty=0.1,
        min_notional_usdt=5.0,
        max_leverage=20.0,
        maintenance_margin_rate=0.005,
        maker_fee_rate=0.0002,
        taker_fee_rate=0.0006,
    )


def test_finalists_list_exact_5_approved() -> None:
    assert [f.finalist_id for f in BATCH12_FINALISTS] == [
        "C34_LONG|30m|fixed_3_5r",
        "C34_LONG|15m|fixed_3_5r",
        "C51_SHORT|30m|fixed_3_5r",
        "C35_SHORT|30m|hybrid_p50_2_0r_be_trail",
        "S20_SHORT|30m|hybrid_p50_2_0r_be_trail",
    ]


def test_holdout_real_funding_and_maker_taker_stop_is_taker() -> None:
    bars = _bars([100.0, 100.0, 101.0, 108.0, 108.0])
    atr14 = [1.0] * len(bars)
    # Funding positivo durante trade SHORT -> SHORT recebe crédito positivo
    fev = [FundingEvent(timestamp_ms=bars[2].timestamp_ms, rate=0.001)]
    sig = EntrySignal(
        strategy_id="C51",
        signal_bar_index=0,
        side="SHORT",
        order_type="MARKET_NEXT_OPEN",
        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
        exit_config=ExitManagementConfig(target_r_multiple=3.5, allow_signal_exit=False),
    )
    ct = _contract()
    res_tt = simulate_holdout_single_symbol(
        contract=ct,
        bars=bars,
        atr14=atr14,
        entries=[sig],
        exit_mode=BATCH12_FINALISTS[2].exit_mode,
        timeframe="30m",
        funding_events=fev,
        exec_mode="taker_taker",
    )
    assert res_tt["real_funding_events"] == 1
    assert res_tt["real_funding_usdt"] > 0.0

    _, p50 = _derive_batch3_profiles(load_lab_config().get_profile("reference_baseline"))
    pm_mt = simulate_holdout_portfolio(
        assets_data={"TESTUSDT": (ct, bars)},
        signals_by_sym={"TESTUSDT": [sig]},
        funding_by_sym={"TESTUSDT": fev},
        atr_by_sym={"TESTUSDT": atr14},
        qvol_by_sym={"TESTUSDT": [100_000.0 * i for i in range(len(bars) + 1)]},
        exit_mode=BATCH12_FINALISTS[2].exit_mode,
        timeframe="30m",
        profile=p50,
        exec_mode="maker_taker",
    )
    assert pm_mt["trades_closed"] == 1
    assert pm_mt["insufficient_evidence"] is True
    assert pm_mt["real_funding_events_applied"] == 1
    assert pm_mt["real_funding_usdt"] > 0.0
    assert pm_mt["net_return_usdt"] < 0.0
