"""Fechamento do Lote 8: Validação Etapa A (holdout selado) + Holdout Uso Único (Etapa B).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; somente endpoints públicos read-only (zero API keys).
- Isolamento absoluto do bitget-ai-trader; sem alterar nenhum dos 4 workflows de paper trading
  nem as branches paper-state/*.
- Parâmetros congelados (4H_EMA200_CAUSAL, tie_breaker = "volume_24h", ATR 2.0x / TP 2.0R)
  para os 4 finalistas aprovados do Lote 8:
    * S60_SHORT_ATR2R | 2H (Ichimoku — prioridade #1)
    * C11_SHORT_2R | 2H (Bearish Pin Bar)
    * C15_SHORT_2R | 2H (Bearish Harami)
    * S67_SHORT_ATR2R | 2H (MTF 4H EMA200 + 2H)
- Etapa A (calibração 80%, holdout 100% SELADO):
    * Walk-forward causal (4 folds OOS nos últimos 75% da calibração).
    * Sensibilidade de vizinhos: target_r_multiple = (1.5, 2.0, 2.5) e
      atr_multiplier = (1.5, 2.0, 2.5).
    * Monte Carlo de drawdown (1.000 simulações) no agregado das 50 moedas e nas 2 carteiras.
- Etapa B (uso único):
    * Desbloqueia o holdout final de 20% (2026-09-07T14:00Z a 2026-12-24T22:00Z UTC)
      UMA ÚNICA VEZ via `unlock_holdout_for_final_test()` (`holdout_unlock_count == 1`),
      usando funding real da Bitget + estresse conservador de 0,01% e 0,03%/8h.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from bitget_lab.data import BitgetPublicClient
from bitget_lab.research.batch4_market_wide import FixedStrategyArm
from bitget_lab.research.batch6_validation_holdout import (
    Batch6ValHoldoutSettings,
    collect_batch6_validation_shard,
    run_batch6_validation_and_holdout,
)
from bitget_lab.research.batch8_short_2h import BATCH8_STRATEGIES, BATCH8_TIMEFRAMES

DATA_SOURCE = "bitget_public_v2_real_50_universe_batch8_val_holdout"
Batch8ValHoldoutSettings = Batch6ValHoldoutSettings
_ARMS_BY_ID: dict[str, FixedStrategyArm] = {a.arm_id: a for a in BATCH8_STRATEGIES}

BATCH8_FINALISTS: tuple[tuple[FixedStrategyArm, str], ...] = (
    (_ARMS_BY_ID["S60_SHORT_ATR2R"], "2H"),
    (_ARMS_BY_ID["C11_SHORT_2R"], "2H"),
    (_ARMS_BY_ID["C15_SHORT_2R"], "2H"),
    (_ARMS_BY_ID["S67_SHORT_ATR2R"], "2H"),
)


def collect_batch8_validation_shard(
    *,
    shard_index: int,
    num_shards: int,
    settings: Batch8ValHoldoutSettings,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Reutiliza coleta pública read-only (1H, 4H market+mark, contratos, funding real 130d)."""
    return collect_batch6_validation_shard(
        shard_index=shard_index,
        num_shards=num_shards,
        settings=settings,
        client=client,
    )


def run_batch8_validation_and_holdout(
    *,
    settings: Batch8ValHoldoutSettings,
    finalists: Sequence[tuple[FixedStrategyArm, str]] = BATCH8_FINALISTS,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Executa Etapa A (calibração 80%, holdout selado) e Etapa B (holdout 2H uso único)."""
    return run_batch6_validation_and_holdout(
        settings=settings,
        finalists=finalists,
        client=client,
        data_source=DATA_SOURCE,
        timeframes=BATCH8_TIMEFRAMES,
    )
