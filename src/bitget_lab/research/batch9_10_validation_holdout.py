"""Fechamento do Lote 9+10: Etapa A (holdout selado) + Etapa B (Holdout 2H Uso Único).

Regras invioláveis:
- LIVE_TRADING_ENABLED permanece False; somente endpoints públicos read-only (zero API keys).
- Isolamento absoluto do bitget-ai-trader; sem alterar nenhum dos 5 workflows de paper trading
  nem as branches paper-state/*.
- Configuração hipotética de slots por perfil (sem alterar os scanners ao vivo):
    * reference_20_5x (US$ 20, 5x): máx. 5 posições simultâneas, risco total aberto máx. 10%
      (2%/trade × 5 vagas), verificação estrita de margem livre, min_qty, min_notional e liqS.
    * reference_50_5x (US$ 50, 5x): máx. 2 posições simultâneas, risco total aberto máx. 4%.
- 5 finalistas congelados (4H_EMA200_CAUSAL, tie_breaker = "volume_24h", ATR 2.0x / TP 2.0R):
    * S14_SHORT_ATR2R | 2H (EMA 7/200)
    * S32_SHORT_ATR2R | 2H (Triple SMA 20/50/200)
    * C13_SHORT_2R | 2H (Bearish Engulfing)
    * C39_SHORT_2R | 2H (Three Outside Down)
    * C02_SHORT_2R | 2H (Shooting Star — recorde 90% no agregado)
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from bitget_lab.catalog import AccountProfile, load_lab_config
from bitget_lab.data import BitgetPublicClient
from bitget_lab.research.batch3_altcoins import _derive_batch3_profiles
from bitget_lab.research.batch4_market_wide import FixedStrategyArm
from bitget_lab.research.batch6_validation_holdout import (
    Batch6ValHoldoutSettings,
    collect_batch6_validation_shard,
    run_batch6_validation_and_holdout,
)
from bitget_lab.research.batch9_10_short_2h import BATCH9_10_STRATEGIES, BATCH9_10_TIMEFRAMES

DATA_SOURCE = "bitget_public_v2_real_50_universe_batch9_10_val_holdout"
Batch910ValHoldoutSettings = Batch6ValHoldoutSettings
_ARMS_BY_ID: dict[str, FixedStrategyArm] = {a.arm_id: a for a in BATCH9_10_STRATEGIES}

BATCH9_10_FINALISTS: tuple[tuple[FixedStrategyArm, str], ...] = (
    (_ARMS_BY_ID["S14_SHORT_ATR2R"], "2H"),
    (_ARMS_BY_ID["S32_SHORT_ATR2R"], "2H"),
    (_ARMS_BY_ID["C13_SHORT_2R"], "2H"),
    (_ARMS_BY_ID["C39_SHORT_2R"], "2H"),
    (_ARMS_BY_ID["C02_SHORT_2R"], "2H"),
)


def build_batch9_10_portfolio_profiles() -> tuple[AccountProfile, AccountProfile]:
    """Constrói perfis: ref_20_5x (5 slots, risco aberto máx. 10%) e ref_50_5x (2 slots, 4%)."""
    p20, p50 = _derive_batch3_profiles(load_lab_config().get_profile("reference_baseline"))
    p20_5slots = p20.model_copy(
        update={
            "label": "Reference 20 USDT 5x (5 slots, strict margin)",
            "max_simultaneous_positions": 5,
            "max_total_open_risk_pct": 10.0,
        }
    )
    return p20_5slots, p50


def collect_batch9_10_validation_shard(
    *,
    shard_index: int,
    num_shards: int,
    settings: Batch910ValHoldoutSettings,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Reutiliza coleta pública read-only (1H, 4H market+mark, contratos, funding real 130d)."""
    return collect_batch6_validation_shard(
        shard_index=shard_index,
        num_shards=num_shards,
        settings=settings,
        client=client,
    )


def run_batch9_10_validation_and_holdout(
    *,
    settings: Batch910ValHoldoutSettings,
    finalists: Sequence[tuple[FixedStrategyArm, str]] = BATCH9_10_FINALISTS,
    client: BitgetPublicClient | None = None,
) -> dict[str, Any]:
    """Executa Etapa A (calibração 80%, holdout selado) e Etapa B (holdout 2H uso único)."""
    port_profiles = build_batch9_10_portfolio_profiles()
    return run_batch6_validation_and_holdout(
        settings=settings,
        finalists=finalists,
        client=client,
        data_source=DATA_SOURCE,
        timeframes=BATCH9_10_TIMEFRAMES,
        port_profiles_override=port_profiles,
    )
