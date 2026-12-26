# Plano Experimental — Lote Empírico 4 (Generalização no Universo Inteiro USDT-FUTURES)

## 1. Funil Real da Sonda Completa (Run `51939798124`, `2026-12-26T11:16Z`)
- **Passo 0 — Contratos USDT-FUTURES na API Bitget:** `927`
- **Passo 1 — Contratos ativos (`normal/listed`):** `927` (`0` inativos)
- **Passo 2 — Perpétuos cripto limpos:** `904` (removidos: `22` stablecoins/FX/commodities/ações + `1` duplicata de escala `1000X`)
- **Passo 3 — Volume 24h >= US\$ 1M:** `95` (removidos: `809` com liquidez < US\$ 1M em sábado pós-Natal)
- **Passo 4 — `effective_min_notional <= US\$ 5,00`:** `89` (removidos: `6`)
- **Passo 5 — Histórico real verificado em `1H`:**
  - **Universo 18m+ (`2025-07-01` → `2026-12-25`):** **`50` moedas elegíveis** (`eligible_universe_18m.csv`)
  - **Universo 12m+ (`2026-01-01` → `2026-12-25`):** **`62` moedas elegíveis** (`eligible_universe_12m.csv`, removidos `27` com < 12m)

## 2. Desenho Experimental (Regras Fixas Sem Recalibração por Moeda)
- **Timeframes:** `1H` e `2H` (agregado deterministicamente de `1H` fechado em UTC via `aggregate_1h_to_2h`), com filtro causal de regime macro **`4H_EMA200_CAUSAL`**.
- **7 Estratégias Fixas (parâmetros 100% congelados para TODAS as moedas):**
  - `S22` (`LONG_AND_SHORT`, `ATR 2.0x / TP 2.0R`)
  - `C34` (`LONG`, stop nativo / `TP 2.0R`)
  - `S59` (`LONG_AND_SHORT`, `ATR 2.0x / TP 2.0R`)
  - `S36` (`LONG_AND_SHORT`, `STRUCTURAL / TP 2.0R`)
  - `S04` (`SHORT`, `STRUCTURAL / TP 2.0R`)
  - `C43` (`SHORT`, stop nativo / `TP 2.0R`)
  - `C47` (`SHORT`, stop nativo / `TP 2.0R`)
- **Novo split cronológico 60% / 20% / 20%:**
  - Na opção **50 moedas × 18 meses (`2025-07-01` → `2026-12-25`)**: Calibração (80%) = `2025-07-01` → `~2026-09-07` (~14,4 meses); **Novo Holdout Selado (20%)** = `~2026-09-07` → `2026-12-25` (~3,6 meses, contendo praticamente 100% de funding real da Bitget!).
  - Holdout final permanece **100% SELADO (`untouched=True`, `unlock_count=0`)** nesta primeira rodada de avaliação na calibração.
- **Métricas Obrigatórias:**
  1. **Agregado do mercado inteiro por estratégia/TF:** total de trades, retorno líquido médio/mediano, **`% de moedas positivas`**, PF agregado, separação `LONG` vs `SHORT`, métricas após fees, slippage e estresse de funding (`0,01%` e `0,03%/8h`).
  2. **Simulação de Carteira Real (Scanner de Mercado Inteiro):** percorre cronologicamente os sinais causais das 50 (ou 62) moedas em paralelo nos perfis **`reference_20_5x` (US\$ 20, 5x)** e **`reference_50_5x` (US\$ 50, 5x)** com **máximo de 2 posições simultâneas na carteira inteira**, dimensionamento pela distância do stop e registro exato de rejeições (`BELOW_MIN_QTY`, `BELOW_MIN_NOTIONAL`, `MAX_POSITIONS_REACHED`, `STOP_BEYOND_LIQUIDATION`).

## 3. Estimativa de Chunks e Tempo em Matriz Paralela (GitHub Actions)
- **Opção 1 (Recomendada — 50 moedas, 18 meses `2025-07-01` → `2026-12-25`):**
  - `170` reqs/ativo (`1H` + `4H` + funding 90d) → `8.500` reqs totais.
  - **5 shards paralelos de 10 moedas + 1 job agregador/carteira:** **~12–15 minutos** no total!
- **Opção 2 (62 moedas, 12 meses `2026-01-01` → `2026-12-25`):**
  - `116` reqs/ativo → `7.192` reqs totais.
  - **5 shards paralelos + 1 job agregador/carteira:** **~10–12 minutos** no total!
