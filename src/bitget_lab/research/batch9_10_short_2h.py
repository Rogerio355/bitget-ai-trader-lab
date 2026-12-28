"""Lote Empírico 9+10: 24 novos templates inéditos SHORT | 2H em 50 moedas (run único).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; somente endpoints públicos read-only (zero API keys).
- Isolamento absoluto do bitget-ai-trader; sem alterar nenhum dos 5 workflows de paper trading
  nem as branches paper-state/*.
- Zero recalibração por moeda: 24 braços SHORT | 2H (ATR 2.0x / TP 2.0R) inéditos (sem repetir
  L4, L6, L7 ou L8) sobre eligible_universe_18m.csv (2025-07-01..2026-12-25 UTC).
- 2H agregado exclusivamente de 1H fechado em UTC; filtro causal 4H_EMA200_CAUSAL e braços MTF
  (S68, S70) usam exclusivamente candles 4H fechados (zero look-ahead).
- Desempate causal de carteira congelado em tie_breaker = "volume_24h".
- Split cronológico 60% / 20% / 20% mantendo o holdout final (~2026-09-07 a 2026-12-25 UTC)
  100% SELADO (holdout_is_untouched == True, holdout_unlock_count == 0).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from bitget_lab.data import BitgetPublicClient
from bitget_lab.research.batch4_market_wide import FixedStrategyArm
from bitget_lab.research.batch6_new_templates import (
    BATCH6_TIE_BREAKER,
    Batch6Settings,
    run_batch6_aggregate_and_portfolio,
    run_batch6_shard,
)

DATA_SOURCE = "bitget_public_v2_real_50_universe_batch9_10_short_2h"
BATCH9_10_TIMEFRAMES: tuple[str, ...] = ("2H",)
BATCH9_10_TIE_BREAKER = BATCH6_TIE_BREAKER
Batch910Settings = Batch6Settings

# 24 braços exclusivamente SHORT | 2H (12 do Lote 9 + 12 adicionais do Lote 10)
BATCH9_10_STRATEGIES: tuple[FixedStrategyArm, ...] = (
    # --- Lote 9 (Bloco A — Indicadores / Médias / Pullback / MTF) ---
    FixedStrategyArm("S39_SHORT_ATR2R", "S39", "SHORT", "native_atr"),
    FixedStrategyArm("S14_SHORT_ATR2R", "S14", "SHORT", "native_atr"),
    FixedStrategyArm("S23_SHORT_ATR2R", "S23", "SHORT", "native_atr"),
    FixedStrategyArm("S32_SHORT_ATR2R", "S32", "SHORT", "native_atr"),
    FixedStrategyArm("S34_SHORT_ATR2R", "S34", "SHORT", "native_atr"),
    FixedStrategyArm("S68_SHORT_ATR2R", "S68", "SHORT", "native_atr"),
    # --- Lote 9 (Bloco B — Candles / Price Action) ---
    FixedStrategyArm("C35_SHORT_2R", "C35", "SHORT", "native_atr"),
    FixedStrategyArm("C29_SHORT_2R", "C29", "SHORT", "native_atr"),
    FixedStrategyArm("C17_SHORT_2R", "C17", "SHORT", "native_atr"),
    FixedStrategyArm("C19_SHORT_2R", "C19", "SHORT", "native_atr"),
    FixedStrategyArm("C02_SHORT_2R", "C02", "SHORT", "native_atr"),
    FixedStrategyArm("C31_SHORT_2R", "C31", "SHORT", "native_atr"),
    # --- Lote 10 (Bloco C — Tendência / Osciladores / MTF) ---
    FixedStrategyArm("S61_SHORT_ATR2R", "S61", "SHORT", "native_atr"),
    FixedStrategyArm("S58_SHORT_ATR2R", "S58", "SHORT", "native_atr"),
    FixedStrategyArm("S70_SHORT_ATR2R", "S70", "SHORT", "native_atr"),
    FixedStrategyArm("S42_SHORT_ATR2R", "S42", "SHORT", "native_atr"),
    FixedStrategyArm("S13_SHORT_ATR2R", "S13", "SHORT", "native_atr"),
    FixedStrategyArm("S31_SHORT_ATR2R", "S31", "SHORT", "native_atr"),
    # --- Lote 10 (Bloco D — Candles / Price Action) ---
    FixedStrategyArm("C25_SHORT_2R", "C25", "SHORT", "native_atr"),
    FixedStrategyArm("C27_SHORT_2R", "C27", "SHORT", "native_atr"),
    FixedStrategyArm("C39_SHORT_2R", "C39", "SHORT", "native_atr"),
    FixedStrategyArm("C13_SHORT_2R", "C13", "SHORT", "native_atr"),
    FixedStrategyArm("C07_SHORT_2R", "C07", "SHORT", "native_atr"),
    FixedStrategyArm("C06_SHORT_2R", "C06", "SHORT", "native_atr"),
)


def run_batch9_10_shard(
    *,
    shard_index: int,
    num_shards: int,
    settings: Batch910Settings,
    strategies: Sequence[FixedStrategyArm] = BATCH9_10_STRATEGIES,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Executa coleta única, qualidade, split 60/20/20 selado e avaliação dos 24 braços."""
    return run_batch6_shard(
        shard_index=shard_index,
        num_shards=num_shards,
        settings=settings,
        strategies=strategies,
        client=client,
    )


def run_batch9_10_aggregate_and_portfolio(
    *,
    num_shards: int,
    settings: Batch910Settings,
    strategies: Sequence[FixedStrategyArm] = BATCH9_10_STRATEGIES,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Consolida shards das 50 moedas e simula carteiras multi-ativo (volume_24h causal)."""
    return run_batch6_aggregate_and_portfolio(
        num_shards=num_shards,
        settings=settings,
        strategies=strategies,
        client=client,
        data_source=DATA_SOURCE,
        control_arms=(),
    )
