# Plano Experimental — Lote Empírico 12 (Varredura LTF `15m` e `30m` — Catálogo Completo 122 Templates)

> **Status:** Aguardando aprovação antes de implementar pipeline e disparar run longo no GitHub Actions. **Nenhum run longo foi disparado.**

## 1. Objetivo e Regras Invioláveis
Executar uma varredura sistemática e causal em timeframes menores (**`15m` e `30m`**) cobrindo os **122 templates do catálogo** (`S01–S71` + `C01–C51`), com separação explícita **`LONG` vs `SHORT`**, comparando execução **`taker_taker` vs `maker_taker` realista** (stop-loss sempre taker) e os **2 melhores modos de saída do Lote 11** além do baseline `2.0R`, usando **`5m` apenas como controle de ruído × custo**.

**Regras invioláveis:**
- `LIVE_TRADING_ENABLED = False` (somente endpoints públicos read-only da Bitget, zero API keys).
- Isolamento absoluto do `bitget-ai-trader`.
- **Zero alterações** nos 6 workflows de paper trading (`C43` min `05`, `C09` min `10`, `S43` min `15`, `COMBINED 1C+1O` min `20`, `S60` min `25`, `S32` min `30`), no `paper_unified_dashboard.yml` (`45 */6 * * *`) nem nas branches `paper-state/*`.
- Zero look-ahead: sinais fechados na barra `i` executam apenas em `i+1`; filtro causal **`4H_EMA200_CAUSAL`** e templates MTF (`S67–S71`) usam exclusivamente candles `4H` já fechados.
- Desempate causal de carteira: **`tie_breaker = "volume_24h"`**.
- **Holdout final 100% SELADO** (`untouched=True`, `unlock_count=0`) na etapa de varredura.

---

## 2. Cobertura Integral do Catálogo (122 Templates × 2 Lados = 244 Braços Direcionais)
Distribuição exata lida de `DEFAULT_CATALOG_PATH`:

| Grupo / Família | Quantidade | Exemplos / Escopo |
|---|---:|---|
| **Candles / Price Action** (`C01–C51`) | `51` | Single TF (`STOP_ENTRY`, stop explícito do padrão) |
| **Médias** (simples, compostas, mistas, pullback, osc., romp.) | `36` | `S01–S37` (`EMA`/`SMA`, alinhamentos, pullbacks) |
| **Osciladores & Momentum** (Osciladores, RSI, MACD, Momentum) | `13` | `S38–S50` (RSI, Stoch, CCI, MACD, ROC) |
| **Tendência & Rompimento** (Tendência, Rompimento) | `6` | Ichimoku, Supertrend, Donchian, ADX |
| **Bandas & Volatilidade** | `5` | Bollinger, Keltner, ATR squeeze |
| **Volume** (volume, fluxo, preço, romp.) | `4` | OBV, MFI, VWAP/vol breakout |
| **Multi-timeframe (MTF)** (`S67–S71`) | `5` | Alinhamento causal `4H` + `15m`/`30m` |
| **Outras / Transição** (`S*` total = `71`, `C*` total = `51`) | `2` | Completam `117` Single TF + `5` MTF = **`122`** |

- **Lados avaliados:** **`LONG`** (`122` braços) e **`SHORT`** (`122` braços) **totalmente separados** (zero mistura `LONG_AND_SHORT` no ranking).

---

## 3. Timeframes, Execução e Modos de Saída
- **Timeframes principais:** **`15m`** e **`30m`**.
- **Controle de ruído × custo:** **`5m`** executado apenas sobre um **subconjunto de controle de 12 braços representativos** (2 por família principal: Candles, Médias, Osciladores, Tendência, Volatilidade, MTF), para medir a degradação de taxa/slippage vs ruído sem inflar o custo computacional.
- **Execução comparada (mesmos sinais de entrada):**
  - `taker_taker`: `0,06%` entrada / `0,06%` saída + `3 bps`/perna.
  - `maker_taker` realista: `0,02%` entrada (`0 bps` slip) / **`0,06%` + `3 bps` em TODAS as saídas** (stop-loss, trailing, BE, liquidação, saída e TP sempre taker).
- **Modos de saída (3 braços selecionados a partir do Lote 11):**
  1. `fixed_2_0r` (baseline de controle)
  2. `fixed_3_5r` (alvo estendido — melhor ganho geral em `C43`, `S32`, `S43` e `S17` no Lote 11)
  3. `hybrid_p50_2_0r_be_trail` (parcial 50% em `2.0R` + BE + trailing ATR `2.0x` — melhor relação retorno/DD em `C09` e `S60` no Lote 11)
  *(Saída `signal_exit_time_stop` foi descartada após perder em 6/6 no agregado `2H` do Lote 11.)*

---

## 4. Universo e Janelas Multi-Regime (Holdout 100% Selado)
- **Universo recomendado (viável e representativo):** **20 moedas líquidas** (as 12 do Lote 5 + 8 altcoins mais líquidas de `eligible_universe_18m.csv` com `min_notional <= US$ 5,00`), reduzindo risco de viés de `BTC`/top-3 sem explodir a paginação `15m`/`5m`.
- **Janelas multi-regime (12 meses, UTC):** `2025-12-25` → `2026-12-25` (`365` dias; warmup `4H` de `45` dias antes de `2025-12-25` para `4H_EMA200_CAUSAL`):
  - **Sub-regime A (cal. inicial):** `2025-12-25..2026-04-30` (consolidação / correção Q1)
  - **Sub-regime B (cal. intermediária):** `2026-05-01..2026-08-31` (tendência / volatilidade de altcoins)
  - **Sub-regime C (cal. recente):** `2026-09-01..2026-10-12` (transição antes do corte)
  - **Split cronológico 60% / 20% / 20%:** `60%` treino (`~219` dias), `20%` validação (`~73` dias), **`20%` holdout final (`~73` dias, `~2026-10-13..2026-12-25`) 100% SELADO (`untouched=True`, `unlock_count=0`).**
- **Critério de robustez multi-regime:** um candidato só sobe para a Etapa 2 (carteira multi-ativo + WF/MC) se tiver **expectativa positiva em ≥ 2 dos 3 sub-regimes**, `≥ 55%` das moedas positivas, `PF >= 1.10` em `maker_taker` e **amostra mínima `>= 200` trades agregados** (ou `>= 100` por lado na carteira).

---

## 5. Estratégia em 2 Fases (Evitar Explosão Computacional)
Rodar `244 braços × 2 TFs × 3 saídas × 2 execuções × 20 moedas` em `SimulatedExecutionEngine` de uma vez geraria `~58.560` simulações pesadas. Para manter previsibilidade e baixo custo no GitHub Actions:

### Fase 1 — Triagem Rápida Vetorizada/Causal (Catálogo Completo 122 × 2 = 244 braços)
- **Execução:** `research_unconstrained` (`taker_taker` + repricing exato `maker_taker`), **3 saídas** (`fixed_2_0r`, `fixed_3_5r`, `hybrid_p50_2_0r_be_trail`) nos **2 TFs (`15m` e `30m`)** + **`5m` controle (12 braços)**.
- **Dica técnica obrigatória:** evitar o loop $O(N \cdot M)$ de `orders` em `SimulatedExecutionEngine` usando o **motor causal leve** (`armed_orders` ativos + `open_positions` ativas, mesmo critério stop-first/liquidação do Lote 11 — **8× mais rápido** em `C*`).
- **Sharding no GitHub Actions:** **10 shards × 2 moedas** + **1 job agregador**.
  - `15m` (`35.040` barras/moeda): `~176` reqs/moeda (market+mark).
  - `30m` (`17.520` barras/moeda): `~88` reqs/moeda (market+mark).
  - `5m` controle (`105.120` barras/moeda, só nas 12 moedas/braços de controle ou 10 moedas): `~526` reqs/moeda (**limitado aos 12 braços**).
  - `4H` warmup (`~2.460` barras/moeda): `~13` reqs/moeda.
  - **Volume total de API pública por shard (2 moedas):** `~1.600` reqs → **~3,5–5 min** de coleta com `0.12s`/req.
  - **Simulação causal leve por shard (2 moedas × 244 braços × 2 TFs × 3 saídas = `2.928` runs/shard):** **~8–12 min** com 2–4 cores do runner Ubuntu.
  - **Wall-clock estimado Fase 1 (10 shards paralelos + agregador):** **`~15–20 minutos`**!
- **Contabilidade exata esperada:**
  - `15m + 30m`: `20 × 244 × 2 × 3 = 29.280` execuções (repricing `maker_taker` deriva `58.560` linhas).
  - `5m` controle: `20 × 12 × 1 × 3 = 720` execuções (`1.440` linhas com `maker_taker`).
  - **Total planejado:** **`30.000` execuções base** (`60.000` linhas `taker_taker` + `maker_taker`; `planned == executed + failed + discarded`).

### Fase 2 — Carteira Multi-Ativo + WF/MC (Top 10–15 Finalistas da Fase 1)
- Reaproveita os artefatos de cache da Fase 1 (**zero re-coleta** na Bitget!).
- Avalia os finalistas aprovados (`LONG` e `SHORT`) em **`reference_50_5x` e `reference_20_5x`** (`2 slots`, `5x`, `tie_breaker="volume_24h"`, `taker_taker` e `maker_taker`).
- Walk-forward causal (`4 folds`), sensibilidade de parâmetros vizinhos, Monte Carlo (`1.000 sims`, DD `p50`/`p95`) e estresse de funding (`0,01%` e `0,03%/8h`).
- **Tempo estimado Fase 2:** **`~3–5 minutos`**.
- **Holdout final:** continua **SELADO** até aprovação explícita do usuário para abertura única (`unlock_holdout_for_final_test()`).

---

## 6. Resumo de Chunks / Tempo / Aprovações Necessárias
| Etapa | Shards | Moedas | Braços | Coleta API | Simulação | Wall-clock Est. |
|---|---:|---:|---:|---:|---:|---:|
| **Fase 1 (15m/30m + 5m ctl)** | 10 × 2 | 20 | 244 (15m/30m) + 12 (5m) | ~4–5 min | ~9–13 min | **~15–20 min** |
| **Fase 2 (carteira + WF/MC)** | 1 (cache) | 20 | Top 10–15 | 0 min | ~3–5 min | **~3–5 min** |

### Pontos para Aprovação Antes do Disparo
1. **Universo:** confirmar **20 moedas líquidas** (12 do Lote 5 + 8 top altcoins) × **12 meses** (`2025-12-25..2026-12-25`). *(Alternativa mais curta: 12 moedas do Lote 5 em ~10–12 min; alternativa maior: 50 moedas em ~40–50 min com 10 shards × 5 moedas.)*
2. **Saídas:** confirmar os **3 braços** (`fixed_2_0r`, `fixed_3_5r`, `hybrid_p50_2_0r_be_trail`).
3. **Controle `5m`:** confirmar os **12 braços representativos** apenas para medir ruído × custo.
4. **Motor:** confirmar uso do motor causal leve (mesmas regras stop-first/liquidação/`maker_taker` do Lote 11) na Fase 1 para fechar a varredura de 122 templates em ~15–20 min.
