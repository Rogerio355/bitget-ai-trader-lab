"""Deterministic unit tests and strict no-lookahead causality tests for all 22 indicators."""

from __future__ import annotations

import math

import pytest

from bitget_lab.indicators import (
    adx,
    atr,
    bollinger_bands,
    cci,
    donchian_channel,
    ema,
    hma,
    ichimoku,
    keltner_channel,
    macd,
    mfi,
    obv,
    parabolic_sar,
    roc,
    rolling_vwap,
    rsi,
    sma,
    stoch_rsi,
    stochastic,
    supertrend,
    true_range,
    volume_spike,
    williams_r,
    wma,
)


def _assert_series_equal(
    a: list[float] | list[int] | list[bool],
    b: list[float] | list[int] | list[bool],
) -> None:
    assert len(a) == len(b)
    for idx, (va, vb) in enumerate(zip(a, b, strict=True)):
        if isinstance(va, float) and math.isnan(va):
            assert isinstance(vb, float) and math.isnan(vb), (
                f"Mismatch at index {idx}: {va} vs {vb}"
            )
        else:
            assert va == pytest.approx(vb, rel=1e-12, abs=1e-12), (
                f"Mismatch at index {idx}: {va} vs {vb}"
            )


def _synthetic_ohlcv(n: int = 120) -> tuple[list[float], list[float], list[float], list[float]]:
    """Generate a deterministic, non-trivial OHLCV dataset with trends and reversals."""
    highs: list[float] = []
    lows: list[float] = []
    closes: list[float] = []
    volumes: list[float] = []

    price = 100.0
    for i in range(n):
        # Regime shifts: uptrend, pullback, downtrend, rebound
        if i < 40:
            delta = 0.6 + 0.8 * math.sin(i * 0.45)
        elif i < 75:
            delta = -0.55 + 0.9 * math.cos(i * 0.35)
        else:
            delta = 0.45 + 1.1 * math.sin(i * 0.30)
        price = max(5.0, price + delta)
        spread = 0.8 + 0.3 * abs(math.sin(i * 0.7))
        highs.append(price + spread)
        lows.append(max(0.5, price - spread))
        closes.append(price)
        volumes.append(1000.0 + 350.0 * (i % 7) + (2500.0 if i % 19 == 0 else 0.0))
    return highs, lows, closes, volumes


def test_moving_averages_sma_ema_wma_hma_values_and_warmup() -> None:
    xs = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]

    s = sma(xs, 3)
    assert math.isnan(s[0]) and math.isnan(s[1])
    assert s[2] == pytest.approx(2.0)
    assert s[-1] == pytest.approx(9.0)

    e = ema(xs, 3)
    assert math.isnan(e[0]) and math.isnan(e[1])
    assert e[2] == pytest.approx(2.0)  # SMA seed
    assert e[3] == pytest.approx(0.5 * 4.0 + 0.5 * 2.0)  # alpha = 2/(3+1) = 0.5

    w = wma(xs, 3)
    assert math.isnan(w[0]) and math.isnan(w[1])
    assert w[2] == pytest.approx((1 * 1 + 2 * 2 + 3 * 3) / 6.0)

    # On a perfect linear ramp, HMA tracks the line closely with zero lag once warmed up
    h = hma(xs, 4)
    assert all(math.isnan(v) for v in h[:4])
    assert h[-1] == pytest.approx(10.0)


def test_momentum_indicators_macd_rsi_stoch_stochrsi_cci_williams_roc() -> None:
    highs, lows, closes, _ = _synthetic_ohlcv(80)

    m = macd(closes, fast_period=5, slow_period=10, signal_period=4)
    assert all(math.isnan(v) for v in m.macd[:9])
    assert math.isfinite(m.macd[9])
    assert all(math.isnan(v) for v in m.signal[:12])
    assert math.isfinite(m.signal[12])
    assert m.histogram[12] == pytest.approx(m.macd[12] - m.signal[12])

    # Pure uptrend RSI -> 100.0; pure downtrend RSI -> 0.0
    up = [float(i) for i in range(1, 25)]
    down = [float(100 - i) for i in range(25)]
    r_up = rsi(up, period=5)
    r_down = rsi(down, period=5)
    assert all(math.isnan(v) for v in r_up[:5])
    assert r_up[5] == pytest.approx(100.0)
    assert r_down[5] == pytest.approx(0.0)

    st = stochastic(highs, lows, closes, k_period=5, k_smooth=3, d_period=3)
    assert all(math.isnan(v) for v in st.k[:6])
    assert all(math.isnan(v) for v in st.d[:8])
    assert 0.0 <= st.k[-1] <= 100.0
    assert 0.0 <= st.d[-1] <= 100.0

    sr = stoch_rsi(closes, rsi_period=7, stoch_period=7, k_smooth=3, d_period=3)
    assert math.isfinite(sr.k[-1]) and 0.0 <= sr.k[-1] <= 100.0
    assert math.isfinite(sr.d[-1]) and 0.0 <= sr.d[-1] <= 100.0

    c = cci(highs, lows, closes, period=10)
    assert all(math.isnan(v) for v in c[:9])
    assert math.isfinite(c[9])

    wr = williams_r(highs, lows, closes, period=10)
    assert all(math.isnan(v) for v in wr[:9])
    assert -100.0 <= wr[-1] <= 0.0

    rc = roc([100.0, 110.0, 121.0, 133.1], period=1)
    assert math.isnan(rc[0])
    assert rc[1] == pytest.approx(10.0)
    assert rc[2] == pytest.approx(10.0)


def test_volatility_and_channel_indicators_tr_atr_bb_keltner_donchian() -> None:
    highs = [12.0, 13.0, 15.0, 14.0, 16.0, 18.0]
    lows = [10.0, 11.0, 12.0, 11.0, 13.0, 15.0]
    closes = [11.0, 12.5, 14.0, 12.0, 15.0, 17.0]

    tr = true_range(highs, lows, closes)
    assert tr[0] == pytest.approx(2.0)
    assert tr[1] == pytest.approx(max(2.0, abs(13.0 - 11.0), abs(11.0 - 11.0)))

    a = atr(highs, lows, closes, period=3)
    assert math.isnan(a[0]) and math.isnan(a[1])
    assert a[2] == pytest.approx((tr[0] + tr[1] + tr[2]) / 3.0)

    bb = bollinger_bands([10.0, 10.0, 10.0, 14.0, 14.0], period=3, std_dev=2.0)
    assert math.isnan(bb.middle[0]) and math.isnan(bb.middle[1])
    assert bb.middle[2] == pytest.approx(10.0)
    assert bb.upper[2] == pytest.approx(10.0)
    assert bb.lower[2] == pytest.approx(10.0)
    assert bb.bandwidth[2] == pytest.approx(0.0)
    assert bb.upper[3] > bb.middle[3] > bb.lower[3]

    kc = keltner_channel(highs, lows, closes, ema_period=3, atr_period=3, multiplier=1.5)
    assert math.isnan(kc.upper[1])
    assert kc.upper[2] == pytest.approx(kc.middle[2] + 1.5 * a[2])
    assert kc.lower[2] == pytest.approx(kc.middle[2] - 1.5 * a[2])

    dc = donchian_channel(highs, lows, period=3)
    assert math.isnan(dc.upper[1])
    assert dc.upper[2] == pytest.approx(15.0)
    assert dc.lower[2] == pytest.approx(10.0)
    assert dc.middle[2] == pytest.approx(12.5)


def test_trend_indicators_adx_supertrend_ichimoku_parabolic_sar() -> None:
    highs, lows, closes, _ = _synthetic_ohlcv(100)

    adx_res = adx(highs, lows, closes, period=14)
    assert all(math.isnan(v) for v in adx_res.plus_di[:14])
    assert math.isfinite(adx_res.plus_di[14])
    assert all(math.isnan(v) for v in adx_res.adx[:27])
    assert 0.0 <= adx_res.adx[27] <= 100.0

    st = supertrend(highs, lows, closes, atr_period=10, multiplier=2.5)
    assert all(d == 0 for d in st.direction[:9])
    assert st.direction[9] in (-1, 1)
    assert math.isfinite(st.supertrend[9])

    # Causal Ichimoku: Senkou Span A/B at bar t must equal raw span at bar t - displacement
    ichi = ichimoku(
        highs,
        lows,
        closes,
        tenkan_period=9,
        kijun_period=26,
        senkou_b_period=52,
        displacement=26,
    )
    assert all(math.isnan(v) for v in ichi.tenkan_sen[:8])
    assert all(math.isnan(v) for v in ichi.kijun_sen[:25])
    # First finite raw_span_a is at index 25 -> displaced forward +26 -> index 51
    assert all(math.isnan(v) for v in ichi.senkou_span_a[:51])
    assert ichi.senkou_span_a[51] == pytest.approx(
        0.5 * (ichi.tenkan_sen[25] + ichi.kijun_sen[25])
    )
    # First finite raw_span_b is at index 51 -> displaced forward +26 -> index 77
    assert all(math.isnan(v) for v in ichi.senkou_span_b[:77])
    assert math.isfinite(ichi.senkou_span_b[77])
    assert ichi.chikou_lagged_close[26] == pytest.approx(closes[0])

    psar = parabolic_sar(highs, lows, step=0.02, max_step=0.20)
    assert math.isnan(psar.sar[0]) and psar.direction[0] == 0
    assert psar.direction[1] in (-1, 1)
    assert all(math.isfinite(v) for v in psar.sar[1:])


def test_volume_indicators_obv_mfi_rolling_and_anchored_vwap_volume_spike() -> None:
    closes = [10.0, 11.0, 10.5, 10.5, 12.0, 13.0]
    highs = [10.5, 11.5, 11.0, 11.0, 12.5, 13.5]
    lows = [9.5, 10.5, 10.0, 10.0, 11.5, 12.5]
    volumes = [100.0, 200.0, 150.0, 50.0, 300.0, 1000.0]

    o = obv(closes, volumes)
    assert o == [0.0, 200.0, 50.0, 50.0, 350.0, 1350.0]

    mf = mfi(highs, lows, closes, volumes, period=3)
    assert all(math.isnan(v) for v in mf[:3])
    assert 0.0 <= mf[3] <= 100.0
    assert 0.0 <= mf[-1] <= 100.0

    # Rolling VWAP (sliding window=3, no session reset)
    vwap_roll = rolling_vwap(highs, lows, closes, volumes, window=3)
    assert math.isnan(vwap_roll[0]) and math.isnan(vwap_roll[1])
    tp0, tp1, tp2 = 10.0, 11.0, 10.5
    expected_vwap_2 = (tp0 * 100.0 + tp1 * 200.0 + tp2 * 150.0) / (100.0 + 200.0 + 150.0)
    assert vwap_roll[2] == pytest.approx(expected_vwap_2)

    # Anchored VWAP (resets at bar 4)
    resets = [True, False, False, False, True, False]
    vwap_anc = rolling_vwap(highs, lows, closes, volumes, window=10, reset_flags=resets)
    assert vwap_anc[4] == pytest.approx((12.5 + 11.5 + 12.0) / 3.0)

    vs = volume_spike(volumes, ma_period=3, multiplier=1.5)
    assert math.isnan(vs.ratio[0]) and math.isnan(vs.ratio[1])
    assert vs.is_spike[-1] is True
    assert vs.ratio[-1] > 1.5


def test_zero_range_and_zero_division_safety() -> None:
    flat = [50.0] * 30
    zero_vol = [0.0] * 30

    # Zero-range OHLC must never raise ZeroDivisionError
    assert rsi(flat, period=14)[-1] == pytest.approx(50.0)
    st = stochastic(flat, flat, flat, k_period=14, k_smooth=3, d_period=3)
    assert st.k[-1] == pytest.approx(50.0)
    assert st.d[-1] == pytest.approx(50.0)
    sr = stoch_rsi(flat, rsi_period=7, stoch_period=7, k_smooth=3, d_period=3)
    assert sr.k[-1] == pytest.approx(50.0)
    assert cci(flat, flat, flat, period=10)[-1] == pytest.approx(0.0)
    assert williams_r(flat, flat, flat, period=14)[-1] == pytest.approx(-50.0)
    assert atr(flat, flat, flat, period=14)[-1] == pytest.approx(0.0)
    adx_res = adx(flat, flat, flat, period=14)
    assert adx_res.plus_di[-1] == pytest.approx(0.0)
    assert adx_res.minus_di[-1] == pytest.approx(0.0)
    assert adx_res.adx[-1] == pytest.approx(0.0)

    # Zero-price ROC and zero-volume VWAP / MFI / volume_spike
    assert math.isnan(roc([0.0, 10.0, 20.0], period=1)[1])
    assert math.isnan(rolling_vwap(flat, flat, flat, zero_vol, window=5)[-1])
    assert mfi(flat, flat, flat, zero_vol, period=5)[-1] == pytest.approx(50.0)
    vs = volume_spike(zero_vol, ma_period=5, multiplier=1.5)
    assert math.isnan(vs.ratio[-1]) and vs.is_spike[-1] is False


def test_invalid_inputs_raise_value_error() -> None:
    with pytest.raises(ValueError, match="period"):
        sma([1.0, 2.0], period=0)
    with pytest.raises(ValueError, match="fast_period"):
        macd([1.0] * 30, fast_period=26, slow_period=12)
    with pytest.raises(ValueError, match="same length"):
        atr([1.0, 2.0], [1.0], [1.0, 2.0], period=1)


def test_strict_causality_no_lookahead_for_all_22_indicators() -> None:
    """Truncating or radically perturbing future bars MUST NOT alter past closed bars."""
    highs, lows, closes, volumes = _synthetic_ohlcv(120)
    cutoff = 85

    # Variant A: truncated series ending at cutoff
    h_trunc = highs[:cutoff]
    l_trunc = lows[:cutoff]
    c_trunc = closes[:cutoff]
    v_trunc = volumes[:cutoff]

    # Variant B: same past, violently perturbed future bars >= cutoff
    h_pert = highs[:cutoff] + [9999.0] * (len(highs) - cutoff)
    l_pert = lows[:cutoff] + [0.01] * (len(lows) - cutoff)
    c_pert = closes[:cutoff] + [5000.0] * (len(closes) - cutoff)
    v_pert = volumes[:cutoff] + [1e9] * (len(volumes) - cutoff)

    def _compute_all(
        h: list[float], lo: list[float], c: list[float], v: list[float]
    ) -> dict[str, list[float] | list[int] | list[bool]]:
        m_res = macd(c, 12, 26, 9)
        st_res = stochastic(h, lo, c, 14, 3, 3)
        sr_res = stoch_rsi(c, 14, 14, 3, 3)
        bb_res = bollinger_bands(c, 20, 2.0)
        kc_res = keltner_channel(h, lo, c, 20, 20, 1.5)
        dc_res = donchian_channel(h, lo, 20)
        adx_res = adx(h, lo, c, 14)
        sup_res = supertrend(h, lo, c, 10, 3.0)
        ich_res = ichimoku(h, lo, c, 9, 26, 52, 26)
        sar_res = parabolic_sar(h, lo, 0.02, 0.20)
        vs_res = volume_spike(v, 20, 1.5)
        return {
            "sma": sma(c, 20),
            "ema": ema(c, 20),
            "wma": wma(c, 16),
            "hma": hma(c, 16),
            "macd": m_res.macd,
            "macd_signal": m_res.signal,
            "macd_hist": m_res.histogram,
            "rsi": rsi(c, 14),
            "stoch_k": st_res.k,
            "stoch_d": st_res.d,
            "stoch_rsi_k": sr_res.k,
            "stoch_rsi_d": sr_res.d,
            "cci": cci(h, lo, c, 20),
            "williams_r": williams_r(h, lo, c, 14),
            "roc": roc(c, 12),
            "true_range": true_range(h, lo, c),
            "atr": atr(h, lo, c, 14),
            "bb_mid": bb_res.middle,
            "bb_up": bb_res.upper,
            "bb_lo": bb_res.lower,
            "kc_mid": kc_res.middle,
            "kc_up": kc_res.upper,
            "kc_lo": kc_res.lower,
            "dc_up": dc_res.upper,
            "dc_lo": dc_res.lower,
            "adx": adx_res.adx,
            "plus_di": adx_res.plus_di,
            "minus_di": adx_res.minus_di,
            "supertrend": sup_res.supertrend,
            "supertrend_dir": sup_res.direction,
            "ichimoku_tenkan": ich_res.tenkan_sen,
            "ichimoku_kijun": ich_res.kijun_sen,
            "ichimoku_senkou_a": ich_res.senkou_span_a,
            "ichimoku_senkou_b": ich_res.senkou_span_b,
            "ichimoku_chikou_lag": ich_res.chikou_lagged_close,
            "parabolic_sar": sar_res.sar,
            "parabolic_sar_dir": sar_res.direction,
            "obv": obv(c, v),
            "mfi": mfi(h, lo, c, v, 14),
            "rolling_vwap": rolling_vwap(h, lo, c, v, 20),
            "volume_spike_ratio": vs_res.ratio,
            "volume_spike_flag": vs_res.is_spike,
        }

    full_out = _compute_all(highs, lows, closes, volumes)
    trunc_out = _compute_all(h_trunc, l_trunc, c_trunc, v_trunc)
    pert_out = _compute_all(h_pert, l_pert, c_pert, v_pert)

    for name in full_out:
        _assert_series_equal(full_out[name][:cutoff], trunc_out[name])
        _assert_series_equal(full_out[name][:cutoff], pert_out[name][:cutoff])
