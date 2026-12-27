"""Lote Empírico 7: 12 templates inéditos exclusivamente LONG em 50 moedas (1H/2H).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; somente endpoints públicos read-only (zero API keys).
- Isolamento absoluto do bitget-ai-trader; sem alterar nenhum dos 3 workflows de paper trading
  nem as branches paper-state/*.
- Zero recalibração por moeda: 12 braços LONG (ATR 2.0x / TP 2.0R) congelados em todo o universo
  de 50 moedas elegíveis de eligible_universe_18m.csv (2025-07-01..2026-12-25 UTC).
- 2H agregado exclusivamente de 1H fechado em UTC; filtro causal 4H_EMA200_CAUSAL e braço MTF
  S71 usam exclusivamente candles 4H fechados (zero look-ahead).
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

DATA_SOURCE = "bitget_public_v2_real_50_universe_batch7_long"
BATCH7_TIMEFRAMES: tuple[str, ...] = ("1H", "2H")
BATCH7_TIE_BREAKER = BATCH6_TIE_BREAKER
Batch7Settings = Batch6Settings

# Os 12 braços exclusivamente LONG aprovados em docs/PLANO_LOTE_EMPIRICO_7.md
BATCH7_STRATEGIES: tuple[FixedStrategyArm, ...] = (
    # Bloco A — Médias / Indicadores / MTF (6 LONG)
    FixedStrategyArm("S29_LONG_ATR2R", "S29", "LONG", "native_atr"),
    FixedStrategyArm("S20_LONG_ATR2R", "S20", "LONG", "native_atr"),
    FixedStrategyArm("S17_LONG_ATR2R", "S17", "LONG", "native_atr"),
    FixedStrategyArm("S28_LONG_ATR2R", "S28", "LONG", "native_atr"),
    FixedStrategyArm("S71_LONG_ATR2R", "S71", "LONG", "native_atr"),
    FixedStrategyArm("S45_LONG_ATR2R", "S45", "LONG", "native_atr"),
    # Bloco B — Candles / Price Action (6 LONG)
    FixedStrategyArm("C40_LONG_2R", "C40", "LONG", "native_atr"),
    FixedStrategyArm("C28_LONG_2R", "C28", "LONG", "native_atr"),
    FixedStrategyArm("C30_LONG_2R", "C30", "LONG", "native_atr"),
    FixedStrategyArm("C20_LONG_2R", "C20", "LONG", "native_atr"),
    FixedStrategyArm("C22_LONG_2R", "C22", "LONG", "native_atr"),
    FixedStrategyArm("C05_LONG_2R", "C05", "LONG", "native_atr"),
)


def run_batch7_shard(
    *,
    shard_index: int,
    num_shards: int,
    settings: Batch7Settings,
    strategies: Sequence[FixedStrategyArm] = BATCH7_STRATEGIES,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Executa coleta, qualidade, split 60/20/20 selado e avaliação dos 12 braços LONG."""
    return run_batch6_shard(
        shard_index=shard_index,
        num_shards=num_shards,
        settings=settings,
        strategies=strategies,
        client=client,
    )


def run_batch7_aggregate_and_portfolio(
    *,
    num_shards: int,
    settings: Batch7Settings,
    strategies: Sequence[FixedStrategyArm] = BATCH7_STRATEGIES,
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
