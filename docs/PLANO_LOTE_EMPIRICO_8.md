# Plano Experimental — Lote Empírico 8 (Novos Candidatos `SHORT | 2H` Complementares em 50 Moedas)

> **Status:** Aguardando aprovação antes de implementar pipeline e disparar run no GitHub Actions. **Nenhum run longo foi disparado.**

## 1. Objetivo e Regras Invioláveis
Descobrir novos candidatos **`SHORT | 2H`** complementares aos 3 braços já ativos em paper trading (`C43_SHORT_2R`, `C09_SHORT_2R` e `S43_SHORT_ATR2R`), priorizando **osciladores, indicadores e MTF** para diversificar a vaga `"OSCILLATOR"` da carteira `COMBINED_1C_1O_SHORT_2R`, além de **4 padrões de candles inéditos** nas 50 moedas, com parâmetros 100% congelados (zero recalibração por moeda).

**Regras invioláveis:**
- `LIVE_TRADING_ENABLED = False` (somente endpoints públicos read-only da Bitget, zero API keys).
- Isolamento absoluto do `bitget-ai-trader`.
- Sem alterações nos 4 workflows de paper trading (`paper_c43_short_2h_scanner.yml`, `paper_c09_short_2h_scanner.yml`, `paper_s43_short_2h_scanner.yml`, `paper_combined_1c_1o_2h_scanner.yml`) nem nas branches `paper-state/*`.
- Zero look-ahead: sinais no fechamento da barra `2H` `i` executam somente a partir da barra `i+1`; `2H` é agregado deterministicamente de `1H` fechado em UTC; filtro causal **`4H_EMA200_CAUSAL`** e braço MTF (`S67`) usam exclusivamente candles `4H` já fechados.
- Desempate causal de carteira congelado em **`tie_breaker = "volume_24h"`**.

---

## 2. Desenho Experimental
- **Universo:** as mesmas **50 moedas elegíveis** de `reports/lote_empirico_4_probe/eligible_universe_18m.csv` (18 meses).
- **Janela UTC:** `2025-07-01T00:00:00Z` → `2026-12-25T00:00:00Z` (`542` dias ≈ `13.007` barras `1H` / `6.503` barras `2H`).
- **Timeframe principal:** **`2H`** (agregado de `1H` fechado em UTC).
- **Filtro macro:** `4H_EMA200_CAUSAL`.
- **Risco e Custos congelados:** `ATR 2.0x / TP 2.0R`, Taker/Taker (`0,06%` + `0,06%` + `3 bps`/perna) e reporte de estresse adverso de funding (`0,01%` e `0,03%/8h`).
- **Perfis avaliados na calibração (80%):** `research_unconstrained` (agregado 50 moedas) + scanner multi-ativo (`reference_20_5x` e `reference_50_5x`, máx. 2 posições simultâneas, `tie_breaker = "volume_24h"`), além de teste de substituição/adição na vaga `"OSCILLATOR"` do `COMBINED 1C+1O`.

---

## 3. Split Cronológico 60% / 20% / 20% (Holdout 100% Selado)
| Fatia | Proporção | Barras `1H` / `2H` | Início UTC | Fim UTC | Status no Run Inicial |
|---|---:|---:|---|---|---|
| **Treino** | 60% | `7.804` / `3.901` | `2025-07-01T00:00Z` | `~2026-05-22T04:00Z` | Aberto |
| **Validação** | 20% | `2.601` / `1.301` | `~2026-05-22T04:00Z` | `~2026-09-07T13:00Z` | Aberto |
| **Holdout Final Selado** | 20% | `2.602` / `1.301` | `~2026-09-07T13:00Z` | `2026-12-25T00:00Z` | **100% SELADO (`untouched=True`, `unlock_count=0`)** |

---

## 4. Auditoria de Cobertura do Catálogo (122 Templates)
- **Já executados nas 50 moedas (L4 + L6 + L7):** `31` templates únicos (`16` `S*` + `15` `C*`).
- **Ainda inéditos nas 50 moedas:** `91` templates (`55` `S*` + `36` `C*`).
- **Zero sobreposição:** nenhum dos 12 templates abaixo foi testado em L4, L6 ou L7.

---

## 5. Lote Enxuto Proposto: 12 Novos Templates `SHORT | 2H` (`ATR 2.0x / TP 2.0R`)

### Bloco A — Osciladores / Indicadores / MTF (8 templates `SHORT`, foco na vaga `OSCILLATOR`)
| # | Arm ID | Template | Família | Evidência Phase A (`1H`/`2H`, lado `SHORT`: L1 / L2 / L3) |
|---:|---|---|---|---|
| 1 | `S60_SHORT_ATR2R` | `S60` (Ichimoku `9/26/52/26`) | Tendência / Nuvem | **Único `S*` inédito positivo nos 3 lotes:** L1 `+0.035R` (`PF 1.135`), L2 `+0.043R` (`PF 1.072`), L3 `+0.011R` (`PF 1.018`). |
| 2 | `S40_SHORT_ATR2R` | `S40` (MACD + Vol > SMA20) | Momentum / Volume | Top-3 `S*` em L3 (`-0.018R`, `29k` trades), filtro de volume causal para evitar sinais secos. |
| 3 | `S48_SHORT_ATR2R` | `S48` (CCI 20) | Oscilador | Oscilador puro de reversão/momentum, descorrelacionado de `S43` (RSI+EMA200) e de Candles. |
| 4 | `S52_SHORT_ATR2R` | `S52` (Bollinger `20, 2.0σ`) | Bandas / Volatilidade | Variante Bollinger complementar à `S53` (que passou no Lote 6), L2 `PF 0.960`, L3 `41k` trades. |
| 5 | `S54_SHORT_ATR2R` | `S54` (Keltner Channel `20, 1.5×ATR`) | Bandas ATR | Canal baseado em ATR, complementa Bollinger (`S53`) e RSI (`S43`). |
| 6 | `S67_SHORT_ATR2R` | `S67` (HTF `4H` EMA200 + LTF `2H`) | Multi-timeframe | Alinhamento causal `4H`/`2H`, **0 reqs extras** (reusa `4H` já coletado). |
| 7 | `S41_SHORT_ATR2R` | `S41` (MACD/Momentum breakdown) | Oscilador / Momentum | Baixa correlação com Candles; complementa o bloco de osciladores. |
| 8 | `S26_SHORT_ATR2R` | `S26` (`EMA 20 / SMA 50`) | Médias mistas | Positivo em L1 (`PF 1.008`) e L2 (`+0.028R`, `PF 1.043`), boa amostra em altcoins (`19k` trades L3). |

### Bloco B — Candles / Price Action Inéditos (4 templates `SHORT`)
| # | Arm ID | Template | Família | Evidência Phase A (`1H`/`2H`, lado `SHORT`: L1 / L2 / L3) |
|---:|---|---|---|---|
| 9 | `C37_SHORT_2R` | `C37` (Three Inside Down) | Candles / PA | **Positivo nos 3 lotes:** L1 `+0.041R` (`PF 1.151`), L2 `+0.084R` (`PF 1.139`), L3 `+0.016R` (`PF 1.036`). |
| 10 | `C41_SHORT_2R` | `C41` (Falling Three Methods) | Candles / PA | **Positivo nos 3 lotes:** L1 `+0.218R`, L2 `+0.437R` (`PF 1.419`), L3 `+0.020R` (`PF 1.096`). Espelho `SHORT` do `C40`. |
| 11 | `C11_SHORT_2R` | `C11` (Bearish Pin Bar) | Candles / PA | Alta frequência (`32.8k` trades L3), L3 `+0.022R` (`PF 1.027`) e L2 `+0.063R` (`PF 1.099`). |
| 12 | `C15_SHORT_2R` | `C15` (Bearish Harami) | Candles / PA | L3 `+0.041R` (`PF 1.073`) e L2 `+0.007R` (`PF 1.085`). |

*Reservas imediatas:* `S39_SHORT_ATR2R`, `S49_SHORT_ATR2R`, `S68_SHORT_ATR2R`, `C35_SHORT_2R`, `C29_SHORT_2R`.

---

## 6. Estimativa de Chunks e Tempo em 5 Shards Paralelos (GitHub Actions)
- **Contabilidade planejada:** `50 moedas × 12 braços × 1 TF (2H) = 600` execuções (`120` por shard — **metade** da carga de backtest do Lote 6 `1.300` e Lote 7 `1.200`).
- **Coleta pública Bitget (`1H` + `4H` + funding, `page_limit=200`):** `~8.500` reqs totais (**0 reqs extras**; `S67` reusa `4H`).
- **5 shards × 10 moedas + agregador/carteira (`volume_24h`):**
  - Shards 0–4: **~11–13 min** (dominado por I/O/rate-limit da API pública).
  - Job agregador + scanner multi-ativo (`reference_20_5x` e `reference_50_5x`): **~2 min**.
  - **Wall-clock total estimado:** **~13–15 minutos**.
