# Plano do Lote Empírico 5 — Impacto de Execução Maker vs Taker em Timeframes Menores (5m, 15m e 30m)

## 1. Objetivo e Hipótese Central
Nos Lotes 1–4, todas as simulações usaram execução **Taker/Taker** (`0,06%` entrada + `0,06%` saída = `0,12%` round-trip + slippage/spread de `3 bps` por perna ≈ `0,18%` de custo total por trade). Em timeframes menores (`5m`, `15m` e `30m`), onde o ATR por candle é pequeno (`0,3%–1,2%`), esse custo destrói boa parte da expectativa matemática.

O **Lote Empírico 5** isola e mede exatamente o impacto de migrar para execução **Maker** nos **mesmos sinais e parâmetros congelados**, além de buscar **estratégias LONG complementares** ao `C43_SHORT_2R | 2H` (que já está ativo em paper trading).

**Regras invioláveis:**
- `LIVE_TRADING_ENABLED = False` (somente endpoints públicos read-only, zero API keys).
- Isolamento absoluto no repositório `Rogerio355/bitget-ai-trader-lab` (sem tocar no workflow `paper_c43_short_2h_scanner.yml` nem na branch `paper-state/c43-short-2h`).
- Zero look-ahead: sinais no fechamento da barra `i` executam somente a partir da barra `i+1`; filtro causal `4H_EMA200_CAUSAL` usa apenas candles `4H` já fechados.
- Novo split cronológico **60% treino / 20% validação / 20% holdout final 100% SELADO** (`holdout_is_untouched == True`, `holdout_unlock_count == 0`).

---

## 2. Universo Sugerido (Moedas Mais Líquidas de `eligible_universe_18m.csv`)
Selecionadas por maior volume real 24h em USDT (onde ordens limit/maker têm livro mais profundo e preenchimento mais realista), todas com `effective_min_notional_usdt <= US$ 5,00`, `maker_fee = 0,02%` e `taker_fee = 0,06%`:

### Núcleo Top 12 (recomendado para 6 shards × 2 moedas)
| # | Símbolo | Volume 24h (US$) | Min Notional (US$) | Min Qty | Maker / Taker |
|---:|---|---:|---:|---:|---|
| 1 | `BTCUSDT` | 2.292.641.801 | 5,00 | 0.0001 | 0,02% / 0,06% |
| 2 | `XRPUSDT` | 67.126.212 | 5,00 | 1.0 | 0,02% / 0,06% |
| 3 | `CATIUSDT` | 41.635.262 | 5,00 | 1.0 | 0,02% / 0,06% |
| 4 | `SKYAIUSDT` | 23.151.610 | 5,00 | 1.0 | 0,02% / 0,06% |
| 5 | `MOVEUSDT` | 22.778.237 | 5,00 | 1.0 | 0,02% / 0,06% |
| 6 | `HYPEUSDT` | 22.764.595 | 5,00 | 0.01 | 0,02% / 0,06% |
| 7 | `NEARUSDT` | 16.854.739 | 5,00 | 1.0 | 0,02% / 0,06% |
| 8 | `HOMEUSDT` | 16.823.052 | 5,00 | 1.0 | 0,02% / 0,06% |
| 9 | `PEPEUSDT` | 13.068.301 | 5,00 | 1000.0 | 0,02% / 0,06% |
| 10 | `DOGEUSDT` | 13.003.339 | 5,00 | 1.0 | 0,02% / 0,06% |
| 11 | `ENAUSDT` | 11.681.671 | 5,00 | 1.0 | 0,02% / 0,06% |
| 12 | `INITUSDT` | 9.290.773 | 5,00 | 1.0 | 0,02% / 0,06% |

### Extensão opcional para Top 15 (5 shards × 3 moedas — inclui destaques do Lote 3)
| # | Símbolo | Volume 24h (US$) | Min Notional (US$) | Min Qty | Maker / Taker |
|---:|---|---:|---:|---:|---|
| 13 | `STRKUSDT` | 8.536.973 | 5,00 | 0.1 | 0,02% / 0,06% |
| 14 | `WLDUSDT` | 8.346.797 | 5,00 | 1.0 | 0,02% / 0,06% |
| 15 | `SUIUSDT` | 8.201.747 | 5,00 | 0.1 | 0,02% / 0,06% |

---

## 3. Estratégias Candidatas Fixas (Zero Recalibração por Moeda)
6 templates fixos com separação explícita **LONG vs SHORT** (8 braços direcionais: 4 LONG + 4 SHORT), todos com filtro causal `4H_EMA200_CAUSAL`:

| Arm ID | Template | Lado | Stop / Alvo | Motivação |
|---|---|---|---|---|
| `C43_SHORT_2R` | `C43` | `SHORT` | ATR 2.0x / TP 2.0R | Campeã do Holdout 2026 (Lote 4); testa portabilidade para 5m/15m/30m |
| `C34_LONG_2R` | `C34` | `LONG` | ATR 2.0x / TP 2.0R | Positiva no Holdout 2026 em SUI 15m (Lote 3); candidata LONG complementar |
| `C24_LONG_2R` | `C24` | `LONG` | Stop abaixo da mínima / TP 2.0R | Padrão de 2 candles da especificação; busca edge LONG em LTF |
| `C25_SHORT_2R` | `C25` | `SHORT` | Stop acima da máxima / TP 2.0R | Espelho exato de C24 para comparação simétrica LONG vs SHORT |
| `S22_LONG_ATR2R` | `S22` | `LONG` | ATR 2.0x / TP 2.0R | Sobrevivente do Lote 2 (perna LONG isolada) |
| `S22_SHORT_ATR2R` | `S22` | `SHORT` | ATR 2.0x / TP 2.0R | Sobrevivente do Lote 2 (perna SHORT isolada) |
| `S59_LONG_ATR2R` | `S59` | `LONG` | ATR 2.0x / TP 2.0R | Alta frequência em LTF (perna LONG isolada) |
| `S59_SHORT_ATR2R` | `S59` | `SHORT` | ATR 2.0x / TP 2.0R | Alta frequência em LTF (perna SHORT isolada) |

---

## 4. Comparação Controlada de Execução (Maker vs Taker)
Sobre exatamente os **mesmos sinais**, testamos 3 modos de execução:

| Modo | Taxa Entrada | Taxa Saída (TP / Stop) | Slippage + Spread | Realismo / Limitação Explícita |
|---|---:|---:|---|---|
| `taker_taker` | `0,06%` | `0,06%` / `0,06%` | `3 bps` entrada + `3 bps` saída | Baseline conservador (ordens a mercado) |
| `maker_taker` | `0,02%` | `0,06%` / `0,06%` | `0 bps` entrada / `3 bps` saída | Entrada limit passiva + saída a mercado/stop |
| `maker_maker` | `0,02%` | `0,02%` (TP) / `0,06%` (Stop)* | `0 bps` entrada / `0 bps` TP (`3 bps` Stop) | Limite superior realista (stop-loss continua taker na prática; também reportamos versão pura `0,02%/0,02%` como teto teórico) |

> **Nota de transparência (risco de preenchimento maker):** Backtests OHLCV não simulam fila do livro de ofertas (*queue position*). Ordens limit/maker podem sofrer preenchimento parcial ou não serem executadas em rompimentos rápidos (*adverse selection*). Por isso, os resultados `maker_taker` e `maker_maker` representam o **potencial máximo de economia de taxa** e precisarão de validação posterior em paper trading com livro/ticker observado.

---

## 5. Perfis de Carteira e Scanner Multi-Ativo
- **Agregado do universo (`research_unconstrained`):** US$ 10.000 fictícios para medir `% moedas positivas`, PF agregado, expectativa em R e separação LONG vs SHORT.
- **Carteira multi-ativo (`tie_breaker = "volume_24h"` causal, máx. 2 posições simultâneas):**
  - `reference_20_5x` (US$ 20, 5x)
  - `reference_50_5x` (US$ 50, 5x)
- Estresse conservador de funding (`0,01%` e `0,03%/8h`) reportado em todos os modos.

---

## 6. Estimativa Exata de Chunks e Tempo no GitHub Actions
Parâmetros da API pública da Bitget: `page_limit = 200` candles/request, intervalo `0,12s` (~`0,35s/request` com latência). Cada moeda coleta `market + mark` em `5m`, `15m`, `30m` e `market` em `4H`.

| Opção | Janela UTC (Calibração 80% / Holdout 20% Selado) | Barras por Moeda (`5m / 15m / 30m`) | Requests / Moeda | Top 12 (6 shards × 2) | Top 15 (5 shards × 3) |
|---|---|---|---:|---:|---:|
| **Opção 1 (Rápida — 6 meses)** | `2026-06-25` a `2026-12-25` (146d cal / 37d holdout) | `52.704 / 17.568 / 8.784` | ~799 | **~15 min** | **~22 min** |
| **Opção 2 (Completa — 12 meses, Recomendada)** | `2025-12-25` a `2026-12-25` (292d cal / 73d holdout) | `105.120 / 35.040 / 17.520` | ~1.593 | **~28 min** | **~40 min** |

- **Contabilidade exata por execução:** `8 braços × 3 TFs × 3 modos = 72 configs/moeda` → `864` execuções (Top 12) ou `1.080` execuções (Top 15), com `planned == executed + failed + discarded`.
- **Recomendação:** **Top 12 × Opção 1 (6 meses, ~15 min)** para diagnóstico rápido e econômico de cota com 52 mil candles 5m por moeda, **OU** **Top 15 × Opção 1 (6 meses, ~22 min)** se quiser incluir `STRK`, `WLD` e `SUI` na mesma rodada.
