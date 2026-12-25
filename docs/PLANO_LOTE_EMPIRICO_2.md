# Plano Experimental — Lote Empírico 2 (Multi-Regime 2024–2026)

## 1. Regras Invioláveis e Arquivamento do Lote 1
- **Isolamento absoluto:** repositório `Rogerio355/bitget-ai-trader-lab` apenas.
- **Segurança:** `LIVE_TRADING_ENABLED = False`, zero API keys, somente endpoints públicos read-only da Bitget.
- **Lote 1 arquivado:** o holdout de Q4/2025 (`2025-10-19` a `2025-12-31` UTC) foi consumido (`reports/holdout_final_lote_1/ARCHIVED_LOTE_1.md`) e **não** será reutilizado para recalibrar as 5 configurações reprovadas do Lote 1.

## 2. Escopo e Janela Multi-Regime
- **Pares:** `BTCUSDT`, `ETHUSDT`, `SOLUSDT` (Perpétuos USDT-M).
- **Timeframes:** `15m`, `1H`, `4H` (candles de mercado + `mark price` + `ContractSpec` reais + funding real dos últimos 90 dias).
- **Janela alvo (UTC):** `2024-01-01T00:00:00Z` a `2026-12-25T00:00:00Z` (~1.089 dias ≈ 3 anos multi-regime: bull, lateralidade e bear).
- **Novo split cronológico 60% / 20% / 20%:**
  - **Treino (60%):** `2024-01-01` → `~2025-10-15`
  - **Validação (20%):** `~2025-10-15` → `~2026-05-21`
  - **Novo Holdout Final Selado (20%):** `~2026-05-21` → `2026-12-25` (**100% em 2026**, `untouched=True`, contendo integralmente os últimos 90 dias com funding real da Bitget!).

## 3. Filtro de Regime Macro e Critérios Mais Rígidos
- **Filtro causal de regime macro 4H (`4H_EMA200_CAUSAL`):**
  - `LONG` permitido apenas quando o último candle `4H` **fechado** (`close_ts <= ltf.close_ts`) fechou acima da `EMA(200)` do `4H`.
  - `SHORT` permitido apenas quando o último candle `4H` **fechado** fechou abaixo da `EMA(200)` do `4H`.
- **Amostragem mínima elevada na calibração:** `min_trades_calibration = 60` (dobro do Lote 1, reduzindo ruído estatístico em ~2,4 anos de calibração).
- **Duas fases:** Fase A em `research_unconstrained` (US\$ 10.000 fictícios) → Top 10 elegível re-executado na Fase B em `reference_baseline` (~US\$ 20, 10x, máx. 2 posições).

## 4. Execução Segura no GitHub Actions
- Workflow [`.github/workflows/empirical_batch_2.yml`](../.github/workflows/empirical_batch_2.yml):
  - `mode=probe_only`: sonda leve (~20s) para confirmar empiricamente a retenção real da API pública da Bitget em `2024-01-01`.
  - `mode=full_batch`: disparo **estritamente manual (`workflow_dispatch`)**, somente após aprovação explícita do usuário.
