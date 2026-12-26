# Plano Enxuto — Lote Empírico 3 (Altcoins Voláteis, 15m/30m/1H/2H e Comparativo de Stops)

## 1. Universo Selecionado Objetivamente (Sonda Real `51891459843`)
- **Critérios:** contratos USDT-FUTURES ativos na Bitget (927 total), excluindo BTC/ETH/SOL e stablecoins; volume 24h entre US\$ 5M e US\$ 500M; `effective_min_notional <= US$ 10` (todos com `US$ 5,00`); histórico completo >= 24 meses (`FULL_24M_PLUS`, desde `2025-01-01`); ordenados por volatilidade real 30d (`ATR14% 1D`).
- **10 Altcoins Selecionadas:** `STRKUSDT`, `ONDOUSDT`, `NEARUSDT`, `ENAUSDT`, `WLDUSDT`, `CATIUSDT`, `SUPERUSDT`, `TAOUSDT`, `PEPEUSDT`, `SUIUSDT`.
- **Transparência sobre Survivorship Bias:** entre os top 30 voláteis líquidos, 6 ativos tinham < 12 meses de histórico (listagens recentes, excluídos) e ativos deslistados em 2025–2026 não constam na API pública atual.

## 2. Janela, Timeframes e Holdout Selado
- **Janela (24 meses):** `2025-01-01T00:00:00Z` → `2026-12-25T00:00:00Z` (723 dias).
- **Split cronológico 60% / 20% / 20%:**
  - **Calibração (80%):** `2025-01-01` → `~2026-08-02` (~19,2 meses).
  - **Novo Holdout Final Selado (20%):** `~2026-08-02` → `2026-12-25` (~4,8 meses finais de 2026, `untouched=True`, `unlock_count=0`, contendo os 90 dias de funding real).
- **Timeframes:** `15m`, `30m`, `1H` e **`2H` (agregado deterministicamente de `1H` fechado em UTC via `aggregate_1h_to_2h`)**, com filtro causal de regime macro `4H_EMA200_CAUSAL` quando aplicável.

## 3. Comparativo Controlado de Stops (Sem Produto Cartesiano)
- **Fase A (`research_unconstrained`, US\$ 10.000):** triagem baseline (`ATR 2.0x / TP 2.0R`, `4H_EMA200_CAUSAL`, `min_trades = 50`) nos 4 timeframes.
- **Fase B (Top 15 elegível da Fase A):** comparativo controlado de stops mantendo dimensionamento pela distância do stop em **US\$ 20 (5x)** e **US\$ 50 (5x)**:
  1. `ATR 1.5x` com alvos `1.5R` e `2.0R`
  2. `ATR 2.0x` com alvos `1.5R` e `2.0R`
  3. `ATR 2.5x` com alvo `2.0R`
  4. `Stop Estrutural` (`mode="structural"`) com alvos `1.5R` e `2.0R`
  - Medindo exatamente: `BELOW_MIN_QTY`, `BELOW_MIN_NOTIONAL`, `STOP_BEYOND_LIQUIDATION`, trades executados, retorno líquido após fees/slippage/estresse de funding e Max Drawdown.

## 4. Estimativa de Chunks e Tempo no GitHub Actions
- **Por ativo (24 meses, market + mark):** `15m` (696 chunks) + `30m` (348) + `1H` (174, gera `2H` sem HTTP extra) + `4H` (44) = **`1.262` chunks/ativo** (`12.620` chunks para 10 ativos).
- **Estratégia recomendada:** matriz paralela (`strategy.matrix`) com **1 job por ativo (ou 5 jobs de 2 ativos)** no GitHub Actions:
  - **Com 10 ativos em paralelo (15m + 30m + 1H + 2H):** ~7–8 min de coleta/job + ~18–25 min de simulação/job = **~25–35 min de tempo de parede**!
  - **Alternativa ainda mais enxuta (30m + 1H + 2H primeiro, sem 15m):** apenas `566` chunks/ativo → **~10–15 min de tempo de parede** em paralelo.
