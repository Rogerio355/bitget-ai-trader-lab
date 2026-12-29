"""Testes unitários de causalidade estrita da agregação 6H/12H/1D (Lote Empírico 15)."""

from __future__ import annotations

import math

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.data import ONE_HOUR_MS, aggregate_1h_to_2h, align_htf_to_ltf
from bitget_lab.engine import OHLCVBar
from bitget_lab.research.batch15_htf import (
    _HTF_BARS_PER_24H,
    BATCH15_STRATEGIES,
    HTF_TIMEFRAMES,
    aggregate_1h_to_htf,
)

_T0 = 1_704_067_200_000  # 2024-01-01T00:00:00Z (múltiplo exato de 24H)


def _make_1h_bars(count: int, *, with_mark: bool = True) -> list[OHLCVBar]:
    bars: list[OHLCVBar] = []
    for i in range(count):
        ts = _T0 + i * ONE_HOUR_MS
        op = 100.0 + i * 0.5
        cl = op + 0.3
        hi = cl + 0.7
        lo = op - 0.4
        bars.append(
            OHLCVBar(
                timestamp_ms=ts,
                close_timestamp_ms=ts + ONE_HOUR_MS,
                open=op,
                high=hi,
                low=lo,
                close=cl,
                volume=10.0 + i,
                mark_open=op + 0.05 if with_mark else None,
                mark_high=hi + 0.05 if with_mark else None,
                mark_low=lo + 0.05 if with_mark else None,
                mark_close=cl + 0.05 if with_mark else None,
            )
        )
    return bars


def test_aggregate_htf_discards_incomplete_gapped_and_misaligned_bars() -> None:
    """Garante descarte exato de buckets incompletos/com gap e barras 1H desalinhadas."""
    assert LIVE_TRADING_ENABLED is False
    # 52 barras -> 2 dias completos? Não: 48 barras (2x 24H) + 4 barras incompletas
    bars = _make_1h_bars(52, with_mark=True)
    # Remove a hora 10 (cria gap no primeiro bucket de 24H, 12H e 6H)
    gapped = [b for i, b in enumerate(bars) if i != 10]
    # Adiciona uma barra desalinhada (offset de 30 min)
    misaligned = OHLCVBar(
        timestamp_ms=_T0 + 30 * 60_000,
        close_timestamp_ms=_T0 + 30 * 60_000 + ONE_HOUR_MS,
        open=100.0,
        high=101.0,
        low=99.0,
        close=100.5,
        volume=1.0,
    )
    gapped.append(misaligned)

    bars_6h, rep_6h = aggregate_1h_to_htf(gapped, hours=6)
    assert rep_6h.discarded_misaligned_bars == 1
    assert rep_6h.output_htf_bars == 7  # 8 buckets completos - 1 com gap (h=6..11)
    assert rep_6h.discarded_incomplete_windows == 2  # bucket h=6..11 e tail h=48..51

    bars_12h, rep_12h = aggregate_1h_to_htf(gapped, hours=12)
    assert rep_12h.discarded_misaligned_bars == 1
    assert rep_12h.output_htf_bars == 3  # 4 completos - 1 com gap (h=0..11)
    assert rep_12h.discarded_incomplete_windows == 2  # h=0..11 e tail h=48..51

    bars_1d, rep_1d = aggregate_1h_to_htf(gapped, hours=24)
    assert rep_1d.discarded_misaligned_bars == 1
    assert rep_1d.output_htf_bars == 1  # apenas dia 2 (h=24..47) completo
    assert rep_1d.discarded_incomplete_windows == 2  # dia 1 (gap) e tail h=48..51

    for tf_bars, hrs in ((bars_6h, 6), (bars_12h, 12), (bars_1d, 24)):
        span = hrs * ONE_HOUR_MS
        for b in tf_bars:
            assert b.timestamp_ms % span == 0
            assert b.close_timestamp_ms - b.timestamp_ms == span
            assert b.mark_open is not None and b.mark_close is not None

    # Verifica exatamente OHLCV + mark do dia 2 (horas 24..47)
    d2 = bars_1d[0]
    assert d2.timestamp_ms == _T0 + 24 * ONE_HOUR_MS
    assert math.isclose(d2.open, bars[24].open)
    assert math.isclose(d2.close, bars[47].close)
    assert math.isclose(d2.high, max(b.high for b in bars[24:48]))
    assert math.isclose(d2.low, min(b.low for b in bars[24:48]))
    assert math.isclose(d2.volume, sum(b.volume for b in bars[24:48]))
    assert math.isclose(d2.mark_close or 0.0, bars[47].mark_close or -1.0)


def test_aggregate_htf_zero_lookahead_and_2h_parity() -> None:
    """Adicionar ou mutar barras futuras não altera nenhum candle HTF já fechado."""
    base_48 = _make_1h_bars(48, with_mark=True)
    # Paridade com aggregate_1h_to_2h existente
    out_2h_ref, _ = aggregate_1h_to_2h(base_48)
    out_2h_new, _ = aggregate_1h_to_htf(base_48, hours=2)
    assert out_2h_new == out_2h_ref

    for hrs in (6, 12, 24):
        orig, _ = aggregate_1h_to_htf(base_48, hours=hrs)
        cutoff = orig[-1].close_timestamp_ms
        # Acrescenta um bucket futuro parcial (incompleto) com preços absurdos
        future_partial = [
            OHLCVBar(
                timestamp_ms=cutoff + k * ONE_HOUR_MS,
                close_timestamp_ms=cutoff + (k + 1) * ONE_HOUR_MS,
                open=9999.0,
                high=19999.0,
                low=1.0,
                close=15000.0,
                volume=999_999.0,
            )
            for k in range(hrs - 1)
        ]
        extended, rep = aggregate_1h_to_htf(base_48 + future_partial, hours=hrs)
        assert extended == orig  # bucket incompleto futuro jamais é emitido!
        assert rep.discarded_incomplete_windows == 1

    # Alinhamento causal 4H -> 6H / 12H / 1D: nunca expõe barra 4H ainda aberta
    bars_4h, _ = aggregate_1h_to_htf(base_48, hours=4)
    for hrs in (6, 12, 24):
        htf, _ = aggregate_1h_to_htf(base_48, hours=hrs)
        aligned = align_htf_to_ltf(htf, bars_4h)
        for cur, macro in zip(htf, aligned, strict=True):
            assert macro is not None
            assert macro.close_timestamp_ms <= cur.close_timestamp_ms


def test_batch15_config_invariants() -> None:
    assert HTF_TIMEFRAMES == ("6H", "12H", "1D")
    assert _HTF_BARS_PER_24H == {"6H": 4, "12H": 2, "1D": 1}
    assert set(("C43", "C09", "C34", "C51", "C35", "S32", "S60", "S43")).issubset(
        set(BATCH15_STRATEGIES)
    )
