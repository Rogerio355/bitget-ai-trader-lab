"""Lote Empírico 8: 12 novos templates inéditos SHORT | 2H em 50 moedas.

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; somente endpoints públicos read-only (zero API keys).
- Isolamento absoluto do bitget-ai-trader; sem alterar nenhum dos 4 workflows de paper trading
  nem as branches paper-state/*.
- Zero recalibração por moeda: 12 braços SHORT | 2H (ATR 2.0x / TP 2.0R) congelados em todo o
  universo de 50 moedas elegíveis de eligible_universe_18m.csv (2025-07-01..2026-12-25 UTC).
- 2H agregado exclusivamente de 1H fechado em UTC; filtro causal 4H_EMA200_CAUSAL e braço MTF
  S67 usam exclusivamente candles 4H fechados (zero look-ahead).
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

DATA_SOURCE = "bitget_public_v2_real_50_universe_batch8_short_2h"
BATCH8_TIMEFRAMES: tuple[str, ...] = ("2H",)
BATCH8_TIE_BREAKER = BATCH6_TIE_BREAKER
Batch8Settings = Batch6Settings

# Os 12 braços exclusivamente SHORT | 2H aprovados em docs/PLANO_LOTE_EMPIRICO_8.md
BATCH8_STRATEGIES: tuple[FixedStrategyArm, ...] = (
    # Bloco A — Osciladores / Indicadores / MTF (8 SHORT)
    FixedStrategyArm("S60_SHORT_ATR2R", "S60", "SHORT", "native_atr"),
    FixedStrategyArm("S40_SHORT_ATR2R", "S40", "SHORT", "native_atr"),
    FixedStrategyArm("S48_SHORT_ATR2R", "S48", "SHORT", "native_atr"),
    FixedStrategyArm("S52_SHORT_ATR2R", "S52", "SHORT", "native_atr"),
    FixedStrategyArm("S54_SHORT_ATR2R", "S54", "SHORT", "native_atr"),
    FixedStrategyArm("S67_SHORT_ATR2R", "S67", "SHORT", "native_atr"),
    FixedStrategyArm("S41_SHORT_ATR2R", "S41", "SHORT", "native_atr"),
    FixedStrategyArm("S26_SHORT_ATR2R", "S26", "SHORT", "native_atr"),
    # Bloco B — Candles / Price Action Inéditos (4 SHORT)
    FixedStrategyArm("C37_SHORT_2R", "C37", "SHORT", "native_atr"),
    FixedStrategyArm("C41_SHORT_2R", "C41", "SHORT", "native_atr"),
    FixedStrategyArm("C11_SHORT_2R", "C11", "SHORT", "native_atr"),
    FixedStrategyArm("C15_SHORT_2R", "C15", "SHORT", "native_atr"),
)


def run_batch8_shard(
    *,
    shard_index: int,
    num_shards: int,
    settings: Batch8Settings,
    strategies: Sequence[FixedStrategyArm] = BATCH8_STRATEGIES,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Executa coleta, qualidade, split 60/20/20 selado e avaliação dos 12 braços SHORT | 2H."""
    return run_batch6_shard(
        shard_index=shard_index,
        num_shards=num_shards,
        settings=settings,
        strategies=strategies,
        client=client,
    )


def run_batch8_aggregate_and_portfolio(
    *,
    num_shards: int,
    settings: Batch8Settings,
    strategies: Sequence[FixedStrategyArm] = BATCH8_STRATEGIES,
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
