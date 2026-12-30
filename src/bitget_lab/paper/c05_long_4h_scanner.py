"""Scanner independente read-only — C05_LONG_HYBRID | 4H (Lote Empírico 18).

14º scanner multi-ativo em Paper Trading SOMENTE LEITURA (LIVE_TRADING_ENABLED = False).
Totalmente isolado dos 13 workflows já ativos e das branches paper-state/* existentes:
- Estratégia: C05 (Dragonfly Doji), SOMENTE lado LONG.
- Saída: hybrid_p50_2_0r_be_trail (50% em 2.0R + Breakeven + Trailing ATR 2.0x).
- Timeframe: 4H agregado causalmente de 1H fechado em UTC (lookback 1200h = 300 barras 4H).
- Filtro macro causal: 4H_EMA200_CAUSAL (EMA200 4H sem NaN).
- Desempate causal: volume_24h | Execução: taker_taker | máx. 2 posições simultâneas.
- Cron UTC: "22 */4 * * *" | Branch: paper-state/c05-long-4h.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bitget_lab import LIVE_TRADING_ENABLED
from bitget_lab.data import BitgetPublicClient
from bitget_lab.paper.lote15_htf_scanner import (
    _HYB_2R,
    HtfPaperScannerSpec,
    run_lote15_paper_scanner_cycle,
)
from bitget_lab.risk import CostModelConfig

C05_LONG_HYBRID_SPEC = HtfPaperScannerSpec(
    scanner_id="C05_LONG_HYBRID",
    strategy_id="C05",
    timeframe="4H",
    hours_per_bar=4,
    side_mode="LONG",
    exit_mode=_HYB_2R,
    filter_mode="4H_EMA200_CAUSAL",
    cron_utc="22 */4 * * *",
    branch="paper-state/c05-long-4h",
    state_dir="state/paper_c05_long_4h",
    reports_dir="reports/paper_c05_long_4h",
    min_bars=210,
    lookback_1h_hours=1200,  # 300 barras 4H fechadas (50d -> EMA200 4H convergida sem NaN)
    convergence_check="ema200",
    family="CANDLES_LONG_HTF",
)


def run_paper_c05_long_4h_cycle(
    *,
    state_dir: Path | None = None,
    reports_dir: Path | None = None,
    now_utc_ms: int | None = None,
    client: BitgetPublicClient | None = None,
    cost_model: CostModelConfig | None = None,
    max_symbols_override: int | None = None,
    min_volume_24h_usdt: float = 1_000_000.0,
    max_effective_min_notional_usdt: float = 5.0,
    request_interval_seconds: float = 0.08,
) -> dict[str, Any]:
    """Executa um ciclo barra-a-barra do scanner read-only C05_LONG_HYBRID | 4H."""
    if LIVE_TRADING_ENABLED:
        raise RuntimeError("LIVE_TRADING_ENABLED must remain False (paper trading read-only).")
    return run_lote15_paper_scanner_cycle(
        spec=C05_LONG_HYBRID_SPEC,
        state_dir=state_dir,
        reports_dir=reports_dir,
        now_utc_ms=now_utc_ms,
        client=client,
        cost_model=cost_model,
        max_symbols_override=max_symbols_override,
        min_volume_24h_usdt=min_volume_24h_usdt,
        max_effective_min_notional_usdt=max_effective_min_notional_usdt,
        request_interval_seconds=request_interval_seconds,
    )
