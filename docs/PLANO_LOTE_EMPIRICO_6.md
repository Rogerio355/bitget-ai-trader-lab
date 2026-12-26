# Plano Experimental — Lote Empírico 6 (Opção B: 12 Novos Templates no Universo de 50 Moedas)

> **Status:** Aguardando aprovação antes de implementar pipeline e disparar run no GitHub Actions. **Nenhum run longo foi disparado.**

## 1. Objetivo e Regras Invioláveis
Testar **12 novos templates do catálogo ainda nunca avaliados no universo de 50 moedas** (`eligible_universe_18m.csv`), mantendo regras e parâmetros **100% congelados** (zero recalibração por moeda), com separação explícita **LONG vs SHORT** e foco especial em identificar **candidatos LONG complementares ao `C43_SHORT_2R | 2H`** (em paper trading read-only).

**Regras invioláveis:**
- `LIVE_TRADING_ENABLED = False` (somente endpoints públicos read-only da Bitget, zero API keys).
- Isolamento absoluto do repositório `bitget-ai-trader` (toda a execução ocorre em `Rogerio355/bitget-ai-trader-lab`).
- Sem alterações no workflow `paper_c43_short_2h_scanner.yml` nem na branch `paper-state/c43-short-2h`.
- Zero look-ahead: sinais no fechamento da barra `i` executam somente a partir da barra `i+1`; `2H` é agregado deterministicamente de `1H` fechado em UTC; filtro causal **`4H_EMA200_CAUSAL`** e braço MTF (`S69`) usam exclusivamente candles `4H` já fechados (`align_htf_to_ltf`).
- Desempate causal de carteira congelado em **`tie_breaker = "volume_24h"`** (decidido na Etapa A do Lote 4).

---

## 2. Desenho Experimental (Mesmo Universo do Lote 4)
- **Universo:** as mesmas **50 moedas elegíveis** de `reports/lote_empirico_4_probe/eligible_universe_18m.csv` (18 meses).
- **Janela UTC:** `2025-07-01T00:00:00Z` → `2026-12-25T00:00:00Z` (`542` dias ≈ `13.007–13.008` barras `1H` / `6.503–6.504` barras `2H`).
- **Timeframes:** `1H` e `2H` (agregado de `1H` fechado em UTC).
- **Filtro macro:** `4H_EMA200_CAUSAL` (idêntico ao Lote 4).
- **Modelo de execução e custos:** baseline conservador Taker/Taker (`0,06%` entrada + `0,06%` saída + `3 bps` slippage por perna) com reporte de estresse adverso de funding (`0,01%` e `0,03%/8h`).
- **Risco/Saída congelados:** `ATR 2.0x / TP 2.0R` (padrão comparável ao `C43_SHORT_2R` e `C34_LONG_2R`).
- **Perfis de carteira (Scanner multi-ativo, máx. 2 posições simultâneas, `tie_breaker = "volume_24h"`):**
  - `research_unconstrained` (US\$ 10.000 fictícios — métrica agregada e `% de moedas positivas`).
  - `reference_20_5x` (US\$ 20, 5x).
  - `reference_50_5x` (US\$ 50, 5x).

---

## 3. Novo Split Cronológico 60% / 20% / 20% (Holdout 100% Selado)
Referência para o universo de 18 meses (`2025-07-01T00:00:00Z` → `2026-12-25T00:00:00Z`, ~`13.007` barras `1H` / `6.503` barras `2H` no Lote 4):

| Fatia | Proporção | Barras `1H` / `2H` | Início UTC | Fim UTC | Status no Run Inicial |
|---|---:|---:|---|---|---|
| **Treino / In-Sample** | 60% | `7.804` / `3.901` | `2025-07-01T00:00Z` | `~2026-05-22T04:00Z` | Aberto (diagnóstico) |
| **Validação (Calibração OOS)** | 20% | `2.601` / `1.301` | `~2026-05-22T04:00Z` | `~2026-09-07T13:00Z` | Aberto (ranqueamento/triagem) |
| **Holdout Final Selado** | 20% | `2.602` / `1.301` | `~2026-09-07T13:00Z` | `2026-12-25T00:00Z` | **100% SELADO (`untouched=True`, `unlock_count=0`)** |

> **Nota de transparência metodológica:** embora este seja o *primeiro teste* dos 12 novos templates nesse holdout (`unlock_count = 0` por template), o intervalo de calendário `~2026-09-07` → `2026-12-25` coincide com a janela já aberta uma vez para `C43_SHORT_2R | 2H` e `C34_LONG_2R | 1H` no Lote 4 (PR #18). Portanto, após o eventual desbloqueio único futuro para finalistas do Lote 6, qualquer estratégia aprovada também precisará de validação **forward em paper trading** antes de qualquer promoção.

---

## 4. Auditoria de Cobertura do Catálogo (122 Templates)

### Já testados no universo de 50 moedas (Lote 4): **7 / 122**
- **S-templates (4):** `S04` (SHORT), `S22` (L&S), `S36` (L&S), `S59` (L&S).
- **C-templates (3):** `C34` (LONG), `C43` (SHORT*), `C47` (SHORT).

> *Nota:* `C43` (NR7 breakout) é bidirecional no catálogo, mas no Lote 4 apenas a perna `SHORT` (`C43_SHORT_2R`) foi avaliada nas 50 moedas (e `S22`, `S36`, `S59` foram avaliados apenas como `LONG_AND_SHORT` combinados). Os 12 slots abaixo são reservados exclusivamente a **IDs estritamente inéditos nas 50 moedas**; `C43_LONG_2R` fica registrado como braço opcional de controle caso desejado.

### Ainda NÃO testados no universo de 50 moedas: **115 / 122**
*(Todos os 115 já possuem geradores causais implementados em `src/bitget_lab/strategies/signals.py` e `src/bitget_lab/candles/`.)*

- **Bandas (3):** `S51` (Bollinger reversão, L/S), `S52` (Bollinger rompimento, L/S), `S54` (Keltner Channel, L/S)
- **Candles / Price Action (48):** `C01` (Hammer, L), `C02` (Shooting Star, S), `C03` (Inverted Hammer, L), `C04` (Hanging Man, S), `C05` (Dragonfly Doji, L), `C06` (Gravestone Doji, S), `C07` (Long-legged Doji, L/S), `C08` (Bullish Marubozu, L), `C09` (Bearish Marubozu, S), `C10` (Bullish Pin Bar, L), `C11` (Bearish Pin Bar, S), `C12` (Bullish Engulfing, L), `C13` (Bearish Engulfing, S), `C14` (Bullish Harami, L), `C15` (Bearish Harami, S), `C16` (Piercing Line, L), `C17` (Dark Cloud Cover, S), `C18` (Tweezer Bottom, L), `C19` (Tweezer Top, S), `C20` (Inside Bar breakout LONG, L), `C21` (Inside Bar breakout SHORT, S), `C22` (Outside Bar bullish reversal, L), `C23` (Outside Bar bearish reversal, S), `C24` (Defesa mínima candle vendedor, L), `C25` (Defesa máxima candle comprador, S), `C26` (Bullish Two-Bar Reversal, L), `C27` (Bearish Two-Bar Reversal, S), `C28` (Bullish Railroad Tracks, L), `C29` (Bearish Railroad Tracks, S), `C30` (Bullish Kicker adaptado, L), `C31` (Bearish Kicker adaptado, S), `C32` (Morning Star, L), `C33` (Evening Star, S), `C35` (Three Black Crows, S), `C36` (Three Inside Up, L), `C37` (Three Inside Down, S), `C38` (Three Outside Up, L), `C39` (Three Outside Down, S), `C40` (Rising Three Methods, L), `C41` (Falling Three Methods, S), `C42` (NR4 breakout, L/S), `C44` (Fakey bullish, L), `C45` (Fakey bearish, S), `C46` (Bullish SFP, L), `C48` (Wyckoff Spring, L), `C49` (Wyckoff Upthrust, S), `C50` (Bull Flag breakout, L), `C51` (Bear Flag breakdown, S)
- **MACD (3):** `S38` (MACD 12/26/9, L/S), `S39` (MACD × linha zero, L/S), `S40` (MACD Histograma, L/S)
- **MACD/RSI (1):** `S41` (MACD + RSI, L/S)
- **Momentum (1):** `S50` (ROC, L/S)
- **Multi-timeframe (5):** `S67` (HTF EMA200 + LTF EMA7/20, L/S), `S68` (HTF EMA20/50 + LTF pullback, L/S), `S69` (HTF MACD + LTF gatilho, L/S), `S70` (HTF ADX regime + LTF estratégia, L/S), `S71` (HTF Supertrend + LTF RSI, L/S)
- **Médias (24):** `S01`–`S03`, `S05`–`S21`, `S23`–`S25`, `S66` (todos L/S)
- **Médias compostas (4):** `S30`–`S33` (todos L/S)
- **Médias mistas (4):** `S26`–`S29` (todos L/S)
- **Médias/pullback (2):** `S34`, `S35` (todos L/S)
- **Médias/romp. (1):** `S37` (L/S)
- **Osciladores (4):** `S46` (Estocástico, L/S), `S47` (Stochastic RSI, L/S), `S48` (CCI, L/S), `S49` (Williams %R, L/S)
- **RSI (4):** `S42` (RSI reversão 30/70, L/S), `S43` (RSI pullback de tendência, L/S), `S44` (RSI cruzamento 50, L/S), `S45` (Divergência RSI, L/S)
- **Rompimento (2):** `S55` (Donchian 20, L/S), `S56` (Turtle Trading, L/S)
- **Tendência (3):** `S58` (ADX + DI, L/S), `S60` (Ichimoku, L/S), `S61` (Parabolic SAR, L/S)
- **Volatilidade (2):** `S53` (Bollinger Squeeze + Keltner, L/S), `S57` (ATR compressão/expansão, L/S)
- **Volume (1):** `S62` (OBV + média, L/S)
- **Volume/fluxo (1):** `S63` (MFI, L/S)
- **Volume/preço (1):** `S64` (VWAP móvel, L/S)
- **Volume/romp. (1):** `S65` (Volume spike + rompimento, L/S)

---

## 5. Lote Enxuto Proposto: 12 Novos Templates (6 LONG + 6 SHORT)
Seleção guiada exclusivamente pelos resultados de **calibração Phase A** em `1H`/`2H` dos Lotes 1 (BTC), 2 (BTC multirregime) e 3 (6 altcoins), priorizando **diversidade de famílias**, **consistência cross-batch** e **candidatos LONG complementares ao `C43_SHORT_2R | 2H`**.

### Bloco A — Médias / Indicadores / Volatilidade / Rompimento / Volume / MTF (6 templates: 3 LONG + 3 SHORT)
| # | Arm ID | Template | Família | Lado | Stop / Alvo | Evidência Phase A (1H/2H: L1 BTC / L2 BTC-MR / L3 6 Altcoins) |
|---:|---|---|---|---|---|---|
| 1 | `S19_LONG_ATR2R` | `S19` (EMA 50 / EMA 200) | Médias | `LONG` | ATR 2.0x / TP 2.0R | **Positivo nos 3 lotes:** L1 `+0.032R` (PF 1.06), L2 `+0.079R` (PF 1.12), L3 `+0.008R` (PF 1.07, 12/20). Tendência lenta seletiva complementar ao `C43_SHORT_2R`. |
| 2 | `S56_LONG_ATR2R` | `S56` (Turtle Trading) | Rompimento | `LONG` | ATR 2.0x / TP 2.0R | L1 `-0.001R` (PF 0.99, ~207 tr), L3 **`+0.001R`** (PF 0.99, 10/20, ~127 tr). Alta amostra estatística na família Rompimento. |
| 3 | `S69_LONG_ATR2R` | `S69` (HTF MACD + LTF gatilho) | Multi-timeframe | `LONG` | ATR 2.0x / TP 2.0R | Melhor MTF: L2 **`+0.134R`** (PF 1.24, 3/3), L3 `+0.001R` (PF 1.01, 9/20, ~81 tr). Reusa candles `4H` já coletados (**0 reqs extras**). |
| 4 | `S43_SHORT_ATR2R` | `S43` (RSI pullback de tendência) | RSI | `SHORT` | ATR 2.0x / TP 2.0R | **Positivo nos 3 lotes:** L1 `+0.039R` (PF 1.10), L2 `+0.046R` (PF 1.08), L3 **`+0.105R`** (PF 1.24, 13/20 = 65%). Melhor `S*` SHORT em altcoins. |
| 5 | `S53_SHORT_ATR2R` | `S53` (Bollinger Squeeze + Keltner) | Volatilidade | `SHORT` | ATR 2.0x / TP 2.0R | **Positivo nos 3 lotes:** L1 `+0.043R` (PF 1.05), L2 `+0.034R` (PF 1.03), L3 **`+0.073R`** (PF 1.12, 13/20 = 65%, ~143 tr). Captura compressão/expansão baixista. |
| 6 | `S65_SHORT_ATR2R` | `S65` (Volume spike + rompimento) | Volume/romp. | `SHORT` | ATR 2.0x / TP 2.0R | **Positivo nos 3 lotes:** L1 `+0.029R` (PF 1.02), L2 **`+0.080R`** (PF 1.12, 3/3), L3 `+0.013R` (PF 1.00, 12/20 = 60%, ~228 tr). Representa família Volume. |

### Bloco B — Candles / Price Action (6 templates: 3 LONG + 3 SHORT)
| # | Arm ID | Template | Família | Lado | Stop / Alvo | Evidência Phase A (1H/2H: L1 BTC / L2 BTC-MR / L3 6 Altcoins) |
|---:|---|---|---|---|---|---|
| 7 | `C08_LONG_2R` | `C08` (Bullish Marubozu) | Candles / PA | `LONG` | ATR 2.0x / TP 2.0R | **Maior consistência LONG em L3:** L2 `+0.035R` (PF 1.03, 3/3), L3 **`+0.041R`** (PF 1.06, **14/20 = 70%**, ~124 tr). |
| 8 | `C50_LONG_2R` | `C50` (Bull Flag breakout) | Candles / PA | `LONG` | ATR 2.0x / TP 2.0R | L1 **`+0.105R`** (PF 1.18, 3/3), L3 **`+0.030R`** (PF 1.13, 12/20 = 60%). Padrão clássico de continuação compradora. |
| 9 | `C46_LONG_2R` | `C46` (Bullish SFP) | Candles / PA | `LONG` | ATR 2.0x / TP 2.0R | L1 **`+0.063R`** (PF 1.09, 2/3), L2 `+0.030R` (PF 1.04, 2/3), L3 `-0.028R` (PF 0.96, ~97 tr). Varredura de liquidez estrutural complementar a `C08`/`C50`. |
| 10 | `C21_SHORT_2R` | `C21` (Inside Bar breakout SHORT) | Candles / PA | `SHORT` | ATR 2.0x / TP 2.0R | **#1 consistência SHORT em L3:** **`+0.137R`** (PF 1.24, **19/20 = 95%**, ~480 tr). Altíssimo poder estatístico. |
| 11 | `C42_SHORT_2R` | `C42` (NR4 breakout) | Candles / PA | `SHORT` | ATR 2.0x / TP 2.0R | **Primo direto do campeão `C43` (NR7):** L3 **`+0.117R`** (PF 1.19, **18/20 = 90%**, ~724 tr). Testa se compressão mais curta (4 barras) generaliza. |
| 12 | `C09_SHORT_2R` | `C09` (Bearish Marubozu) | Candles / PA | `SHORT` | ATR 2.0x / TP 2.0R | Par simétrico de `C08`: L2 `+0.026R` (PF 1.03, 2/3), L3 **`+0.123R`** (PF 1.19, **16/20 = 80%**, ~309 tr). |

### Reservas imediatas (caso prefira substituir algum slot antes de disparar)
- **LONG:** `C30` (Bullish Kicker adaptado — L2 `+0.160R`, L3 PF 1.10), `C28` (Bullish Railroad Tracks — L1 `+0.123R`, L2 `+0.088R`), `S20` (EMA 100/200 — L1 `+0.436R`, L2 `+0.325R`, baixa frequência).
- **SHORT:** `C29` (Bearish Railroad Tracks — positivo nos 3 lotes: L1 `+0.075R`, L2 `+0.050R`, L3 `+0.120R`), `S28` (EMA 50/SMA 200 — positivo nos 3 lotes), `S17` (EMA 20/200 — L2 `+0.107R`, L3 `+0.095R`).

> **Nota técnica de implementação:** `S69` exige passar `htf_bars` (candles `4H` já fechados coletados para o filtro macro) para `generate_strategy_signals(..., htf_bars=macro_4h)` — zero chamadas adicionais à API da Bitget.

---

## 6. Estimativa de Chunks e Tempo em Shards Paralelos (GitHub Actions)
Base empírica real do **Lote 4** (Run `51941860430`, `50` moedas × `18m` × `7` estratégias × `1H/2H`):
- Coleta pública Bitget (`1H` + `4H` + funding 90d, `page_limit=200`): `~170 reqs/moeda` → `~8.500 reqs` totais (**0 reqs extras** no Lote 6!).
- Tempos reais medidos no Lote 4:
  - Shards 0–4 (10 moedas cada): **`9m56s` a `12m19s`** (dominado pelo tempo de I/O/rate-limit da API pública).
  - Job agregador + scanner multi-ativo: **`1m28s`**.
  - Wall-clock total do Lote 4: **`14m00s`**.

Projeção para o **Lote 6** (`50` moedas × `12` braços × `2` TFs = **`1.200` execuções planejadas**, `+71%` de CPU sobre as `700` do Lote 4, mas mesmos `~8.500` requests de API):

| Configuração de Shards | Moedas / Shard | Configs / Shard | Total Execuções | Tempo Estimado (Wall-Clock) | Trade-off |
|---|---:|---:|---:|---:|---|
| **5 shards × 10 moedas + agregador (Recomendado)** | 10 | 240 | `1.200` | **~14–16 min** | Conservador contra rate-limit HTTP 429 da Bitget (mesma taxa validada no Lote 4). |
| **10 shards × 5 moedas + agregador** | 5 | 120 | `1.200` | **~8–10 min** | Mais rápido, porém dobra conexões simultâneas à API pública da Bitget. |

### Contabilidade obrigatória do Lote 6
- `50 moedas × 12 braços × 2 TFs = 1.200` execuções com `planned == executed + failed + discarded`.
- Artefatos planejados (em `reports/lote_empirico_6/`): `manifest.json`, `accounting.csv`, `chronological_split.csv`, `data_quality_report.{csv,json}`, `market_wide_summary.{csv,json}`, `market_wide_side_breakdown.csv`, `per_symbol_results.csv`, `portfolio_scanner_simulation.{csv,json}`.

---

## 7. Próximo Passo (Após Sua Aprovação)
1. Implementar `src/bitget_lab/research/batch6_new_templates.py` (reaproveitando o motor e scanner do Lote 4 com suporte a `htf_bars` para `S69`), `scripts/run_batch6_new_templates.py`, testes unitários (`tests/test_batch6_new_templates.py`) e workflow `.github/workflows/empirical_batch_6.yml`.
2. Disparar o run somente após validação local de `ruff` + `pytest` e confirmação do número de shards (`5` ou `10`) e da lista final de templates.
