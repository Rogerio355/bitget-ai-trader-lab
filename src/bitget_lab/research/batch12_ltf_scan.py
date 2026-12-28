"""Lote Empírico 12 — Varredura LTF (15m e 30m + controle 5m) sobre os 122 templates.

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; zero API keys; isolamento absoluto do bitget-ai-trader.
- Sem alterações nos 6 workflows de paper trading, painel unificado ou branches paper-state/*.
- Holdout final (~2026-10-13..2026-12-25) 100% SELADO (`untouched=True`, `unlock_count=0`).
- Todos os 122 templates do catálogo × 2 lados separados (LONG / SHORT) = 244 braços em 15m e 30m,
  mais 12 braços representativos de controle em 5m (ruído × custo).
- 3 modos de saída (Lote 11): `fixed_2_0r`, `fixed_3_5r`, `hybrid_p50_2_0r_be_trail`.
- Execução `taker_taker` (0,06%/0,06% + 3 bps/perna) e `maker_taker` realista (0,02%/0 bps
  entrada; TODAS as saídas inclusive stop-loss, trailing, BE e liquidação SEMPRE taker
  0,06%/3 bps).
- Ressalvas explícitas exportadas no manifest:
  (a) `maker_taker` em OHLCV não modela fila, prioridade de execução nem non-fill/parciais.
  (b) A janela final de 2026 possui viés estrutural de regime vendedor (impacta LONG vs SHORT).
"""

from __future__ import annotations

import json
import statistics
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.catalog import DEFAULT_CATALOG_PATH, load_lab_config
from bitget_lab.data import BitgetPublicClient, MarketDataCache
from bitget_lab.engine import EntrySignal, OHLCVBar, PositionState
from bitget_lab.metrics import (
    bootstrap_trade_drawdown,
    resolve_git_commit_sha,
    split_dataset_chronologically,
)
from bitget_lab.research.batch2_multiregime import apply_macro_regime_filter
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch4_market_wide import _MTF_STRATEGY_IDS
from bitget_lab.research.batch5_maker_taker import (
    BATCH5_TOP12_SYMBOLS,
    _collect_ltf_symbol,
)
from bitget_lab.research.batch6_new_templates import SPLIT_CONFIG_60_20_20
from bitget_lab.research.batch11_exits import (
    MAKER_FEE,
    TAKER_FEE,
    TAKER_ONE_WAY_SLIP_RATE,
    ExecMode,
    ExitModeSpec,
    _compute_atr_filled,
    _funding_events_count,
    iso_utc,
    simulate_portfolio_exit_mode,
    write_csv,
)
from bitget_lab.risk import (
    ContractSpec,
    ExitManagementConfig,
    StopModelConfig,
    compute_initial_stop_price,
    compute_r_target_price,
    floor_qty_to_lot,
    round_price_to_tick,
    update_trailing_stop_price,
)
from bitget_lab.strategies import generate_strategy_signals

BATCH12_SYMBOLS: tuple[str, ...] = (
    *BATCH5_TOP12_SYMBOLS,
    "STRKUSDT",
    "WLDUSDT",
    "SUIUSDT",
    "ONDOUSDT",
    "TAOUSDT",
    "MEUSDT",
    "BNBUSDT",
    "ADAUSDT",
)
BATCH12_MAIN_TFS: tuple[str, ...] = ("15m", "30m")
BATCH12_ALL_TFS: tuple[str, ...] = ("5m", "15m", "30m")
BATCH12_EXEC_MODES: tuple[ExecMode, ...] = ("taker_taker", "maker_taker")

BATCH12_EXIT_MODES: tuple[ExitModeSpec, ...] = (
    ExitModeSpec("fixed_2_0r", "1_fixed_2r", "Fixo 2.0R (baseline)", target_r_multiple=2.0),
    ExitModeSpec("fixed_3_5r", "2_extended_r", "Alvo estendido 3.5R", target_r_multiple=3.5),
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
)

BATCH12_SENSITIVITY_MODES: tuple[ExitModeSpec, ...] = (
    ExitModeSpec("sens_fixed_3_0r", "sens_r", "Fixo 3.0R", target_r_multiple=3.0),
    ExitModeSpec("sens_fixed_4_0r", "sens_r", "Fixo 4.0R", target_r_multiple=4.0),
    ExitModeSpec(
        "sens_hyb_p50_1_5r_t2_0",
        "sens_hybrid",
        "Híbrido 50% 1.5R + BE + Trail 2.0x",
        partial_exit_r_multiple=1.5,
        partial_exit_fraction=0.5,
        move_stop_to_breakeven_on_partial=True,
        trailing_atr_multiplier=2.0,
    ),
    ExitModeSpec(
        "sens_hyb_p50_2_0r_t2_5",
        "sens_hybrid",
        "Híbrido 50% 2.0R + BE + Trail 2.5x",
        partial_exit_r_multiple=2.0,
        partial_exit_fraction=0.5,
        move_stop_to_breakeven_on_partial=True,
        trailing_atr_multiplier=2.5,
    ),
)

# 12 braços representativos de controle em 5m (2 por família principal, 6 LONG + 6 SHORT)
BATCH12_5M_CONTROL_IDS: frozenset[str] = frozenset(
    {
        "C43_SHORT",
        "C09_LONG",
        "S32_SHORT",
        "S17_LONG",
        "S43_SHORT",
        "S43_LONG",
        "S60_SHORT",
        "S59_LONG",
        "S53_SHORT",
        "S52_LONG",
        "S67_SHORT",
        "S67_LONG",
    }
)

# Sub-regimes dentro da janela de calibração 80% (2025-12-25..~2026-10-12)
SUBREGIME_A_END_MS = int(
    datetime(2026, 5, 1, tzinfo=UTC).timestamp() * 1000
)  # 2025-12-25..2026-04-30
SUBREGIME_B_END_MS = int(
    datetime(2026, 9, 1, tzinfo=UTC).timestamp() * 1000
)  # 2026-05-01..2026-08-31

BATCH12_CAVEATS: tuple[str, ...] = (
    "maker_taker_ohlcv: simulação OHLCV não modela posição na fila do book, "
    "execução parcial nem não-preenchimento (non-fill) de ordens limite maker.",
    "regime_bias_2026: a janela final de 2026 apresenta viés estrutural vendedor "
    "(bearish), o que favorece estratégias SHORT e penaliza LONG; resultados "
    "agregados são sempre separados por lado e por sub-regime (A/B/C).",
)


@dataclass(frozen=True)
class Batch12Arm:
    """Um braço direcional do catálogo completo (122 templates × LONG/SHORT = 244)."""

    arm_id: str
    strategy_id: str
    side: Literal["LONG", "SHORT"]
    family: str
    is_mtf: bool


@dataclass(frozen=True)
class Batch12Settings:
    """Configurações reprodutíveis do Lote Empírico 12."""

    start_ms: int
    end_ms: int
    symbols: tuple[str, ...] = BATCH12_SYMBOLS
    output_dir: Path = Path("reports/lote_empirico_12")
    cache_dir: Path = Path("data_cache")
    request_interval_seconds: float = 0.08
    macro_warmup_days: int = 45
    top_finalists: int = 12


def load_all_batch12_arms() -> tuple[Batch12Arm, ...]:
    """Carrega exatamente os 122 templates × 2 lados separados = 244 braços direcionais."""
    raw = json.loads(DEFAULT_CATALOG_PATH.read_text(encoding="utf-8"))
    arms: list[Batch12Arm] = []
    for item in raw["strategies"]:
        sid = str(item["id"])
        fam = str(item.get("family", ""))
        is_mtf = sid in _MTF_STRATEGY_IDS
        for side in ("LONG", "SHORT"):
            arms.append(
                Batch12Arm(
                    arm_id=f"{sid}_{side}",
                    strategy_id=sid,
                    side=side,
                    family=fam,
                    is_mtf=is_mtf,
                )
            )
    return tuple(arms)


def classify_subregime(timestamp_ms: int) -> Literal["A", "B", "C"]:
    if timestamp_ms < SUBREGIME_A_END_MS:
        return "A"
    if timestamp_ms < SUBREGIME_B_END_MS:
        return "B"
    return "C"


def _calc_pf(vals: Sequence[float]) -> float | None:
    wins = sum(v for v in vals if v > 0.0)
    losses = abs(sum(v for v in vals if v < 0.0))
    return round(wins / losses, 4) if losses > 0.0 else None


@dataclass
class _FastPos:
    side: Literal["LONG", "SHORT"]
    entry_bar: int
    entry_ts: int
    entry_price: float
    initial_qty: float
    open_qty: float
    stop_price: float
    partial_px: float | None
    target_px: float | None
    liq_px: float
    risk_usdt: float
    entry_notional: float
    entry_fee_taker: float
    entry_slip_taker: float
    exit_fees: float = 0.0
    exit_slip: float = 0.0
    realized_gross_minus_exit_fee: float = 0.0
    exit_notional: float = 0.0
    mfe_usdt: float = 0.0
    mae_usdt: float = 0.0
    partial_done: bool = False
    trailing_on: bool = False
    is_liq: bool = False
    legs_funding_info: list[tuple[int, float, float]] = field(default_factory=list)


@dataclass
class _FastArmed:
    sig: EntrySignal
    expiry_bar: int


def run_fast_causal_exit_sim(
    *,
    contract: ContractSpec,
    bars: Sequence[OHLCVBar],
    atr14: Sequence[float],
    entries: Sequence[EntrySignal],
    exit_mode: ExitModeSpec,
    timeframe: str,
    risk_unit_usdt: float = 100.0,
    leverage: float = 5.0,
) -> dict[str, Any]:
    """Motor causal leve (stop-first, mark-liq, partial+BE, trailing ATR) para Fase 1.

    Simula uma única posição por moeda (`max_positions=1`), eliminando o loop O(N*M)
    de `SimulatedExecutionEngine` em ordens fechadas. Retorna métricas exatas para
    `taker_taker` e repricing realista `maker_taker` (stop-loss/saídas SEMPRE taker),
    além de quebra por sub-regime (A/B/C).
    """
    exit_cfg = exit_mode.to_exit_config(timeframe)
    n = len(bars)
    entries_by_bar: dict[int, list[EntrySignal]] = {}
    for sig in entries:
        if 0 <= sig.signal_bar_index < n - 1:
            entries_by_bar.setdefault(sig.signal_bar_index, []).append(sig)

    armed: list[_FastArmed] = []
    pos: _FastPos | None = None

    # Acumuladores taker_taker e maker_taker
    tt_pnls: list[float] = []
    mt_pnls: list[float] = []
    tt_rs: list[float] = []
    mt_rs: list[float] = []
    tt_st01 = 0.0
    tt_st03 = 0.0
    mt_st01 = 0.0
    mt_st03 = 0.0
    mfe_sum = 0.0
    mae_r_sum = 0.0
    mfe_r_sum = 0.0
    sub_tt: dict[str, list[float]] = {"A": [], "B": [], "C": []}
    sub_mt: dict[str, list[float]] = {"A": [], "B": [], "C": []}
    sub_tt_r: dict[str, list[float]] = {"A": [], "B": [], "C": []}
    sub_mt_r: dict[str, list[float]] = {"A": [], "B": [], "C": []}
    exits_stop = exits_trail = exits_target = exits_liq = partials = 0

    def _finalize(p: _FastPos, state: PositionState) -> None:
        nonlocal tt_st01, tt_st03, mt_st01, mt_st03, mfe_sum, mae_r_sum, mfe_r_sum
        nonlocal exits_stop, exits_trail, exits_target, exits_liq, partials
        if state == PositionState.CLOSED_STOP:
            exits_stop += 1
        elif state == PositionState.CLOSED_TRAILING_STOP:
            exits_trail += 1
        elif state == PositionState.CLOSED_TARGET:
            exits_target += 1
        elif state == PositionState.CLOSED_LIQUIDATION:
            exits_liq += 1
        if p.partial_done:
            partials += 1

        # taker_taker líquido
        tt_net = p.realized_gross_minus_exit_fee - p.entry_fee_taker
        # maker_taker: entrada 0,02% / 0 bps; TODAS as saídas permanecem taker
        entry_saved = p.entry_notional * (TAKER_FEE - MAKER_FEE + TAKER_ONE_WAY_SLIP_RATE)
        mt_net = tt_net + entry_saved

        tt_r = (tt_net / p.risk_usdt) if p.risk_usdt > 0.0 else 0.0
        mt_r = (mt_net / p.risk_usdt) if p.risk_usdt > 0.0 else 0.0

        tt_pnls.append(tt_net)
        mt_pnls.append(mt_net)
        tt_rs.append(tt_r)
        mt_rs.append(mt_r)
        mfe_sum += p.mfe_usdt
        if p.risk_usdt > 0.0:
            mfe_r_sum += p.mfe_usdt / p.risk_usdt
            mae_r_sum += p.mae_usdt / p.risk_usdt

        f01_cost = 0.0
        f03_cost = 0.0
        for leg_ts, ref_not, _ in p.legs_funding_info:
            ev_cnt = _funding_events_count(p.entry_ts, leg_ts)
            f01_cost += ev_cnt * ref_not * 0.0001
            f03_cost += ev_cnt * ref_not * 0.0003
        tt_st01 += tt_net - f01_cost
        tt_st03 += tt_net - f03_cost
        mt_st01 += mt_net - f01_cost
        mt_st03 += mt_net - f03_cost

        sr = classify_subregime(p.entry_ts)
        sub_tt[sr].append(tt_net)
        sub_mt[sr].append(mt_net)
        sub_tt_r[sr].append(tt_r)
        sub_mt_r[sr].append(mt_r)

    def _close_leg(
        p: _FastPos, leg_qty: float, raw_px: float, exit_ts: int, is_liq: bool = False
    ) -> None:
        if is_liq:
            exec_px = p.liq_px
            fee_u = leg_qty * exec_px * TAKER_FEE
            margin_share = (leg_qty / p.initial_qty) * (p.entry_notional / leverage)
            net_leg = -margin_share
            p.is_liq = True
        else:
            if p.side == "LONG":
                exec_px = raw_px * (1.0 - TAKER_ONE_WAY_SLIP_RATE)
                gross = leg_qty * (exec_px - p.entry_price)
            else:
                exec_px = raw_px * (1.0 + TAKER_ONE_WAY_SLIP_RATE)
                gross = leg_qty * (p.entry_price - exec_px)
            fee_u = leg_qty * exec_px * TAKER_FEE
            margin_cap = (leg_qty / p.initial_qty) * (p.entry_notional / leverage)
            net_leg = max(-margin_cap, gross - fee_u)
            p.exit_slip += leg_qty * abs(exec_px - raw_px)

        p.exit_fees += fee_u
        p.realized_gross_minus_exit_fee += net_leg
        p.exit_notional += leg_qty * exec_px
        p.open_qty = max(0.0, round(p.open_qty - leg_qty, 12))
        p.legs_funding_info.append(
            (exit_ts, leg_qty * 0.5 * (p.entry_price + exec_px), net_leg)
        )

    for i in range(n):
        bar = bars[i]
        a_val = atr14[i]

        # 1. Avalia ordens armadas se não houver posição aberta
        new_entry_intrabar = False
        if pos is None and armed:
            next_armed: list[_FastArmed] = []
            for req in armed:
                if pos is not None:
                    break
                sig = req.sig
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
                    if i < req.expiry_bar:
                        next_armed.append(req)
                    continue

                if sig.side == "LONG":
                    entry_px = raw_fill * (1.0 + TAKER_ONE_WAY_SLIP_RATE)
                else:
                    entry_px = raw_fill * (1.0 - TAKER_ONE_WAY_SLIP_RATE)
                try:
                    stop_px = compute_initial_stop_price(
                        side=sig.side,
                        entry_price=entry_px,
                        tick_size=contract.tick_size,
                        stop_config=sig.stop_config,
                        atr_value=a_val,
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
                    continue

                dist = abs(entry_px - stop_px)
                if dist <= 0.0:
                    continue
                qty = floor_qty_to_lot(risk_unit_usdt / dist, contract.lot_size)
                if qty < contract.min_qty:
                    continue
                entry_not = qty * entry_px
                mmr = contract.maintenance_margin_rate
                liq_px = (
                    entry_px * (1.0 - (1.0 / leverage) + mmr)
                    if sig.side == "LONG"
                    else entry_px * (1.0 + (1.0 / leverage) - mmr)
                )
                if (sig.side == "LONG" and stop_px <= liq_px) or (
                    sig.side == "SHORT" and stop_px >= liq_px
                ):
                    continue

                pos = _FastPos(
                    side=sig.side,
                    entry_bar=i,
                    entry_ts=bar.timestamp_ms if via_gap else (bar.timestamp_ms + 1),
                    entry_price=entry_px,
                    initial_qty=qty,
                    open_qty=qty,
                    stop_price=stop_px,
                    partial_px=part_px,
                    target_px=tp_px,
                    liq_px=liq_px,
                    risk_usdt=dist * qty,
                    entry_notional=entry_not,
                    entry_fee_taker=entry_not * TAKER_FEE,
                    entry_slip_taker=qty * abs(entry_px - raw_fill),
                )
                new_entry_intrabar = sig.order_type == "STOP_ENTRY" and not via_gap
            armed = next_armed if pos is None else []
        elif pos is not None:
            armed = []

        # 2. Avalia posição aberta
        if pos is not None:
            if pos.side == "LONG":
                fav = max(0.0, (bar.high - pos.entry_price) * pos.open_qty)
                adv = max(0.0, (pos.entry_price - bar.low) * pos.open_qty)
            else:
                fav = max(0.0, (pos.entry_price - bar.low) * pos.open_qty)
                adv = max(0.0, (bar.high - pos.entry_price) * pos.open_qty)
            pos.mfe_usdt = max(pos.mfe_usdt, fav)
            pos.mae_usdt = max(pos.mae_usdt, adv)

            m_low = bar.mark_low if bar.mark_low is not None else bar.low
            m_high = bar.mark_high if bar.mark_high is not None else bar.high
            m_open = bar.mark_open if bar.mark_open is not None else bar.open

            if pos.side == "LONG":
                liq_hit = m_low <= pos.liq_px and (
                    (not new_entry_intrabar and m_open <= pos.liq_px)
                    or pos.stop_price <= pos.liq_px
                    or bar.low > pos.stop_price
                )
                stop_hit = bar.low <= pos.stop_price
                tp_hit = pos.target_px is not None and bar.high >= pos.target_px
                part_hit = (
                    not pos.partial_done
                    and pos.partial_px is not None
                    and bar.high >= pos.partial_px
                )
            else:
                liq_hit = m_high >= pos.liq_px and (
                    (not new_entry_intrabar and m_open >= pos.liq_px)
                    or pos.stop_price >= pos.liq_px
                    or bar.high < pos.stop_price
                )
                stop_hit = bar.high >= pos.stop_price
                tp_hit = pos.target_px is not None and bar.low <= pos.target_px
                part_hit = (
                    not pos.partial_done
                    and pos.partial_px is not None
                    and bar.low <= pos.partial_px
                )

            if liq_hit:
                _close_leg(pos, pos.open_qty, pos.liq_px, bar.close_timestamp_ms, is_liq=True)
                _finalize(pos, PositionState.CLOSED_LIQUIDATION)
                pos = None
            elif stop_hit:
                if pos.side == "LONG":
                    vg = (not new_entry_intrabar) and (bar.open < pos.stop_price)
                    rpx = min(bar.open, pos.stop_price) if vg else pos.stop_price
                else:
                    vg = (not new_entry_intrabar) and (bar.open > pos.stop_price)
                    rpx = max(bar.open, pos.stop_price) if vg else pos.stop_price
                _close_leg(pos, pos.open_qty, rpx, bar.close_timestamp_ms)
                st = (
                    PositionState.CLOSED_TRAILING_STOP
                    if pos.trailing_on
                    else PositionState.CLOSED_STOP
                )
                _finalize(pos, st)
                pos = None
            else:
                if part_hit and pos.partial_px is not None:
                    pqty = floor_qty_to_lot(
                        pos.open_qty * exit_cfg.partial_exit_fraction, contract.lot_size
                    )
                    rqty = round(pos.open_qty - pqty, 12)
                    if pqty >= contract.min_qty and rqty >= contract.min_qty:
                        if pos.side == "LONG":
                            vg = (not new_entry_intrabar) and (bar.open > pos.partial_px)
                            rpx = max(bar.open, pos.partial_px) if vg else pos.partial_px
                        else:
                            vg = (not new_entry_intrabar) and (bar.open < pos.partial_px)
                            rpx = min(bar.open, pos.partial_px) if vg else pos.partial_px
                        _close_leg(pos, pqty, rpx, bar.close_timestamp_ms)
                        pos.partial_done = True
                        if exit_cfg.move_stop_to_breakeven_on_partial:
                            if pos.side == "LONG":
                                be = round_price_to_tick(
                                    pos.entry_price, contract.tick_size, mode="up"
                                )
                                pos.stop_price = max(pos.stop_price, be)
                            else:
                                be = round_price_to_tick(
                                    pos.entry_price, contract.tick_size, mode="down"
                                )
                                pos.stop_price = min(pos.stop_price, be)

                if tp_hit and pos.target_px is not None and pos.open_qty > 0.0:
                    if pos.side == "LONG":
                        vg = (not new_entry_intrabar) and (bar.open > pos.target_px)
                        rpx = max(bar.open, pos.target_px) if vg else pos.target_px
                    else:
                        vg = (not new_entry_intrabar) and (bar.open < pos.target_px)
                        rpx = min(bar.open, pos.target_px) if vg else pos.target_px
                    _close_leg(pos, pos.open_qty, rpx, bar.close_timestamp_ms)
                    _finalize(pos, PositionState.CLOSED_TARGET)
                    pos = None
                elif exit_cfg.trailing_atr_multiplier is not None and pos.open_qty > 0.0:
                    upd = update_trailing_stop_price(
                        side=pos.side,
                        current_stop_price=pos.stop_price,
                        reference_close=bar.close,
                        atr_value=a_val,
                        trailing_atr_multiplier=exit_cfg.trailing_atr_multiplier,
                        tick_size=contract.tick_size,
                    )
                    if (pos.side == "LONG" and upd > pos.stop_price) or (
                        pos.side == "SHORT" and upd < pos.stop_price
                    ):
                        pos.stop_price = upd
                        pos.trailing_on = True

        # 3. Fim da barra: arma novos sinais se não houver posição aberta
        if pos is None and i in entries_by_bar:
            for sig in entries_by_bar[i]:
                eb = 1 if sig.order_type == "MARKET_NEXT_OPEN" else sig.expiry_bars
                armed.append(_FastArmed(sig=sig, expiry_bar=i + eb))

    def _pack(
        pnls: list[float],
        rs: list[float],
        st01: float,
        st03: float,
        s_pnls: dict[str, list[float]],
        s_rs: dict[str, list[float]],
    ) -> dict[str, Any]:
        nt = len(pnls)
        wins = sum(1 for v in pnls if v > 0.0)
        return {
            "trades_closed": nt,
            "wins_count": wins,
            "net_sum_usdt": round(sum(pnls), 4),
            "gross_wins_usdt": round(sum(v for v in pnls if v > 0.0), 4),
            "gross_losses_usdt": round(abs(sum(v for v in pnls if v < 0.0)), 4),
            "r_sum": round(sum(rs), 4),
            "mfe_sum_usdt": round(mfe_sum, 4),
            "mfe_r_sum": round(mfe_r_sum, 4),
            "mae_r_sum": round(mae_r_sum, 4),
            "st01_net_usdt": round(st01, 4),
            "st03_net_usdt": round(st03, 4),
            "liquidations": exits_liq,
            "exits_stop": exits_stop,
            "exits_trailing": exits_trail,
            "exits_target": exits_target,
            "partial_trades": partials,
            "sub_A_trades": len(s_pnls["A"]),
            "sub_A_net_usdt": round(sum(s_pnls["A"]), 4),
            "sub_A_r_sum": round(sum(s_rs["A"]), 4),
            "sub_B_trades": len(s_pnls["B"]),
            "sub_B_net_usdt": round(sum(s_pnls["B"]), 4),
            "sub_B_r_sum": round(sum(s_rs["B"]), 4),
            "sub_C_trades": len(s_pnls["C"]),
            "sub_C_net_usdt": round(sum(s_pnls["C"]), 4),
            "sub_C_r_sum": round(sum(s_rs["C"]), 4),
        }

    return {
        "taker_taker": _pack(tt_pnls, tt_rs, tt_st01, tt_st03, sub_tt, sub_tt_r),
        "maker_taker": _pack(mt_pnls, mt_rs, mt_st01, mt_st03, sub_mt, sub_mt_r),
    }


def run_batch12_shard(
    *,
    shard_index: int,
    num_shards: int,
    settings: Batch12Settings,
    arms: Sequence[Batch12Arm] | None = None,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Coleta 1 shard (2 moedas × 5m/15m/30m + 4H) e executa triagem causal leve Fase 1."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")

    all_arms = tuple(arms) if arms is not None else load_all_batch12_arms()
    ctrl_arms = tuple(a for a in all_arms if a.arm_id in BATCH12_5M_CONTROL_IDS)
    shard_syms = tuple(
        s for idx, s in enumerate(settings.symbols) if idx % num_shards == shard_index
    )

    out_shard = settings.output_dir / "shards" / f"shard_{shard_index}"
    out_shard.mkdir(parents=True, exist_ok=True)

    cache = MarketDataCache(settings.cache_dir)
    api = client or BitgetPublicClient(
        cache=cache, request_interval_seconds=settings.request_interval_seconds
    )
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}

    quality_rows: list[dict[str, Any]] = []
    split_rows: list[dict[str, Any]] = []
    eval_rows: list[dict[str, Any]] = []
    planned = executed = failed = discarded = 0

    for sym in shard_syms:
        if sym not in contracts:
            for tf in BATCH12_ALL_TFS:
                tf_arms = ctrl_arms if tf == "5m" else all_arms
                for _a in tf_arms:
                    for _e in BATCH12_EXIT_MODES:
                        planned += 1
                        failed += 1
            continue

        contract = contracts[sym]
        series_map, q_rows = _collect_ltf_symbol(
            client=api,
            symbol=sym,
            start_ms=settings.start_ms,
            end_ms=settings.end_ms,
            timeframes=BATCH12_ALL_TFS,
            macro_warmup_days=settings.macro_warmup_days,
        )
        quality_rows.extend(q_rows)
        macro_4h_full = series_map["4H"]

        for tf in BATCH12_ALL_TFS:
            bars_all = series_map[tf]
            tf_arms = ctrl_arms if tf == "5m" else all_arms
            if len(bars_all) < 250:
                for _a in tf_arms:
                    for _e in BATCH12_EXIT_MODES:
                        planned += 1
                        discarded += 1
                continue

            sp = split_dataset_chronologically(bars_all, config=SPLIT_CONFIG_60_20_20)
            if not sp.holdout_is_untouched or sp.holdout_unlock_count != 0:
                raise RuntimeError(f"Holdout seal violated for {sym} {tf}!")
            cal_bars = sp.calibration_bars
            cut = cal_bars[-1].close_timestamp_ms
            macro_4h = tuple(b for b in macro_4h_full if b.close_timestamp_ms <= cut)
            split_rows.append(
                {
                    "symbol": sym,
                    "timeframe": tf,
                    "total_bars": len(bars_all),
                    "calibration_bars": len(cal_bars),
                    "holdout_bars": sp.holdout_bars_count,
                    "calibration_start_utc": iso_utc(cal_bars[0].timestamp_ms),
                    "calibration_end_utc": iso_utc(cut),
                    "holdout_start_utc": iso_utc(sp.holdout_start_timestamp_ms),
                    "holdout_is_untouched": sp.holdout_is_untouched,
                    "holdout_unlock_count": sp.holdout_unlock_count,
                }
            )

            atr14 = _compute_atr_filled(cal_bars, contract.tick_size, 14)

            for arm in tf_arms:
                try:
                    htf = macro_4h if arm.is_mtf else None
                    raw_entries, _ = generate_strategy_signals(
                        strategy_id=arm.strategy_id,
                        bars=cal_bars,
                        side_mode=arm.side,
                        stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                        exit_config=ExitManagementConfig(
                            target_r_multiple=2.0, allow_signal_exit=False
                        ),
                        htf_bars=htf,
                    )
                    entries = apply_macro_regime_filter(
                        raw_entries, cal_bars, macro_4h, ema_period=200
                    )
                except Exception:
                    for _e in BATCH12_EXIT_MODES:
                        planned += 1
                        failed += 1
                    continue

                for exit_mode in BATCH12_EXIT_MODES:
                    planned += 1
                    try:
                        res = run_fast_causal_exit_sim(
                            contract=contract,
                            bars=cal_bars,
                            atr14=atr14,
                            entries=entries,
                            exit_mode=exit_mode,
                            timeframe=tf,
                        )
                        executed += 1
                    except Exception:
                        failed += 1
                        continue

                    for exec_mode in BATCH12_EXEC_MODES:
                        eval_rows.append(
                            {
                                "symbol": sym,
                                "timeframe": tf,
                                "arm_id": arm.arm_id,
                                "strategy_id": arm.strategy_id,
                                "side": arm.side,
                                "family": arm.family,
                                "exit_mode": exit_mode.mode_id,
                                "exec_mode": exec_mode,
                                "signals_count": len(entries),
                                **res[exec_mode],
                            }
                        )

    acct = {
        "shard_index": shard_index,
        "symbols_count": len(shard_syms),
        "symbols": ",".join(shard_syms),
        "planned": planned,
        "executed": executed,
        "failed": failed,
        "discarded": discarded,
        "accounted_ok": planned == (executed + failed + discarded),
    }
    write_csv(out_shard / "quality.csv", quality_rows)
    write_csv(out_shard / "splits.csv", split_rows)
    write_csv(out_shard / "evals.csv", eval_rows)
    (out_shard / "accounting.json").write_text(json.dumps(acct, indent=2), encoding="utf-8")
    return acct


def _aggregate_eval_rows(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str, str, str], list[dict[str, Any]]] = {}
    for r in rows:
        key = (r["timeframe"], r["arm_id"], r["exit_mode"], r["exec_mode"])
        grouped.setdefault(key, []).append(r)

    out: list[dict[str, Any]] = []
    for (tf, arm_id, exit_mode, exec_mode), grp in sorted(grouped.items()):
        r0 = grp[0]
        n_syms = len(grp)
        tr = sum(int(x["trades_closed"]) for x in grp)
        wins = sum(int(x["wins_count"]) for x in grp)
        net = sum(float(x["net_sum_usdt"]) for x in grp)
        gw = sum(float(x["gross_wins_usdt"]) for x in grp)
        gl = sum(float(x["gross_losses_usdt"]) for x in grp)
        r_sum = sum(float(x["r_sum"]) for x in grp)
        mfe_sum = sum(float(x["mfe_sum_usdt"]) for x in grp)
        mfe_r_sum = sum(float(x["mfe_r_sum"]) for x in grp)
        mae_r_sum = sum(float(x["mae_r_sum"]) for x in grp)
        st01 = sum(float(x["st01_net_usdt"]) for x in grp)
        st03 = sum(float(x["st03_net_usdt"]) for x in grp)
        liqs = sum(int(x["liquidations"]) for x in grp)
        pos_syms = sum(1 for x in grp if float(x["net_sum_usdt"]) > 0.0)

        sa_tr = sum(int(x["sub_A_trades"]) for x in grp)
        sa_net = sum(float(x["sub_A_net_usdt"]) for x in grp)
        sa_r = sum(float(x["sub_A_r_sum"]) for x in grp)
        sb_tr = sum(int(x["sub_B_trades"]) for x in grp)
        sb_net = sum(float(x["sub_B_net_usdt"]) for x in grp)
        sb_r = sum(float(x["sub_B_r_sum"]) for x in grp)
        sc_tr = sum(int(x["sub_C_trades"]) for x in grp)
        sc_net = sum(float(x["sub_C_net_usdt"]) for x in grp)
        sc_r = sum(float(x["sub_C_r_sum"]) for x in grp)
        pos_subs = sum(1 for v in (sa_net, sb_net, sc_net) if v > 0.0)

        out.append(
            {
                "timeframe": tf,
                "arm_id": arm_id,
                "strategy_id": r0["strategy_id"],
                "side": r0["side"],
                "family": r0["family"],
                "exit_mode": exit_mode,
                "exec_mode": exec_mode,
                "symbols_count": n_syms,
                "trades_closed": tr,
                "win_rate_pct": round(100.0 * wins / tr, 2) if tr else 0.0,
                "pct_symbols_positive": round(100.0 * pos_syms / n_syms, 2) if n_syms else 0.0,
                "net_sum_usdt": round(net, 2),
                "profit_factor": round(gw / gl, 4) if gl > 0.0 else None,
                "expectancy_r": round(r_sum / tr, 4) if tr else 0.0,
                "mean_mfe_r": round(mfe_r_sum / tr, 4) if tr else 0.0,
                "mean_mae_r": round(mae_r_sum / tr, 4) if tr else 0.0,
                "mfe_capture_pct": round(100.0 * net / mfe_sum, 2) if mfe_sum > 0.0 else 0.0,
                "stress_001_net_usdt": round(st01, 2),
                "stress_003_net_usdt": round(st03, 2),
                "liquidations": liqs,
                "sub_A_trades": sa_tr,
                "sub_A_net_usdt": round(sa_net, 2),
                "sub_A_exp_r": round(sa_r / sa_tr, 4) if sa_tr else 0.0,
                "sub_B_trades": sb_tr,
                "sub_B_net_usdt": round(sb_net, 2),
                "sub_B_exp_r": round(sb_r / sb_tr, 4) if sb_tr else 0.0,
                "sub_C_trades": sc_tr,
                "sub_C_net_usdt": round(sc_net, 2),
                "sub_C_exp_r": round(sc_r / sc_tr, 4) if sc_tr else 0.0,
                "positive_subregimes_count": pos_subs,
            }
        )
    return out


def _select_top_finalists(
    summary_15m_30m: Sequence[dict[str, Any]],
    *,
    top_n: int = 12,
) -> list[dict[str, Any]]:
    """Seleciona os Top 10–15 finalistas únicos (arm_id, timeframe) com base em `maker_taker`."""
    mt_rows = [r for r in summary_15m_30m if r["exec_mode"] == "maker_taker"]
    # Mantém apenas o melhor modo de saída por (arm_id, timeframe)
    best_by_pair: dict[tuple[str, str], dict[str, Any]] = {}
    for r in mt_rows:
        key = (r["arm_id"], r["timeframe"])
        cur = best_by_pair.get(key)
        score = (
            1 if int(r["trades_closed"]) >= 200 else 0,
            1 if float(r["stress_003_net_usdt"]) > 0.0 else 0,
            int(r["positive_subregimes_count"]),
            float(r["profit_factor"] or 0.0),
            float(r["expectancy_r"]),
        )
        cur_score = (
            (
                1 if int(cur["trades_closed"]) >= 200 else 0,
                1 if float(cur["stress_003_net_usdt"]) > 0.0 else 0,
                int(cur["positive_subregimes_count"]),
                float(cur["profit_factor"] or 0.0),
                float(cur["expectancy_r"]),
            )
            if cur is not None
            else (-1, -1, -1, -1.0, -999.0)
        )
        if score > cur_score:
            best_by_pair[key] = r

    ranked = sorted(
        best_by_pair.values(),
        key=lambda r: (
            1 if int(r["trades_closed"]) >= 200 else 0,
            1 if float(r["stress_003_net_usdt"]) > 0.0 else 0,
            int(r["positive_subregimes_count"]),
            float(r["profit_factor"] or 0.0),
            float(r["expectancy_r"]),
        ),
        reverse=True,
    )
    # Garante diversidade mínima entre SHORT e LONG (pelo menos até 3 LONGs se existirem)
    shorts = [r for r in ranked if r["side"] == "SHORT"]
    longs = [r for r in ranked if r["side"] == "LONG"]
    picked: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for r in [*shorts[: max(1, top_n - 3)], *longs[:3], *ranked]:
        k = (r["arm_id"], r["timeframe"])
        if k in seen:
            continue
        seen.add(k)
        picked.append(r)
        if len(picked) >= top_n:
            break
    return picked


def run_batch12_aggregate_and_phase2(
    *,
    num_shards: int,
    settings: Batch12Settings,
    client: BitgetPublicClient | None = None,
    wf_folds: int = 4,
    mc_sims: int = 1000,
) -> dict[str, Any]:
    """Consolida Fase 1 (10 shards) e executa Fase 2 (carteira + WF/Sens/MC, holdout selado)."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False.")

    import csv

    out = settings.output_dir
    shards_dir = out / "shards"
    all_quality: list[dict[str, Any]] = []
    all_splits: list[dict[str, Any]] = []
    all_evals: list[dict[str, Any]] = []
    acct_rows: list[dict[str, Any]] = []

    for idx in range(num_shards):
        sd = shards_dir / f"shard_{idx}"
        with (sd / "quality.csv").open(encoding="utf-8") as fp:
            all_quality.extend(csv.DictReader(fp))
        with (sd / "splits.csv").open(encoding="utf-8") as fp:
            all_splits.extend(csv.DictReader(fp))
        with (sd / "evals.csv").open(encoding="utf-8") as fp:
            all_evals.extend(csv.DictReader(fp))
        acct_rows.append(json.loads((sd / "accounting.json").read_text(encoding="utf-8")))

    tot_planned = sum(int(r["planned"]) for r in acct_rows)
    tot_exec = sum(int(r["executed"]) for r in acct_rows)
    tot_fail = sum(int(r["failed"]) for r in acct_rows)
    tot_disc = sum(int(r["discarded"]) for r in acct_rows)
    all_untouched = all(str(r["holdout_is_untouched"]) == "True" for r in all_splits)
    max_unlock = max((int(r["holdout_unlock_count"]) for r in all_splits), default=0)
    if not all_untouched or max_unlock != 0:
        raise RuntimeError("Holdout seal violated in Fase 1 shards!")

    agg_all = _aggregate_eval_rows(all_evals)
    sum_15_30 = [r for r in agg_all if r["timeframe"] in BATCH12_MAIN_TFS]
    sum_5m_ctrl = [r for r in agg_all if r["timeframe"] == "5m"]
    top_candidates = _select_top_finalists(sum_15_30, top_n=settings.top_finalists)

    write_csv(out / "data_quality_report.csv", all_quality)
    write_csv(out / "split_audit.csv", all_splits)
    write_csv(out / "accounting.csv", acct_rows)
    write_csv(out / "phase1_summary_15m_30m.csv", sum_15_30)
    write_csv(out / "phase1_control_5m.csv", sum_5m_ctrl)
    write_csv(out / "phase1_top_candidates.csv", top_candidates)

    # =========================================================================
    # FASE 2 — CARTEIRA MULTI-ATIVO + WF (4 folds) + SENSIBILIDADE + MC (1.000)
    # Reusa exclusivamente cache local baixado pela Fase 1 (holdout 100% SELADO)
    # =========================================================================
    cache = MarketDataCache(settings.cache_dir)
    api = client or BitgetPublicClient(cache=cache, request_interval_seconds=0.05)
    contracts = {c.symbol.upper(): c for c in api.fetch_contracts(use_cache=True)}
    cfg = load_lab_config()
    p20, p50 = _derive_batch3_profiles(cfg.get_profile("reference_baseline"))
    exit_by_id = {m.mode_id: m for m in BATCH12_EXIT_MODES}

    # Carrega séries 15m/30m e 4H do cache apenas para os TFs presentes nos finalistas
    needed_tfs = sorted({r["timeframe"] for r in top_candidates})
    assets_by_tf: dict[str, dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]]] = {
        tf: {} for tf in needed_tfs
    }
    macro_by_tf_sym: dict[str, dict[str, tuple[OHLCVBar, ...]]] = {tf: {} for tf in needed_tfs}
    atr_by_tf_sym: dict[str, dict[str, list[float]]] = {tf: {} for tf in needed_tfs}
    qvol_by_tf_sym: dict[str, dict[str, list[float]]] = {tf: {} for tf in needed_tfs}

    for sym in settings.symbols:
        if sym not in contracts:
            continue
        series_map, _ = _collect_ltf_symbol(
            client=api,
            symbol=sym,
            start_ms=settings.start_ms,
            end_ms=settings.end_ms,
            timeframes=needed_tfs,
            macro_warmup_days=settings.macro_warmup_days,
        )
        m4_full = series_map["4H"]
        for tf in needed_tfs:
            sp = split_dataset_chronologically(series_map[tf], config=SPLIT_CONFIG_60_20_20)
            if not sp.holdout_is_untouched or sp.holdout_unlock_count != 0:
                raise RuntimeError(f"Holdout seal violated in Fase 2 for {sym} {tf}!")
            cal_bars = sp.calibration_bars
            cut = cal_bars[-1].close_timestamp_ms
            assets_by_tf[tf][sym] = (contracts[sym], cal_bars)
            macro_by_tf_sym[tf][sym] = tuple(b for b in m4_full if b.close_timestamp_ms <= cut)
            atr_by_tf_sym[tf][sym] = _compute_atr_filled(cal_bars, contracts[sym].tick_size, 14)
            pq = [0.0] * (len(cal_bars) + 1)
            for idx_b, b in enumerate(cal_bars):
                pq[idx_b + 1] = pq[idx_b] + max(0.0, b.volume * b.close)
            qvol_by_tf_sym[tf][sym] = pq

    p2_summary: list[dict[str, Any]] = []
    p2_wf: list[dict[str, Any]] = []
    p2_sens: list[dict[str, Any]] = []
    p2_sub: list[dict[str, Any]] = []

    for cand in top_candidates:
        tf = cand["timeframe"]
        sid = cand["strategy_id"]
        side: Literal["LONG", "SHORT"] = cand["side"]
        exit_mode = exit_by_id[cand["exit_mode"]]
        is_mtf = sid in _MTF_STRATEGY_IDS
        assets_tf = assets_by_tf[tf]
        atr_tf = atr_by_tf_sym[tf]
        qvol_tf = qvol_by_tf_sym[tf]

        base_sigs: dict[str, tuple[list[EntrySignal], list[Any]]] = {}
        for sym, (_, cal_bars) in assets_tf.items():
            m4 = macro_by_tf_sym[tf][sym]
            raw_e, _ = generate_strategy_signals(
                strategy_id=sid,
                bars=cal_bars,
                side_mode=side,
                stop_config=StopModelConfig(mode="atr", atr_multiplier=2.0),
                exit_config=ExitManagementConfig(target_r_multiple=2.0, allow_signal_exit=False),
                htf_bars=m4 if is_mtf else None,
            )
            filt_e = apply_macro_regime_filter(raw_e, cal_bars, m4, ema_period=200)
            base_sigs[sym] = (filt_e, [])

        # Quebra por sub-regime A/B/C da Fase 1 (por lado/estratégia/TF)
        p2_sub.append(
            {
                "arm_id": cand["arm_id"],
                "timeframe": tf,
                "side": side,
                "family": cand["family"],
                "exit_mode": exit_mode.mode_id,
                "exec_mode": "maker_taker",
                "sub_A_trades": cand["sub_A_trades"],
                "sub_A_net_usdt": cand["sub_A_net_usdt"],
                "sub_A_exp_r": cand["sub_A_exp_r"],
                "sub_B_trades": cand["sub_B_trades"],
                "sub_B_net_usdt": cand["sub_B_net_usdt"],
                "sub_B_exp_r": cand["sub_B_exp_r"],
                "sub_C_trades": cand["sub_C_trades"],
                "sub_C_net_usdt": cand["sub_C_net_usdt"],
                "sub_C_exp_r": cand["sub_C_exp_r"],
                "positive_subregimes_count": cand["positive_subregimes_count"],
            }
        )

        # Sub-slices dos 4 folds OOS nos últimos 75% da calibração
        folds_slices = []
        for fi in range(wf_folds):
            fs = 0.25 + 0.75 * (fi / wf_folds)
            fe = 0.25 + 0.75 * ((fi + 1) / wf_folds)
            fa: dict[str, tuple[ContractSpec, tuple[OHLCVBar, ...]]] = {}
            fsigs: dict[str, tuple[list[EntrySignal], list[Any]]] = {}
            fatr: dict[str, list[float]] = {}
            for sym, (ct, bars) in assets_tf.items():
                i0, i1 = int(len(bars) * fs), int(len(bars) * fe)
                if i1 - i0 < 10:
                    continue
                fa[sym] = (ct, bars[i0:i1])
                fatr[sym] = atr_tf[sym][i0:i1]
                re_e = [
                    EntrySignal(
                        strategy_id=s.strategy_id,
                        signal_bar_index=s.signal_bar_index - i0,
                        side=s.side,
                        order_type=s.order_type,
                        trigger_price=s.trigger_price,
                        invalidation_price=s.invalidation_price,
                        expiry_bars=s.expiry_bars,
                        stop_config=s.stop_config,
                        exit_config=s.exit_config,
                        structural_stop_level=s.structural_stop_level,
                        explicit_stop_price=s.explicit_stop_price,
                    )
                    for s in base_sigs[sym][0]
                    if i0 <= s.signal_bar_index < i1
                ]
                fsigs[sym] = (re_e, [])
            folds_slices.append((fi + 1, fa, fsigs, fatr))

        for prof in (p50, p20):
            for exec_mode in BATCH12_EXEC_MODES:
                pm = simulate_portfolio_exit_mode(
                    assets_data=assets_tf,
                    base_signals_by_sym=base_sigs,
                    exit_mode=exit_mode,
                    timeframe=tf,
                    profile=prof,
                    exec_mode=exec_mode,
                    tie_breaker="volume_24h",
                    atr_by_sym=atr_tf,
                    prefix_qvol_by_sym=qvol_tf,
                    include_trade_pnls=True,
                )
                pnls = pm.pop("closed_pnls", [])
                pm.pop("closed_r_multiples", None)
                mc = bootstrap_trade_drawdown(
                    pnls,
                    initial_capital_usdt=prof.capital_usdt,
                    n_simulations=mc_sims,
                    mode="permutation",
                    seed=42,
                    max_acceptable_drawdown_pct=25.0,
                )
                wf_pos = 0
                wf_rets: list[float] = []
                for fnum, fa, fsigs, fatr in folds_slices:
                    fm = simulate_portfolio_exit_mode(
                        assets_data=fa,
                        base_signals_by_sym=fsigs,
                        exit_mode=exit_mode,
                        timeframe=tf,
                        profile=prof,
                        exec_mode=exec_mode,
                        tie_breaker="volume_24h",
                        atr_by_sym=fatr,
                    )
                    fr = float(fm["net_return_pct"])
                    wf_rets.append(fr)
                    if fr > 0.0:
                        wf_pos += 1
                    p2_wf.append(
                        {
                            "arm_id": cand["arm_id"],
                            "timeframe": tf,
                            "side": side,
                            "exit_mode": exit_mode.mode_id,
                            "profile_id": prof.id,
                            "exec_mode": exec_mode,
                            "fold": fnum,
                            "trades_closed": fm["trades_closed"],
                            "net_return_pct": fm["net_return_pct"],
                            "profit_factor": fm["profit_factor"],
                            "max_drawdown_pct": fm["max_drawdown_pct"],
                        }
                    )

                p2_summary.append(
                    {
                        "arm_id": cand["arm_id"],
                        "strategy_id": sid,
                        "side": side,
                        "family": cand["family"],
                        "timeframe": tf,
                        "exit_mode": exit_mode.mode_id,
                        **pm,
                        "wf_folds_positive": wf_pos,
                        "wf_folds_total": wf_folds,
                        "wf_mean_ret_pct": round(statistics.mean(wf_rets), 2) if wf_rets else 0.0,
                        "mc_dd_p50_pct": round(mc.dd_pct_p50, 2),
                        "mc_dd_p95_pct": round(mc.dd_pct_p95, 2),
                        "mc_prob_dd_gt_25_pct": round(mc.breach_probability_pct, 2),
                    }
                )

        # Sensibilidade de parâmetros vizinhos em reference_50_5x / maker_taker
        for nmode in BATCH12_SENSITIVITY_MODES:
            nm = simulate_portfolio_exit_mode(
                assets_data=assets_tf,
                base_signals_by_sym=base_sigs,
                exit_mode=nmode,
                timeframe=tf,
                profile=p50,
                exec_mode="maker_taker",
                tie_breaker="volume_24h",
                atr_by_sym=atr_tf,
                prefix_qvol_by_sym=qvol_tf,
            )
            p2_sens.append(
                {
                    "arm_id": cand["arm_id"],
                    "timeframe": tf,
                    "side": side,
                    "neighbor_id": nmode.mode_id,
                    "trades_closed": nm["trades_closed"],
                    "net_return_pct": nm["net_return_pct"],
                    "profit_factor": nm["profit_factor"],
                    "expectancy_r": nm["expectancy_r"],
                    "max_drawdown_pct": nm["max_drawdown_pct"],
                    "stress_003_net_usdt": nm["stress_003_net_usdt"],
                }
            )

    write_csv(out / "phase2_portfolio_summary.csv", p2_summary)
    write_csv(out / "phase2_walk_forward_folds.csv", p2_wf)
    write_csv(out / "phase2_sensitivity.csv", p2_sens)
    write_csv(out / "phase2_subregimes.csv", p2_sub)

    manifest = {
        "batch": "lote_empirico_12_ltf_122_templates",
        "git_commit_sha": resolve_git_commit_sha(),
        "generated_at_utc": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_trading_enabled": LIVE_TRADING_ENABLED,
        "all_holdouts_untouched": all_untouched,
        "holdout_unlock_count": max_unlock,
        "symbols_count": len(settings.symbols),
        "symbols": list(settings.symbols),
        "window_start_utc": iso_utc(settings.start_ms),
        "window_end_utc": iso_utc(settings.end_ms),
        "calibration_start_utc": all_splits[0]["calibration_start_utc"] if all_splits else "",
        "calibration_end_utc": all_splits[0]["calibration_end_utc"] if all_splits else "",
        "holdout_start_utc": all_splits[0]["holdout_start_utc"] if all_splits else "",
        "macro_filter": "4H_EMA200_CAUSAL",
        "tie_breaker": "volume_24h",
        "exit_modes": [m.mode_id for m in BATCH12_EXIT_MODES],
        "control_5m_arms": sorted(BATCH12_5M_CONTROL_IDS),
        "accounting": {
            "planned": tot_planned,
            "executed": tot_exec,
            "failed": tot_fail,
            "discarded": tot_disc,
            "accounted_ok": tot_planned == (tot_exec + tot_fail + tot_disc),
        },
        "caveats": list(BATCH12_CAVEATS),
        "counts": {
            "data_quality_rows": len(all_quality),
            "split_audit_rows": len(all_splits),
            "phase1_summary_15m_30m_rows": len(sum_15_30),
            "phase1_control_5m_rows": len(sum_5m_ctrl),
            "phase1_top_candidates_rows": len(top_candidates),
            "phase2_portfolio_summary_rows": len(p2_summary),
            "phase2_walk_forward_folds_rows": len(p2_wf),
            "phase2_sensitivity_rows": len(p2_sens),
            "phase2_subregimes_rows": len(p2_sub),
        },
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest
