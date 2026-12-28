"""Lote Empírico 11 — Estudo Controlado de Saídas (2H e 30m).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; zero API keys; isolamento absoluto do bitget-ai-trader.
- Não altera nenhum workflow de paper trading, painel unificado ou branch paper-state/*.
- Holdout final 100% SELADO (`holdout_is_untouched == True`, `holdout_unlock_count == 0`).
- Mesmos sinais de entrada para os 7 braços de saída em cada estratégia:
  1. fixed_2_0r (baseline)
  2. fixed_3_5r
  3. fixed_4_0r
  4. trailing_atr_2_0 (trailing ATR puro sem TP fixo, catraca monotônica)
  5. hybrid_p50_1_5r_be_trail (parcial 50% em 1.5R + BE + trailing ATR 2.0x)
  6. hybrid_p50_2_0r_be_trail (parcial 50% em 2.0R + BE + trailing ATR 2.0x)
  7. signal_exit_time_stop (sinal reverso / perda EMA(20) + Time Stop)
- Execução 2H: taker_taker (0,06%/0,06% + 3 bps/perna).
- Execução 30m: taker_taker e maker_taker realista (0,02%/0 bps entrada; stop-loss,
  trailing, breakeven, liquidação, saída por sinal e time stop SEMPRE taker 0,06%/3 bps).
"""

from __future__ import annotations

import csv
import math
import statistics
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import AccountProfile
from bitget_lab.engine import (
    EntrySignal,
    ExecutionConfig,
    ExitSignal,
    OHLCVBar,
    PositionRecord,
    PositionState,
    SimulatedExecutionEngine,
)
from bitget_lab.indicators import atr, ema
from bitget_lab.research.batch2_multiregime import apply_macro_regime_filter
from bitget_lab.research.robustness_batch1 import EIGHT_HOURS_MS
from bitget_lab.risk import (
    ContractSpec,
    CostModelConfig,
    ExitManagementConfig,
    StopModelConfig,
    compute_initial_stop_price,
    compute_r_target_price,
    floor_qty_to_lot,
    round_price_to_tick,
    size_position,
    update_trailing_stop_price,
)
from bitget_lab.strategies import generate_strategy_signals

ExecMode = Literal["taker_taker", "maker_taker"]
TAKER_FEE = 0.0006
MAKER_FEE = 0.0002
TAKER_SLIP_BPS = 2.0
TAKER_SPREAD_BPS = 2.0
TAKER_ONE_WAY_SLIP_RATE = (TAKER_SLIP_BPS + 0.5 * TAKER_SPREAD_BPS) / 10_000.0
_BARS_PER_24H: dict[str, int] = {"30m": 48, "1H": 24, "2H": 12, "4H": 6}
_TIME_STOP_BARS_BY_TF: dict[str, int] = {"2H": 48, "30m": 96}  # 4d em 2H, 2d em 30m


@dataclass(frozen=True)
class StrategySpec:
    """Estratégia congelada avaliada no Lote 11 (lado SHORT, filtro 4H_EMA200_CAUSAL)."""

    arm_id: str
    strategy_id: str
    family: str
    label: str
    side: Literal["SHORT"] = "SHORT"
    macro_ema_period: int = 200


BATCH11_STRATEGIES: tuple[StrategySpec, ...] = (
    StrategySpec("S32_SHORT", "S32", "MA_TRIPLE", "Triple SMA 20/50/200"),
    StrategySpec("S60_SHORT", "S60", "ICHIMOKU", "Ichimoku 9/26/52/26"),
    StrategySpec("S43_SHORT", "S43", "OSCILLATOR", "Oscillator S43"),
    StrategySpec("C43_SHORT", "C43", "CANDLES", "Candle Pattern C43"),
    StrategySpec("C09_SHORT", "C09", "CANDLES", "Candle Pattern C09"),
    StrategySpec("S17_SHORT", "S17", "MA_CROSS", "EMA 20/200"),
)


@dataclass(frozen=True)
class ExitModeSpec:
    """Configuração controlada de saída aplicada sobre os mesmos sinais de entrada."""

    mode_id: str
    group: str
    label: str
    target_r_multiple: float | None = None
    partial_exit_r_multiple: float | None = None
    partial_exit_fraction: float = 0.5
    move_stop_to_breakeven_on_partial: bool = True
    trailing_atr_multiplier: float | None = None
    use_signal_exit: bool = False
    use_time_stop: bool = False

    def to_exit_config(self, timeframe: str) -> ExitManagementConfig:
        ts_bars = _TIME_STOP_BARS_BY_TF.get(timeframe, 48) if self.use_time_stop else None
        return ExitManagementConfig(
            target_r_multiple=self.target_r_multiple,
            partial_exit_r_multiple=self.partial_exit_r_multiple,
            partial_exit_fraction=self.partial_exit_fraction,
            move_stop_to_breakeven_on_partial=self.move_stop_to_breakeven_on_partial,
            trailing_atr_multiplier=self.trailing_atr_multiplier,
            time_stop_bars=ts_bars,
            allow_signal_exit=self.use_signal_exit,
        )


BATCH11_EXIT_MODES: tuple[ExitModeSpec, ...] = (
    ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R (baseline)", target_r_multiple=2.0),
    ExitModeSpec("fixed_3_5r", "2_extended_r", "Alvo estendido 3.5R", target_r_multiple=3.5),
    ExitModeSpec("fixed_4_0r", "2_extended_r", "Alvo estendido 4.0R", target_r_multiple=4.0),
    ExitModeSpec(
        "trailing_atr_2_0",
        "3_trailing_atr",
        "Trailing ATR 2.0x puro",
        target_r_multiple=None,
        trailing_atr_multiplier=2.0,
    ),
    ExitModeSpec(
        "hybrid_p50_1_5r_be_trail",
        "4_hybrid",
        "Híbrido 50% 1.5R + BE + Trail 2.0x",
        target_r_multiple=None,
        partial_exit_r_multiple=1.5,
        partial_exit_fraction=0.5,
        move_stop_to_breakeven_on_partial=True,
        trailing_atr_multiplier=2.0,
    ),
    ExitModeSpec(
        "hybrid_p50_2_0r_be_trail",
        "4_hybrid",
        "Híbrido 50% 2.0R + BE + Trail 2.0x",
        target_r_multiple=None,
        partial_exit_r_multiple=2.0,
        partial_exit_fraction=0.5,
        move_stop_to_breakeven_on_partial=True,
        trailing_atr_multiplier=2.0,
    ),
    ExitModeSpec(
        "signal_exit_time_stop",
        "5_signal_time_stop",
        "Sinal reverso / EMA20 + Time Stop",
        target_r_multiple=None,
        use_signal_exit=True,
        use_time_stop=True,
    ),
)


def _taker_cost_model() -> CostModelConfig:
    return CostModelConfig(
        maker_fee_rate=TAKER_FEE,
        taker_fee_rate=TAKER_FEE,
        slippage_bps=TAKER_SLIP_BPS,
        spread_bps=TAKER_SPREAD_BPS,
        tp_uses_maker_fee=False,
    )


def iso_utc(ms: int | None) -> str:
    if ms is None:
        return ""
    return datetime.fromtimestamp(ms / 1000.0, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_csv(path: Path, rows: Sequence[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fieldnames: list[str] = []
    for row in rows:
        for key in row:
            if key not in fieldnames:
                fieldnames.append(key)
    with path.open("w", encoding="utf-8", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def build_ma_loss_exit_signals(
    *,
    strategy_id: str,
    bars: Sequence[OHLCVBar],
    native_exits: Sequence[ExitSignal],
    side: Literal["LONG", "SHORT"] = "SHORT",
    ma_period: int = 20,
) -> list[ExitSignal]:
    """Combina sinais reversos nativos com perda causal da EMA(20) em barra fechada."""
    closes = [b.close for b in bars]
    ma_vals = ema(closes, ma_period)
    exit_bars: set[int] = {ex.signal_bar_index for ex in native_exits if ex.side in (None, side)}
    for i in range(1, len(bars)):
        prev_ma, cur_ma = ma_vals[i - 1], ma_vals[i]
        if not (math.isfinite(prev_ma) and math.isfinite(cur_ma)):
            continue
        if side == "SHORT":
            if closes[i] > cur_ma and closes[i - 1] <= prev_ma:
                exit_bars.add(i)
        else:
            if closes[i] < cur_ma and closes[i - 1] >= prev_ma:
                exit_bars.add(i)
    return [
        ExitSignal(strategy_id=strategy_id, signal_bar_index=idx, side=side)
        for idx in sorted(exit_bars)
    ]


def generate_base_signals(
    spec: StrategySpec,
    bars: Sequence[OHLCVBar],
    macro_4h: Sequence[OHLCVBar],
) -> tuple[list[EntrySignal], list[ExitSignal]]:
    """Gera sinais base causais (4H_EMA200_CAUSAL) uma única vez por estratégia/ativo."""
    raw_entries, native_exits = generate_strategy_signals(
        strategy_id=spec.strategy_id,
        bars=bars,
        side_mode=spec.side,
        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
        exit_config=ExitManagementConfig(target_r_multiple=2.0, allow_signal_exit=False),
    )
    filtered_entries = apply_macro_regime_filter(
        raw_entries,
        bars,
        macro_4h,
        ema_period=spec.macro_ema_period,
    )
    combined_exits = build_ma_loss_exit_signals(
        strategy_id=spec.strategy_id,
        bars=bars,
        native_exits=native_exits,
        side=spec.side,
        ma_period=20,
    )
    return filtered_entries, combined_exits


def apply_exit_mode_to_entries(
    entries: Sequence[EntrySignal],
    exit_cfg: ExitManagementConfig,
) -> list[EntrySignal]:
    return [replace(sig, exit_config=exit_cfg) for sig in entries]


def _funding_events_count(entry_ts: int, exit_ts: int) -> int:
    if exit_ts <= entry_ts:
        return 0
    first_f = ((entry_ts + EIGHT_HOURS_MS - 1) // EIGHT_HOURS_MS) * EIGHT_HOURS_MS
    return (1 + (exit_ts - 1 - first_f) // EIGHT_HOURS_MS) if exit_ts > first_f else 0


def _calc_pf(vals: Sequence[float]) -> float | None:
    wins = sum(v for v in vals if v > 0.0)
    losses = abs(sum(v for v in vals if v < 0.0))
    if losses <= 0.0:
        return None
    return round(wins / losses, 4)


@dataclass
class TradeMetricSample:
    """Amostra normalizada de um trade fechado para agregação e auditoria MFE/MAE."""

    symbol: str
    net_pnl_usdt: float
    r_multiple: float
    mfe_usdt: float
    mae_usdt: float
    initial_risk_usdt: float
    fees_usdt: float
    slip_usdt: float
    st01_pnl_usdt: float
    st03_pnl_usdt: float
    exit_state: str
    partial_executed: bool
    bars_held: int


def _sample_from_position(pos: PositionRecord, exec_mode: ExecMode) -> TradeMetricSample:
    entry_notional = abs(pos.entry_price * pos.initial_qty)
    exit_notional = (
        sum(abs(leg.exec_price * leg.qty) for leg in pos.exit_legs)
        if pos.exit_legs
        else entry_notional
    )
    base_fees = pos.entry_fee_usdt + pos.exit_fees_usdt
    base_slip = pos.slippage_spread_cost_usdt

    if exec_mode == "maker_taker":
        # Entrada maker (0,02% / 0 bps slip); TODAS as saídas (stop/trail/BE/sinal/time/TP)
        # permanecem taker (0,06% / 3 bps slip).
        entry_fee_saved = entry_notional * (TAKER_FEE - MAKER_FEE)
        entry_slip_saved = entry_notional * TAKER_ONE_WAY_SLIP_RATE
        net_pnl = pos.net_pnl_usdt + entry_fee_saved + entry_slip_saved
        fees = max(0.0, base_fees - entry_fee_saved)
        slip = max(0.0, base_slip - entry_slip_saved)
    else:
        net_pnl = pos.net_pnl_usdt
        fees = base_fees
        slip = base_slip

    exec_only_pnl = net_pnl - pos.funding_pnl_usdt
    exit_ts = pos.exit_timestamp_ms or pos.entry_timestamp_ms
    ev_cnt = _funding_events_count(pos.entry_timestamp_ms, exit_ts)
    ref_notional = 0.5 * (entry_notional + exit_notional)
    st01 = exec_only_pnl - ev_cnt * ref_notional * 0.0001
    st03 = exec_only_pnl - ev_cnt * ref_notional * 0.0003
    risk_u = pos.initial_risk_usdt
    r_mult = (net_pnl / risk_u) if risk_u > 0.0 else 0.0
    bars_held = (pos.exit_bar - pos.entry_bar + 1) if pos.exit_bar is not None else 0

    return TradeMetricSample(
        symbol="",
        net_pnl_usdt=net_pnl,
        r_multiple=r_mult,
        mfe_usdt=max(0.0, pos.mfe_usdt),
        mae_usdt=max(0.0, pos.mae_usdt),
        initial_risk_usdt=risk_u,
        fees_usdt=fees,
        slip_usdt=slip,
        st01_pnl_usdt=st01,
        st03_pnl_usdt=st03,
        exit_state=pos.state.value,
        partial_executed=bool(pos.partial_executed),
        bars_held=max(0, bars_held),
    )


def summarize_samples(
    samples: Sequence[TradeMetricSample],
    *,
    capital_basis_usdt: float | None = None,
    max_drawdown_pct: float = 0.0,
) -> dict[str, Any]:
    """Consolida métricas de trades, MFE/MAE capturado, estresse de funding e motivos de saída."""
    n = len(samples)
    pnls = [s.net_pnl_usdt for s in samples]
    r_mults = [s.r_multiple for s in samples]
    st01 = [s.st01_pnl_usdt for s in samples]
    st03 = [s.st03_pnl_usdt for s in samples]
    states = Counter(s.exit_state for s in samples)

    net_sum = sum(pnls)
    win_cnt = sum(1 for v in pnls if v > 0.0)
    wr = (100.0 * win_cnt / n) if n else 0.0
    exp_r = (sum(r_mults) / n) if n else 0.0
    med_r = statistics.median(r_mults) if n else 0.0
    avg_bars = (sum(s.bars_held for s in samples) / n) if n else 0.0

    risk_samples = [s for s in samples if s.initial_risk_usdt > 0.0]
    mfe_rs = [s.mfe_usdt / s.initial_risk_usdt for s in risk_samples]
    mae_rs = [s.mae_usdt / s.initial_risk_usdt for s in risk_samples]
    mean_mfe_r = (sum(mfe_rs) / len(mfe_rs)) if mfe_rs else 0.0
    mean_mae_r = (sum(mae_rs) / len(mae_rs)) if mae_rs else 0.0
    mfe_sum = sum(s.mfe_usdt for s in samples if s.mfe_usdt > 0.0)
    pnl_on_pos_mfe = sum(s.net_pnl_usdt for s in samples if s.mfe_usdt > 0.0)
    mfe_capture_pct = (100.0 * pnl_on_pos_mfe / mfe_sum) if mfe_sum > 0.0 else 0.0

    eligible_caps = [
        100.0 * s.net_pnl_usdt / s.mfe_usdt
        for s in risk_samples
        if (s.mfe_usdt / s.initial_risk_usdt) >= 0.5
    ]
    med_mfe_cap = statistics.median(eligible_caps) if eligible_caps else 0.0
    mfe_capture_r_pct = (100.0 * exp_r / mean_mfe_r) if mean_mfe_r > 0.0 else 0.0

    out: dict[str, Any] = {
        "trades_closed": n,
        "win_rate_pct": round(wr, 2),
        "net_return_usdt": round(net_sum, 4),
        "profit_factor": _calc_pf(pnls),
        "expectancy_r": round(exp_r, 4),
        "median_r": round(med_r, 4),
        "max_drawdown_pct": round(max_drawdown_pct, 2),
        "liquidations": states.get(PositionState.CLOSED_LIQUIDATION.value, 0),
        "fees_usdt": round(sum(s.fees_usdt for s in samples), 4),
        "slippage_usdt": round(sum(s.slip_usdt for s in samples), 4),
        "mean_mfe_r": round(mean_mfe_r, 4),
        "mean_mae_r": round(mean_mae_r, 4),
        "mfe_capture_pct": round(mfe_capture_pct, 2),
        "mfe_capture_r_pct": round(mfe_capture_r_pct, 2),
        "median_mfe_cap_ge05r_pct": round(med_mfe_cap, 2),
        "avg_bars_held": round(avg_bars, 2),
        "stress_001_net_usdt": round(sum(st01), 4),
        "stress_001_pf": _calc_pf(st01),
        "stress_003_net_usdt": round(sum(st03), 4),
        "stress_003_pf": _calc_pf(st03),
        "exits_stop": states.get(PositionState.CLOSED_STOP.value, 0),
        "exits_trailing_stop": states.get(PositionState.CLOSED_TRAILING_STOP.value, 0),
        "exits_target": states.get(PositionState.CLOSED_TARGET.value, 0),
        "exits_signal": states.get(PositionState.CLOSED_SIGNAL.value, 0),
        "exits_time_stop": states.get(PositionState.CLOSED_TIME_STOP.value, 0),
        "partial_trades_count": sum(1 for s in samples if s.partial_executed),
    }
    if capital_basis_usdt and capital_basis_usdt > 0.0:
        out["net_return_pct"] = round(100.0 * net_sum / capital_basis_usdt, 2)
    return out


def run_aggregate_symbol_exit_mode(
    *,
    contract: ContractSpec,
    profile_unc: AccountProfile,
    cal_bars: Sequence[OHLCVBar],
    base_entries: Sequence[EntrySignal],
    combined_exits: Sequence[ExitSignal],
    exit_mode: ExitModeSpec,
    timeframe: str,
    exec_modes: Sequence[ExecMode],
    atr_series: Sequence[float] | None = None,
) -> dict[ExecMode, list[TradeMetricSample]]:
    """Executa 1 ativo × 1 modo de saída em `SimulatedExecutionEngine` (research_unconstrained)."""
    exit_cfg = exit_mode.to_exit_config(timeframe)
    entries = apply_exit_mode_to_entries(base_entries, exit_cfg)
    exits = list(combined_exits) if exit_mode.use_signal_exit else []

    engine = SimulatedExecutionEngine(
        contract=contract,
        profile=profile_unc,
        config=ExecutionConfig(cost_model=_taker_cost_model()),
    )
    sim = engine.run(cal_bars, entry_signals=entries, exit_signals=exits, atr_series=atr_series)
    closed = [p for p in sim.positions if not p.is_open]
    out: dict[ExecMode, list[TradeMetricSample]] = {}
    for em in exec_modes:
        slist: list[TradeMetricSample] = []
        for pos in closed:
            smp = _sample_from_position(pos, em)
            smp.symbol = contract.symbol
            slist.append(smp)
        out[em] = slist
    return out


@dataclass
class _ArmedOrder:
    symbol: str
    sig: EntrySignal
    armed_bar: int
    expiry_bar: int
    atr_val: float
    score: float


@dataclass
class _OpenPos:
    symbol: str
    side: Literal["LONG", "SHORT"]
    entry_bar_idx: int
    entry_ts: int
    entry_price: float
    initial_qty: float
    open_qty: float
    margin_usdt: float
    initial_stop_price: float
    current_stop_price: float
    partial_target_price: float | None
    target_price: float | None
    liq_price: float
    entry_fee: float
    exit_fees: float
    slip_usdt: float
    initial_risk_usdt: float
    risk_usdt: float
    realized_net_pnl: float = 0.0
    mfe_usdt: float = 0.0
    mae_usdt: float = 0.0
    partial_executed: bool = False
    trailing_activated: bool = False
    entry_is_maker: bool = False
    exit_notional_sum: float = 0.0
    pending_signal_exit: bool = False
    intrabar_entry_bar_idx: int = -1
    legs_st01_base: list[tuple[int, float, float]] = field(default_factory=list)


def _compute_atr_filled(
    bars: Sequence[OHLCVBar], tick_size: float, period: int = 14
) -> list[float]:
    raw = atr([b.high for b in bars], [b.low for b in bars], [b.close for b in bars], period)
    return [
        val if (math.isfinite(val) and val > 0.0) else max(tick_size, bars[i].high - bars[i].low)
        for i, val in enumerate(raw)
    ]


def simulate_portfolio_exit_mode(
    *,
    assets_data: dict[str, tuple[ContractSpec, Sequence[OHLCVBar]]],
    base_signals_by_sym: dict[str, tuple[Sequence[EntrySignal], Sequence[ExitSignal]]],
    exit_mode: ExitModeSpec,
    timeframe: str,
    profile: AccountProfile,
    exec_mode: ExecMode,
    tie_breaker: Literal["volume_24h", "alphabetical"] = "volume_24h",
    atr_by_sym: dict[str, list[float]] | None = None,
    prefix_qvol_by_sym: dict[str, list[float]] | None = None,
    include_trade_pnls: bool = False,
) -> dict[str, Any]:
    """Simulador causal de carteira multi-ativo (2 slots) suportando os 5 modos de saída.

    Regras conservadoras alinhadas ao `SimulatedExecutionEngine`:
    - STOP_ENTRY (`C43`/`C09`) e MARKET_NEXT_OPEN (`S32`/`S60`/`S43`/`S17`).
    - Liquidação (mark price) e stop-first em barras ambíguas.
    - `maker_taker`: entrada maker (0,02%, 0 bps); TODAS as saídas SEMPRE taker (0,06%, 3 bps).
    - Saída por sinal executada no open da barra seguinte (`CLOSED_SIGNAL`).
    - Time Stop executado no close da barra (`CLOSED_TIME_STOP`).
    - Trailing ATR catraca monotônica no close da barra (ativo a partir da barra seguinte).
    """
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")

    exit_cfg = exit_mode.to_exit_config(timeframe)
    costs = _taker_cost_model()
    lookback_24h = _BARS_PER_24H.get(timeframe, 12)
    entry_is_maker = exec_mode == "maker_taker"
    entry_fee_rate = MAKER_FEE if entry_is_maker else TAKER_FEE
    entry_slip_rate = 0.0 if entry_is_maker else TAKER_ONE_WAY_SLIP_RATE

    bars_by_ts_sym: dict[int, dict[str, OHLCVBar]] = {}
    bar_idx_by_ts_sym: dict[int, dict[str, int]] = {}
    contracts_map: dict[str, ContractSpec] = {}
    atr_map: dict[str, list[float]] = {}
    qvol_map: dict[str, list[float]] = {}
    entries_by_arm_ts: dict[int, list[tuple[str, EntrySignal, int]]] = {}
    exit_signal_bars: dict[str, set[int]] = {}
    all_ts: set[int] = set()

    for sym in sorted(assets_data):
        contract, bars = assets_data[sym]
        contracts_map[sym] = contract
        if atr_by_sym and sym in atr_by_sym:
            atr_map[sym] = atr_by_sym[sym]
        else:
            atr_map[sym] = _compute_atr_filled(bars, contract.tick_size, 14)

        if prefix_qvol_by_sym and sym in prefix_qvol_by_sym:
            qvol_map[sym] = prefix_qvol_by_sym[sym]
        else:
            pq = [0.0] * (len(bars) + 1)
            for idx_b, b in enumerate(bars):
                pq[idx_b + 1] = pq[idx_b] + max(0.0, b.volume * b.close)
            qvol_map[sym] = pq

        for idx_b, b in enumerate(bars):
            all_ts.add(b.timestamp_ms)
            bars_by_ts_sym.setdefault(b.timestamp_ms, {})[sym] = b
            bar_idx_by_ts_sym.setdefault(b.timestamp_ms, {})[sym] = idx_b

        base_entries, combined_exits = base_signals_by_sym.get(sym, ((), ()))
        for sig in base_entries:
            si = sig.signal_bar_index
            if si + 1 < len(bars):
                ts_sig = bars[si].timestamp_ms
                entries_by_arm_ts.setdefault(ts_sig, []).append((sym, sig, si))
        if exit_mode.use_signal_exit:
            exit_signal_bars[sym] = {ex.signal_bar_index for ex in combined_exits}
        else:
            exit_signal_bars[sym] = set()

    cash = profile.capital_usdt
    peak_eq = cash
    max_dd_pct = 0.0
    armed_orders: list[_ArmedOrder] = []
    open_positions: list[_OpenPos] = []
    closed_samples: list[TradeMetricSample] = []
    rej_counts: Counter[str] = Counter()
    orders_attempted = 0
    symbols_traded: set[str] = set()
    bar_counter = 0

    def _close_leg(
        pos: _OpenPos,
        leg_qty: float,
        raw_exit_px: float,
        exit_ts: int,
        exit_state: PositionState,
        is_liq: bool = False,
        is_final_bar_idx: int = 0,
    ) -> None:
        nonlocal cash
        if is_liq:
            exec_px = pos.liq_price
            fee_u = leg_qty * exec_px * TAKER_FEE
            slip_u = 0.0
            margin_share = pos.margin_usdt
            net_leg = -margin_share
        else:
            if pos.side == "LONG":
                exec_px = raw_exit_px * (1.0 - TAKER_ONE_WAY_SLIP_RATE)
                gross_leg = leg_qty * (exec_px - pos.entry_price)
            else:
                exec_px = raw_exit_px * (1.0 + TAKER_ONE_WAY_SLIP_RATE)
                gross_leg = leg_qty * (pos.entry_price - exec_px)
            fee_u = leg_qty * exec_px * TAKER_FEE
            slip_u = leg_qty * abs(exec_px - raw_exit_px)
            margin_share = pos.margin_usdt * (leg_qty / pos.open_qty)
            net_leg = max(-margin_share, gross_leg - fee_u)

        cash += margin_share + net_leg
        pos.margin_usdt = max(0.0, pos.margin_usdt - margin_share)
        pos.open_qty = max(0.0, round(pos.open_qty - leg_qty, 12))
        pos.exit_fees += fee_u
        pos.slip_usdt += slip_u
        pos.realized_net_pnl += net_leg
        pos.exit_notional_sum += leg_qty * exec_px
        pos.legs_st01_base.append((exit_ts, leg_qty * 0.5 * (pos.entry_price + exec_px), net_leg))

        if pos.open_qty <= 1e-12:
            pos.open_qty = 0.0
            pos.margin_usdt = 0.0
            # Atribui taxa de entrada ao PnL líquido total (já descontada do cash na abertura)
            total_net = pos.realized_net_pnl - pos.entry_fee
            st01_tot = -pos.entry_fee
            st03_tot = -pos.entry_fee
            for leg_ts, ref_notional, leg_net in pos.legs_st01_base:
                ev_cnt = _funding_events_count(pos.entry_ts, leg_ts)
                st01_tot += leg_net - ev_cnt * ref_notional * 0.0001
                st03_tot += leg_net - ev_cnt * ref_notional * 0.0003
            r_mult = (
                (total_net / pos.initial_risk_usdt) if pos.initial_risk_usdt > 0.0 else 0.0
            )
            closed_samples.append(
                TradeMetricSample(
                    symbol=pos.symbol,
                    net_pnl_usdt=total_net,
                    r_multiple=r_mult,
                    mfe_usdt=pos.mfe_usdt,
                    mae_usdt=pos.mae_usdt,
                    initial_risk_usdt=pos.initial_risk_usdt,
                    fees_usdt=pos.entry_fee + pos.exit_fees,
                    slip_usdt=pos.slip_usdt,
                    st01_pnl_usdt=st01_tot,
                    st03_pnl_usdt=st03_tot,
                    exit_state=exit_state.value,
                    partial_executed=pos.partial_executed,
                    bars_held=max(1, is_final_bar_idx - pos.entry_bar_idx + 1),
                )
            )

    def _evaluate_pos_on_bar(
        pos: _OpenPos, bar: OHLCVBar, cur_idx: int, atr_val: float, intrabar: bool
    ) -> bool:
        # 1. Atualiza MAE / MFE com extremos da barra enquanto aberta
        if pos.side == "LONG":
            fav = max(0.0, (bar.high - pos.entry_price) * pos.open_qty)
            adv = max(0.0, (pos.entry_price - bar.low) * pos.open_qty)
        else:
            fav = max(0.0, (pos.entry_price - bar.low) * pos.open_qty)
            adv = max(0.0, (bar.high - pos.entry_price) * pos.open_qty)
        pos.mfe_usdt = max(pos.mfe_usdt, fav)
        pos.mae_usdt = max(pos.mae_usdt, adv)

        contract = contracts_map[pos.symbol]
        m_low = bar.mark_low if bar.mark_low is not None else bar.low
        m_high = bar.mark_high if bar.mark_high is not None else bar.high
        m_open = bar.mark_open if bar.mark_open is not None else bar.open

        # 2. Liquidação isolada (mark price)
        if pos.side == "LONG":
            liq_hit = m_low <= pos.liq_price and (
                (not intrabar and m_open <= pos.liq_price)
                or pos.current_stop_price <= pos.liq_price
                or bar.low > pos.current_stop_price
            )
            stop_hit = bar.low <= pos.current_stop_price
            tp_hit = pos.target_price is not None and bar.high >= pos.target_price
            part_hit = (
                not pos.partial_executed
                and pos.partial_target_price is not None
                and bar.high >= pos.partial_target_price
            )
        else:
            liq_hit = m_high >= pos.liq_price and (
                (not intrabar and m_open >= pos.liq_price)
                or pos.current_stop_price >= pos.liq_price
                or bar.high < pos.current_stop_price
            )
            stop_hit = bar.high >= pos.current_stop_price
            tp_hit = pos.target_price is not None and bar.low <= pos.target_price
            part_hit = (
                not pos.partial_executed
                and pos.partial_target_price is not None
                and bar.low <= pos.partial_target_price
            )

        if liq_hit:
            _close_leg(
                pos,
                pos.open_qty,
                pos.liq_price,
                bar.close_timestamp_ms,
                PositionState.CLOSED_LIQUIDATION,
                is_liq=True,
                is_final_bar_idx=cur_idx,
            )
            return False

        # 3. Stop-First conservador
        if stop_hit:
            if pos.side == "LONG":
                via_gap = (not intrabar) and (bar.open < pos.current_stop_price)
                raw_px = min(bar.open, pos.current_stop_price) if via_gap else (
                    pos.current_stop_price
                )
            else:
                via_gap = (not intrabar) and (bar.open > pos.current_stop_price)
                raw_px = max(bar.open, pos.current_stop_price) if via_gap else (
                    pos.current_stop_price
                )
            st = (
                PositionState.CLOSED_TRAILING_STOP
                if pos.trailing_activated
                else PositionState.CLOSED_STOP
            )
            _close_leg(
                pos, pos.open_qty, raw_px, bar.close_timestamp_ms, st, is_final_bar_idx=cur_idx
            )
            return False

        # 4. Parcial take-profit (taker em maker_taker e taker_taker) + breakeven
        if part_hit and pos.partial_target_price is not None:
            part_qty = floor_qty_to_lot(
                pos.open_qty * exit_cfg.partial_exit_fraction, contract.lot_size
            )
            rem_qty = round(pos.open_qty - part_qty, 12)
            if part_qty >= contract.min_qty and rem_qty >= contract.min_qty:
                if pos.side == "LONG":
                    via_gap = (not intrabar) and (bar.open > pos.partial_target_price)
                    raw_px = (
                        max(bar.open, pos.partial_target_price)
                        if via_gap
                        else pos.partial_target_price
                    )
                else:
                    via_gap = (not intrabar) and (bar.open < pos.partial_target_price)
                    raw_px = (
                        min(bar.open, pos.partial_target_price)
                        if via_gap
                        else pos.partial_target_price
                    )
                _close_leg(
                    pos,
                    part_qty,
                    raw_px,
                    bar.close_timestamp_ms,
                    PositionState.PARTIALLY_CLOSED,
                    is_final_bar_idx=cur_idx,
                )
                pos.partial_executed = True
                if exit_cfg.move_stop_to_breakeven_on_partial:
                    if pos.side == "LONG":
                        be = round_price_to_tick(pos.entry_price, contract.tick_size, mode="up")
                        pos.current_stop_price = max(pos.current_stop_price, be)
                    else:
                        be = round_price_to_tick(pos.entry_price, contract.tick_size, mode="down")
                        pos.current_stop_price = min(pos.current_stop_price, be)
                pos.risk_usdt = abs(pos.entry_price - pos.current_stop_price) * pos.open_qty

        # 5. Full take-profit
        if tp_hit and pos.target_price is not None and pos.open_qty > 0.0:
            if pos.side == "LONG":
                via_gap = (not intrabar) and (bar.open > pos.target_price)
                raw_px = max(bar.open, pos.target_price) if via_gap else pos.target_price
            else:
                via_gap = (not intrabar) and (bar.open < pos.target_price)
                raw_px = min(bar.open, pos.target_price) if via_gap else pos.target_price
            _close_leg(
                pos,
                pos.open_qty,
                raw_px,
                bar.close_timestamp_ms,
                PositionState.CLOSED_TARGET,
                is_final_bar_idx=cur_idx,
            )
            return False

        # 6. Time Stop no close da barra
        if exit_cfg.time_stop_bars is not None and pos.open_qty > 0.0:
            if (cur_idx - pos.entry_bar_idx + 1) >= exit_cfg.time_stop_bars:
                _close_leg(
                    pos,
                    pos.open_qty,
                    bar.close,
                    bar.close_timestamp_ms,
                    PositionState.CLOSED_TIME_STOP,
                    is_final_bar_idx=cur_idx,
                )
                return False

        # 7. Trailing ATR monotônico no close da barra (ativo a partir da próxima barra)
        if exit_cfg.trailing_atr_multiplier is not None and pos.open_qty > 0.0:
            upd = update_trailing_stop_price(
                side=pos.side,
                current_stop_price=pos.current_stop_price,
                reference_close=bar.close,
                atr_value=atr_val,
                trailing_atr_multiplier=exit_cfg.trailing_atr_multiplier,
                tick_size=contract.tick_size,
            )
            if (pos.side == "LONG" and upd > pos.current_stop_price) or (
                pos.side == "SHORT" and upd < pos.current_stop_price
            ):
                pos.current_stop_price = upd
                pos.trailing_activated = True
        return True

    for ts in sorted(all_ts):
        bar_map = bars_by_ts_sym.get(ts, {})
        idx_map = bar_idx_by_ts_sym.get(ts, {})
        bar_counter += 1

        # 1. Saídas por sinal pendentes (no open da barra `i`, sempre taker)
        still_open: list[_OpenPos] = []
        for pos in open_positions:
            bar = bar_map.get(pos.symbol)
            if bar is not None and pos.pending_signal_exit:
                _close_leg(
                    pos,
                    pos.open_qty,
                    bar.open,
                    bar.timestamp_ms,
                    PositionState.CLOSED_SIGNAL,
                    is_final_bar_idx=idx_map[pos.symbol],
                )
                continue
            still_open.append(pos)
        open_positions = still_open

        # 2. Ordens armadas (MARKET_NEXT_OPEN / STOP_ENTRY) ordenadas pelo desempate causal
        active_armed: list[_ArmedOrder] = []
        ordered_armed = (
            sorted(armed_orders, key=lambda o: (o.armed_bar, o.symbol))
            if tie_breaker == "alphabetical"
            else sorted(armed_orders, key=lambda o: (o.armed_bar, -o.score, o.symbol))
        )
        open_syms = {p.symbol for p in open_positions}
        new_positions_this_bar: list[_OpenPos] = []

        for ord_req in ordered_armed:
            bar = bar_map.get(ord_req.symbol)
            if bar is None:
                if bar_counter <= ord_req.expiry_bar:
                    active_armed.append(ord_req)
                continue
            cur_idx = idx_map[ord_req.symbol]
            sig = ord_req.sig
            raw_fill: float | None = None
            via_gap = False
            if sig.order_type == "MARKET_NEXT_OPEN":
                raw_fill = bar.open
            else:
                trig = sig.trigger_price
                inv = sig.invalidation_price
                if trig is None:
                    continue
                if sig.side == "LONG":
                    if inv is not None and bar.low <= inv:
                        continue
                    if bar.high >= trig:
                        via_gap = bar.open > trig
                        raw_fill = max(bar.open, trig)
                else:
                    if inv is not None and bar.high >= inv:
                        continue
                    if bar.low <= trig:
                        via_gap = bar.open < trig
                        raw_fill = min(bar.open, trig)

            if raw_fill is None:
                if cur_idx < ord_req.expiry_bar:
                    active_armed.append(ord_req)
                continue

            # Gatilhou: tenta abrir respeitando vagas/risco/margem/min_qty/min_notional
            orders_attempted += 1
            if len(open_positions) >= profile.max_simultaneous_positions:
                rej_counts["MAX_POSITIONS_REACHED"] += 1
                continue
            if ord_req.symbol in open_syms:
                rej_counts["ALREADY_OPEN_SYMBOL"] += 1
                continue

            contract = contracts_map[ord_req.symbol]
            if sig.side == "LONG":
                entry_px = raw_fill * (1.0 + entry_slip_rate)
            else:
                entry_px = raw_fill * (1.0 - entry_slip_rate)
            entry_slip_unit = abs(entry_px - raw_fill)

            try:
                stop_px = compute_initial_stop_price(
                    side=sig.side,
                    entry_price=entry_px,
                    tick_size=contract.tick_size,
                    stop_config=sig.stop_config,
                    atr_value=ord_req.atr_val,
                    structural_level=sig.structural_stop_level,
                    explicit_stop_price=sig.explicit_stop_price,
                )
                tp_px = (
                    compute_r_target_price(
                        side=sig.side,
                        entry_price=entry_px,
                        initial_stop_price=stop_px,
                        r_multiple=exit_cfg.target_r_multiple,
                        tick_size=contract.tick_size,
                    )
                    if exit_cfg.target_r_multiple is not None
                    else None
                )
                part_px = (
                    compute_r_target_price(
                        side=sig.side,
                        entry_price=entry_px,
                        initial_stop_price=stop_px,
                        r_multiple=exit_cfg.partial_exit_r_multiple,
                        tick_size=contract.tick_size,
                    )
                    if exit_cfg.partial_exit_r_multiple is not None
                    else None
                )
            except ValueError:
                rej_counts["INVALID_STOP_LEVEL"] += 1
                continue

            cur_eq = cash + sum(
                p.margin_usdt
                + (
                    (bar_map[p.symbol].mark_open or bar_map[p.symbol].open) - p.entry_price
                    if p.side == "LONG"
                    else p.entry_price - (bar_map[p.symbol].mark_open or bar_map[p.symbol].open)
                )
                * p.open_qty
                if p.symbol in bar_map
                else p.margin_usdt
                for p in open_positions
            )
            open_risk = sum(p.risk_usdt for p in open_positions)
            sizing = size_position(
                side=sig.side,
                entry_price=entry_px,
                stop_price=stop_px,
                equity_usdt=max(0.0, cur_eq),
                available_margin_usdt=max(0.0, cash),
                open_positions_count=len(open_positions),
                current_open_risk_usdt=open_risk,
                profile=profile,
                contract=contract,
                cost_config=costs,
                entry_is_maker=entry_is_maker,
            )
            if not sizing.approved:
                rej_counts[sizing.rejection_reason or "REJECTED"] += 1
                continue

            entry_fee = abs(entry_px * sizing.qty) * entry_fee_rate
            if cash < sizing.required_margin_usdt + entry_fee:
                rej_counts["NO_AVAILABLE_MARGIN"] += 1
                continue

            cash -= sizing.required_margin_usdt + entry_fee
            pos = _OpenPos(
                symbol=ord_req.symbol,
                side=sig.side,
                entry_bar_idx=cur_idx,
                entry_ts=bar.timestamp_ms if via_gap else (bar.timestamp_ms + 1),
                entry_price=entry_px,
                initial_qty=sizing.qty,
                open_qty=sizing.qty,
                margin_usdt=sizing.required_margin_usdt,
                initial_stop_price=stop_px,
                current_stop_price=stop_px,
                partial_target_price=part_px,
                target_price=tp_px,
                liq_price=sizing.liquidation_price,
                entry_fee=entry_fee,
                exit_fees=0.0,
                slip_usdt=entry_slip_unit * sizing.qty,
                initial_risk_usdt=sizing.estimated_risk_usdt,
                risk_usdt=sizing.estimated_risk_usdt,
                entry_is_maker=entry_is_maker,
                intrabar_entry_bar_idx=(
                    cur_idx if (sig.order_type == "STOP_ENTRY" and not via_gap) else -1
                ),
            )
            open_positions.append(pos)
            new_positions_this_bar.append(pos)
            open_syms.add(ord_req.symbol)
            symbols_traded.add(ord_req.symbol)

        armed_orders = active_armed

        # 3. Avalia posições abertas (MAE/MFE, Liq, Stop, Parcial, TP, Time Stop, Trailing)
        next_open: list[_OpenPos] = []
        for pos in open_positions:
            bar = bar_map.get(pos.symbol)
            if bar is None:
                next_open.append(pos)
                continue
            cur_idx = idx_map[pos.symbol]
            atr_val = atr_map[pos.symbol][cur_idx]
            intrabar = pos in new_positions_this_bar and pos.intrabar_entry_bar_idx == cur_idx
            kept = _evaluate_pos_on_bar(pos, bar, cur_idx, atr_val, intrabar)
            if kept:
                # 4. Fim da barra: arma saída por sinal para o open da barra seguinte
                if exit_mode.use_signal_exit and cur_idx in exit_signal_bars.get(pos.symbol, ()):
                    pos.pending_signal_exit = True
                next_open.append(pos)
        open_positions = next_open

        # 5. Fim da barra: arma novos sinais emitidos neste candle fechado
        for sym, sig, si in entries_by_arm_ts.get(ts, ()):
            a_val = atr_map[sym][si]
            if tie_breaker == "volume_24h":
                pq = qvol_map[sym]
                win_start = max(0, si - lookback_24h + 1)
                score = pq[si + 1] - pq[win_start]
            else:
                score = 0.0
            exp_bars = 1 if sig.order_type == "MARKET_NEXT_OPEN" else sig.expiry_bars
            armed_orders.append(
                _ArmedOrder(
                    symbol=sym,
                    sig=sig,
                    armed_bar=si,
                    expiry_bar=si + exp_bars,
                    atr_val=a_val,
                    score=score,
                )
            )

        # 6. Drawdown mark-to-market no close da barra
        mtm_eq = cash + sum(
            p.margin_usdt
            + (
                ((bar_map[p.symbol].mark_close or bar_map[p.symbol].close) - p.entry_price)
                if p.side == "LONG"
                else (p.entry_price - (bar_map[p.symbol].mark_close or bar_map[p.symbol].close))
            )
            * p.open_qty
            if p.symbol in bar_map
            else p.margin_usdt
            for p in open_positions
        )
        if mtm_eq > peak_eq:
            peak_eq = mtm_eq
        elif peak_eq > 0.0:
            max_dd_pct = max(max_dd_pct, 100.0 * (peak_eq - mtm_eq) / peak_eq)

    summary = summarize_samples(
        closed_samples,
        capital_basis_usdt=profile.capital_usdt,
        max_drawdown_pct=max_dd_pct,
    )
    summary.update(
        {
            "profile_id": profile.id,
            "capital_usdt": profile.capital_usdt,
            "exec_mode": exec_mode,
            "tie_breaker": tie_breaker,
            "orders_attempted": orders_attempted,
            "open_at_end": len(open_positions),
            "unique_symbols_traded": len(symbols_traded),
            "rej_max_positions": rej_counts.get("MAX_POSITIONS_REACHED", 0),
            "rej_below_min_qty": rej_counts.get("BELOW_MIN_QTY", 0),
            "rej_below_min_notional": rej_counts.get("BELOW_MIN_NOTIONAL", 0),
            "rej_stop_beyond_liq": rej_counts.get("STOP_BEYOND_LIQUIDATION", 0),
            "rej_no_available_margin": rej_counts.get("NO_AVAILABLE_MARGIN", 0),
            "rej_max_total_risk": rej_counts.get("MAX_TOTAL_RISK_REACHED", 0),
            "rej_already_open_symbol": rej_counts.get("ALREADY_OPEN_SYMBOL", 0),
        }
    )
    if include_trade_pnls:
        summary["closed_pnls"] = [s.net_pnl_usdt for s in closed_samples]
        summary["closed_r_multiples"] = [s.r_multiple for s in closed_samples]
    return summary
