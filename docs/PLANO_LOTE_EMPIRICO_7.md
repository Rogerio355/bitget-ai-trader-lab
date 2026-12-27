# Plano Experimental — Lote Empírico 7 (Busca Focada de Templates `LONG` Complementares em 50 Moedas)

> **Status:** Aguardando aprovação antes de implementar pipeline e disparar run no GitHub Actions. **Nenhum run longo foi disparado.**

## 1. Objetivo e Regras Invioláveis
Buscar estratégias **`LONG` complementares** aos 3 scanners **`SHORT`** já ativos em paper trading read-only (`C43_SHORT_2R | 2H`, `C09_SHORT_2R | 2H` e `S43_SHORT_ATR2R | 2H`), avaliando **12 novos templates inéditos no universo de 50 moedas** (`eligible_universe_18m.csv`) exclusivamente no lado **`LONG`**, com parâmetros 100% congelados (zero recalibração por moeda).

**Regras invioláveis:**
- `LIVE_TRADING_ENABLED = False` (somente endpoints públicos read-only da Bitget, zero API keys).
- Isolamento absoluto do `bitget-ai-trader`.
- Sem alterações nos 3 workflows de paper trading (`paper_c43_short_2h_scanner.yml`, `paper_c09_short_2h_scanner.yml`, `paper_s43_short_2h_scanner.yml`) nem nas branches `paper-state/*`.
- Zero look-ahead: sinais no fechamento da barra `i` executam somente a partir da barra `i+1`; `2H` é agregado deterministicamente de `1H` fechado em UTC; filtro causal **`4H_EMA200_CAUSAL`** e braço MTF (`S71`) usam exclusivamente candles `4H` já fechados.
- Desempate causal de carteira congelado em **`tie_breaker = "volume_24h"`**.

---

## 2. Desenho Experimental (Idêntico aos Lotes 4 e 6)
- **Universo:** as mesmas **50 moedas elegíveis** de `reports/lote_empirico_4_probe/eligible_universe_18m.csv` (18 meses).
- **Janela UTC:** `2025-07-01T00:00:00Z` → `2026-12-25T00:00:00Z` (`542` dias ≈ `13.007` barras `1H` / `6.503` barras `2H`).
- **Timeframes:** `1H` e `2H` (agregado de `1H` fechado em UTC).
- **Filtro macro:** `4H_EMA200_CAUSAL`.
- **Risco e Custos congelados:** `ATR 2.0x / TP 2.0R`, Taker/Taker (`0,06%` + `0,06%` + `3 bps`/perna) e reporte de estresse adverso de funding (`0,01%` e `0,03%/8h`).
- **Perfis avaliados:** `research_unconstrained` (agregado 50 moedas) + scanner multi-ativo (`reference_20_5x` e `reference_50_5x`, máx. 2 posições simultâneas, `tie_breaker = "volume_24h"`).

---

## 3. Novo Split Cronológico 60% / 20% / 20% (Holdout 100% Selado)
| Fatia | Proporção | Barras `1H` / `2H` | Início UTC | Fim UTC | Status no Run Inicial |
|---|---:|---:|---|---|---|
| **Treino** | 60% | `7.804` / `3.901` | `2025-07-01T00:00Z` | `~2026-05-22T04:00Z` | Aberto |
| **Validação** | 20% | `2.601` / `1.301` | `~2026-05-22T04:00Z` | `~2026-09-07T13:00Z` | Aberto |
| **Holdout Final Selado** | 20% | `2.602` / `1.301` | `~2026-09-07T13:00Z` | `2026-12-25T00:00Z` | **100% SELADO (`untouched=True`, `unlock_count=0`)** |

---

## 4. Auditoria de Cobertura do Catálogo (122 Templates)
- **Já testados no universo de 50 moedas:** `19` IDs únicos (`7` no Lote 4 + `13` no Lote 6 com `C43` em comum).
- **Ainda não testados nas 50 moedas:** `103` IDs únicos — dos quais **`82` possuem braço `LONG`** (`61` `S*` + `21` `C*`; os outros `21` `C*` são exclusivamente `SHORT`).

---

## 5. Lote Enxuto Proposto: 12 Templates Exclusivamente `LONG` (`ATR 2.0x / TP 2.0R`)
Selecionados pelos rankings históricos de **Phase A (`1H`/`2H`, lado `LONG`)** nos Lotes 1 (BTC), 2 (BTC multirregime) e 3 (6 altcoins), priorizando consistência cross-batch e diversidade de famílias:

### Bloco A — Médias / Indicadores / MTF (6 templates `LONG`)
| # | Arm ID | Template | Família | Evidência Phase A (`1H`/`2H`: L1 BTC / L2 BTC-MR / L3 6 Altcoins) |
|---:|---|---|---|---|
| 1 | `S29_LONG_ATR2R` | `S29` (SMA 50 / EMA 200) | Médias mistas | **Único `S*` positivo nos 3 lotes:** L1 `+0.030R` (PF 1.28), L2 `+0.064R` (PF 1.12), L3 **`+0.088R`** (PF 1.33, 9/20). |
| 2 | `S20_LONG_ATR2R` | `S20` (EMA 100 / EMA 200) | Médias | L1 **`+0.436R`** (PF 2.33, 2/3), L2 **`+0.325R`** (PF 1.65, 3/3), L3 PF 1.08 (11/20). |
| 3 | `S17_LONG_ATR2R` | `S17` (EMA 20 / EMA 200) | Médias | Positivo em L1 (`+0.002R`, PF 1.05) e L2 (`+0.027R`, PF 1.07), L3 PF 1.06 (11/20). Maior frequência entre cruzamentos com EMA200. |
| 4 | `S28_LONG_ATR2R` | `S28` (EMA 50 / SMA 200) | Médias mistas | Positivo em L1 (`+0.014R`, PF 1.10) e L2 (`+0.116R`, PF 1.23, 2/3). |
| 5 | `S71_LONG_ATR2R` | `S71` (HTF Supertrend + LTF RSI) | Multi-timeframe | Melhor MTF restante: L2 **`+0.057R`** (PF 1.06, 3/3), alta amostra (`~317–474` trades). Reusa `4H` já coletado (**0 reqs extras**). |
| 6 | `S45_LONG_ATR2R` | `S45` (Divergência RSI) | RSI | Representa família RSI/reversão causal: L2 `+0.038R` (PF 1.06), baixa correlação com cruzamentos de médias. |

### Bloco B — Candles / Price Action (6 templates `LONG`)
| # | Arm ID | Template | Família | Evidência Phase A (`1H`/`2H`: L1 BTC / L2 BTC-MR / L3 6 Altcoins) |
|---:|---|---|---|---|
| 7 | `C40_LONG_2R` | `C40` (Rising Three Methods) | Candles / PA | **+ em L1 e L2:** L1 **`+0.184R`** (PF 1.31, 3/3), L2 **`+0.249R`** (PF 1.60, 2/3), L3 PF 1.04. |
| 8 | `C28_LONG_2R` | `C28` (Bullish Railroad Tracks) | Candles / PA | **+ em L1 e L2:** L1 **`+0.123R`** (PF 1.25, 2/3), L2 `+0.088R` (PF 1.14, 2/3). |
| 9 | `C30_LONG_2R` | `C30` (Bullish Kicker adaptado) | Candles / PA | L2 **`+0.160R`** (PF 1.29, 2/3), L1 PF 1.01, L3 PF 1.10 (9/20). |
| 10 | `C20_LONG_2R` | `C20` (Inside Bar breakout LONG) | Candles / PA | Espelho `LONG` do `C21_SHORT_2R`: L2 `+0.004R`, altíssima frequência (`~188–725` trades) para testar na carteira 2-slot. |
| 11 | `C22_LONG_2R` | `C22` (Outside Bar bullish reversal) | Candles / PA | Melhor `E[R]` entre `C* LONG` em altcoins L3: **`+0.013R`** (PF 1.15, 9/20). |
| 12 | `C05_LONG_2R` | `C05` (Dragonfly Doji) | Candles / PA | Melhor `%` de pares positivos em L3: **10/20 = 50%** (`+0.007R`, PF 1.10). |

*Reservas imediatas:* `S25_LONG_ATR2R`, `S67_LONG_ATR2R`, `S70_LONG_ATR2R`, `C03_LONG_2R`, `C24_LONG_2R`.

---

## 6. Estimativa de Chunks e Tempo em 5 Shards Paralelos (GitHub Actions)
Base empírica real do **Lote 6** (Run `52017406386`, `50` moedas × `13` braços × `1H/2H`):
- Coleta pública Bitget (`1H` + `4H` + funding, `page_limit=200`): `~8.500` reqs totais (**0 reqs extras**; `S71` reusa o `4H` já coletado).
- Contabilidade planejada: `50 moedas × 12 braços × 2 TFs = 1.200` execuções (`240` por shard).
- **5 shards × 10 moedas + agregador/carteira (`volume_24h`):**
  - Shards 0–4: **~13–15 min** (dominado por I/O/rate-limit da API pública).
  - Job agregador + scanner multi-ativo (`20/50 USDT 5x`): **~2–3 min**.
  - **Wall-clock total estimado:** **~16–18 minutos**.
