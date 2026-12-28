# Plano Experimental — Lote Empírico 9 (Novos Candidatos `SHORT | 2H` Inéditos em 50 Moedas)

> **Status:** Aguardando aprovação antes de implementar pipeline e disparar run no GitHub Actions. **Nenhum run longo foi disparado.**

## 1. Objetivo e Regras Invioláveis
Descobrir novos candidatos **`SHORT | 2H`** inéditos entre os templates restantes do catálogo (sem repetir L4, L6, L7 ou L8), visando ampliar o repertório validado de `SHORT | 2H` com parâmetros 100% congelados (zero recalibração por moeda).

**Regras invioláveis:**
- `LIVE_TRADING_ENABLED = False` (somente endpoints públicos read-only da Bitget, zero API keys).
- Isolamento absoluto do `bitget-ai-trader`.
- Sem alterações nos 5 workflows de paper trading (`paper_c43_short_2h_scanner.yml`, `paper_c09_short_2h_scanner.yml`, `paper_s43_short_2h_scanner.yml`, `paper_combined_1c_1o_2h_scanner.yml`, `paper_s60_short_2h_scanner.yml`) nem nas branches `paper-state/*`.
- Zero look-ahead: sinais no fechamento da barra `2H` `i` executam somente a partir da barra `i+1`; `2H` é agregado deterministicamente de `1H` fechado em UTC; filtro causal **`4H_EMA200_CAUSAL`** e braço MTF (`S68`) usam exclusivamente candles `4H` já fechados.
- Desempate causal de carteira congelado em **`tie_breaker = "volume_24h"`**.

---

## 2. Desenho Experimental
- **Universo:** as mesmas **50 moedas elegíveis** de `reports/lote_empirico_4_probe/eligible_universe_18m.csv` (18 meses).
- **Janela UTC:** `2025-07-01T00:00:00Z` → `2026-12-25T00:00:00Z` (`542` dias ≈ `13.007` barras `1H` / `6.503` barras `2H`).
- **Timeframe principal:** **`2H`** (agregado de `1H` fechado em UTC).
- **Filtro macro:** `4H_EMA200_CAUSAL`.
- **Risco e Custos congelados:** `ATR 2.0x / TP 2.0R`, Taker/Taker (`0,06%` + `0,06%` + `3 bps`/perna) e reporte de estresse adverso de funding (`0,01%` e `0,03%/8h`).
- **Perfis avaliados na calibração (80%):** `research_unconstrained` (agregado 50 moedas) + scanner multi-ativo (`reference_20_5x` e `reference_50_5x`, máx. 2 posições simultâneas, `tie_breaker = "volume_24h"`).

---

## 3. Split Cronológico 60% / 20% / 20% (Holdout 100% Selado)
| Fatia | Proporção | Barras `1H` / `2H` | Início UTC | Fim UTC | Status no Run Inicial |
|---|---:|---:|---|---|---|
| **Treino** | 60% | `7.804` / `3.901` | `2025-07-01T00:00Z` | `~2026-05-22T04:00Z` | Aberto |
| **Validação** | 20% | `2.601` / `1.301` | `~2026-05-22T04:00Z` | `~2026-09-07T14:00Z` | Aberto |
| **Holdout Final Selado** | 20% | `2.602` / `1.301` | `~2026-09-07T14:00Z` | `2026-12-25T00:00Z` | **100% SELADO (`untouched=True`, `unlock_count=0`)** |

---

## 4. Auditoria de Cobertura do Catálogo (122 Templates)
- **Já executados nas 50 moedas (L4 + L6 + L7 + L8):** `43` templates únicos (`24` `S*` + `19` `C*`).
- **Ainda inéditos nas 50 moedas:** `79` templates (`47` `S*` + `32` `C*`).
- **Zero sobreposição:** nenhum dos 12 templates abaixo foi testado em L4, L6, L7 ou L8.

---

## 5. Lote Enxuto Proposto: 12 Novos Templates `SHORT | 2H` (`ATR 2.0x / TP 2.0R`)

### Bloco A — Indicadores / Médias / Pullback / MTF (6 templates `SHORT`)
| # | Arm ID | Template | Família | Evidência Phase A (`1H`/`2H`, lado `SHORT`: L1 / L2 / L3) |
|---:|---|---|---|---|
| 1 | `S39_SHORT_ATR2R` | `S39` (MACD cruzamento linha zero) | Momentum / MACD | Baixa correlação com Candles; L2 `-0.011R`, L3 `29k` trades. |
| 2 | `S14_SHORT_ATR2R` | `S14` (`EMA 7 / EMA 200`) | Médias (rápido vs longo) | Forte em BTC: L1 **`+0.120R` (`PF 1.418`)**, L2 **`+0.060R` (`PF 1.127`)**. |
| 3 | `S23_SHORT_ATR2R` | `S23` (`SMA 20 / SMA 100`) | Médias | Top-2 `S*` restante em L3 (`PF 0.981`), positivo em L2 (`+0.013R`, `PF 1.106`). |
| 4 | `S32_SHORT_ATR2R` | `S32` (Triple SMA `20/50/200`) | Médias alinhadas | **#1 `S*` restante em L3 (`-0.015R`)**, L2 `+0.010R`, alta amostra (`50.9k` trades L3). |
| 5 | `S34_SHORT_ATR2R` | `S34` (Pullback EMA 20 / EMA 200) | Pullback em tendência | Entradas em repique contra tendência de baixa (`180k` trades L3). |
| 6 | `S68_SHORT_ATR2R` | `S68` (MTF `4H` EMA 20/50 + `2H`) | Multi-timeframe | Alinhamento causal `4H`/`2H`, **0 reqs extras** (reusa `4H` já coletado). |

### Bloco B — Candles / Price Action Inéditos (6 templates `SHORT`)
| # | Arm ID | Template | Família | Evidência Phase A (`1H`/`2H`, lado `SHORT`: L1 / L2 / L3) |
|---:|---|---|---|---|
| 7 | `C35_SHORT_2R` | `C35` (Three Black Crows) | Candles / PA | **#1 `C*` restante em L3:** **`+0.078R` (`PF 1.404`)**, L2 `+0.013R` (`PF 1.030`). |
| 8 | `C29_SHORT_2R` | `C29` (Bearish Railroad Tracks) | Candles / PA | **#2 `C*` restante em L3:** **`+0.054R` (`PF 1.102`)**, L2 `PF 1.099`. |
| 9 | `C17_SHORT_2R` | `C17` (Dark Cloud Cover) | Candles / PA | **#3 `C*` restante em L3:** `+0.020R` (`PF 1.029`, `10.3k` trades). |
| 10 | `C19_SHORT_2R` | `C19` (Tweezer Top) | Candles / PA | **#4 `C*` restante em L3:** `+0.019R` (`PF 1.024`, `24.0k` trades). |
| 11 | `C02_SHORT_2R` | `C02` (Shooting Star) | Candles / PA | **#5 `C*` restante em L3:** `+0.014R` (`PF 1.017`, `16.6k` trades). |
| 12 | `C31_SHORT_2R` | `C31` (Bearish Kicker) | Candles / PA | **#6 `C*` restante em L3:** `+0.013R` (`PF 1.027`), espelho `SHORT` do `C30`. |

*Reservas imediatas:* `S49_SHORT_ATR2R`, `S55_SHORT_ATR2R`, `S70_SHORT_ATR2R`, `C25_SHORT_2R`, `C39_SHORT_2R`.

---

## 6. Estimativa de Chunks e Tempo em 5 Shards Paralelos (GitHub Actions)
Base empírica direta do **Lote 8** (Run `52137925302`, `50` moedas × `12` braços × `2H`):
- **Contabilidade planejada:** `50 moedas × 12 braços × 1 TF (2H) = 600` execuções (`120` por shard).
- **Coleta pública Bitget (`1H` + `4H` + funding, `page_limit=200`):** `~8.500` reqs totais (**0 reqs extras**; `S68` reusa `4H`).
- **5 shards × 10 moedas + agregador/carteira (`reference_20_5x` e `reference_50_5x`):**
  - Shards 0–4: **~11–13 min**
  - Job agregador + scanner multi-ativo: **~2 min**
  - **Wall-clock total estimado:** **~13–15 minutos**.
