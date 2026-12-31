# Lote Empírico 21 — Varredura Sistemática EXCLUSIVA de `SHORT` em `1H` e `4H`

- **Fonte de dados:** `batch13-shard-0..4 (Run 52400568469)` — **zero chamadas à API Bitget**.
- **Travas:** `LIVE_TRADING_ENABLED = False`, zero API keys, nenhum holdout novo.
- **Cobertura:** `1H` (20/17 moedas, `122` templates) · `4H` (20/17 moedas, `117` não-MTF; puladas: `S67`, `S68`, `S69`, `S70`, `S71`).
- **Disponibilidade 2024 (`HYPEUSDT`):** bars_1h=304, bars_4h_agg=75, macro_4h_warmup=76, evaluated=True (curta demais para warmup EMA200 4H).
- **Fase 1:** `2868` configs (`78978` linhas por moeda/TF).
- **Sobreviventes do gate (`net > 0`, `n >= 30`, `>= 55%` moedas pos. em W1 e W2):** **`267` em `taker_taker`** · `452` em `maker_taker`.
- **Alerta W2_2024 (peso 65% W2 / 35% W1):** como W1 (2025-2026) foi mais vendedora, o ranking prioriza sobrevivência e expectativa na janela oposta `W2_2024_BULL_MIX`.
- **Fase 2 (carteira 2 slots, 5x, `volume_24h`, prioridade TT):** `12` candidatos únicos, `96` sims, `0` liquidações.

## 1. Sobreviventes Fase 1 — `taker_taker` (Top 15, peso W2 65% / W1 35%)

| TF | Estrat. | Saída | Filtro | E[R] W2×65% | W1 tr | W1 %pos | W1 PF | W1 E[R] | W1 St03 | W2 tr | W2 %pos | W2 PF | W2 E[R] | W2 St03 |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `4H` | `S19` | `fixed_2_0r` | `4H_EMA200_CAUSAL` | +0.4351 | 153 | 55.0% | 1.1988 | +0.1263 | +701.2 | 59 | 64.71% | 2.2824 | +0.6014 | +3214.7 |
| `4H` | `S19` | `fixed_2_0r` | `LOCAL_EMA100_CAUSAL` | +0.4224 | 152 | 60.0% | 1.2116 | +0.1339 | +804.6 | 58 | 64.71% | 2.2109 | +0.5777 | +3019.9 |
| `4H` | `S59` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | +0.3821 | 395 | 90.0% | 1.4537 | +0.3268 | +7473.6 | 144 | 70.59% | 1.5896 | +0.4118 | +4384.9 |
| `4H` | `S59` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | +0.3644 | 362 | 85.0% | 1.5303 | +0.3758 | +8812.4 | 117 | 64.71% | 1.504 | +0.3583 | +2913.6 |
| `1H` | `S60` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | +0.3135 | 1412 | 70.0% | 1.1941 | +0.1514 | +12874.8 | 349 | 76.47% | 1.56 | +0.4008 | +11709.3 |
| `4H` | `S08` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | +0.3077 | 484 | 85.0% | 1.4562 | +0.3285 | +9294.9 | 170 | 64.71% | 1.4086 | +0.2965 | +3063.3 |
| `1H` | `S25` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | +0.2941 | 510 | 60.0% | 1.0858 | +0.0687 | +254.4 | 159 | 58.82% | 1.5847 | +0.4155 | +5448.3 |
| `4H` | `S12` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | +0.2687 | 438 | 85.0% | 1.4379 | +0.3165 | +7554.0 | 163 | 64.71% | 1.3291 | +0.2429 | +2156.6 |
| `4H` | `S59` | `fixed_2_0r` | `LOCAL_EMA100_CAUSAL` | +0.2534 | 500 | 80.0% | 1.2973 | +0.1826 | +5490.4 | 173 | 58.82% | 1.5063 | +0.2915 | +3954.4 |
| `1H` | `C35` | `fixed_2_0r` | `LOCAL_EMA100_CAUSAL` | +0.2464 | 388 | 65.0% | 1.2029 | +0.1295 | +3341.9 | 98 | 70.59% | 1.5402 | +0.3093 | +2761.6 |
| `4H` | `C45` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | +0.2434 | 672 | 70.0% | 1.2572 | +0.1963 | +8258.9 | 198 | 64.71% | 1.3618 | +0.2687 | +3774.6 |
| `4H` | `S40` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | +0.2417 | 478 | 80.0% | 1.27 | +0.2024 | +3887.9 | 150 | 58.82% | 1.3585 | +0.2628 | +2555.1 |
| `4H` | `S59` | `fixed_2_0r` | `4H_EMA200_CAUSAL` | +0.2413 | 457 | 65.0% | 1.3137 | +0.1917 | +5507.6 | 139 | 58.82% | 1.4588 | +0.2680 | +2876.3 |
| `1H` | `S60` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | +0.2360 | 1767 | 75.0% | 1.1712 | +0.1341 | +12993.0 | 589 | 76.47% | 1.3933 | +0.2909 | +13627.2 |
| `4H` | `S12` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | +0.2346 | 383 | 80.0% | 1.4281 | +0.3101 | +6555.1 | 129 | 58.82% | 1.2589 | +0.1939 | +985.8 |

## 2. Sobreviventes Fase 1 — `maker_taker` realista (Top 15, peso W2 65% / W1 35%)

| TF | Estrat. | Saída | Filtro | E[R] W2×65% | W1 tr | W1 %pos | W1 PF | W1 E[R] | W1 St03 | W2 tr | W2 %pos | W2 PF | W2 E[R] | W2 St03 |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `4H` | `S19` | `fixed_2_0r` | `4H_EMA200_CAUSAL` | +0.4483 | 153 | 55.0% | 1.225 | +0.1408 | +923.4 | 59 | 64.71% | 2.3233 | +0.6139 | +3288.1 |
| `4H` | `S19` | `fixed_2_0r` | `LOCAL_EMA100_CAUSAL` | +0.4356 | 152 | 60.0% | 1.2381 | +0.1484 | +1025.5 | 58 | 64.71% | 2.2506 | +0.5902 | +3092.1 |
| `4H` | `S59` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | +0.3948 | 395 | 90.0% | 1.4792 | +0.3405 | +8017.0 | 144 | 70.59% | 1.6144 | +0.4241 | +4561.4 |
| `4H` | `S59` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | +0.3774 | 362 | 85.0% | 1.5571 | +0.3896 | +9310.4 | 117 | 64.71% | 1.5279 | +0.3709 | +3060.2 |
| `1H` | `S60` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | +0.3417 | 1412 | 70.0% | 1.2412 | +0.1826 | +17275.4 | 349 | 76.47% | 1.6128 | +0.4274 | +12639.1 |
| `1H` | `S25` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | +0.3230 | 510 | 60.0% | 1.1308 | +0.1015 | +1926.0 | 159 | 58.82% | 1.6378 | +0.4422 | +5873.0 |
| `4H` | `S08` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | +0.3209 | 484 | 90.0% | 1.4819 | +0.3423 | +9961.4 | 170 | 64.71% | 1.4317 | +0.3093 | +3281.6 |
| `1H` | `C06` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | +0.3184 | 804 | 55.0% | 1.1881 | +0.1480 | +9085.9 | 268 | 58.82% | 1.572 | +0.4101 | +10149.2 |
| `1H` | `C06` | `hybrid_p50_2_0r_be_trail` | `LOCAL_EMA100_CAUSAL` | +0.2966 | 817 | 65.0% | 1.1306 | +0.0805 | +4212.8 | 273 | 70.59% | 1.7732 | +0.4129 | +10531.2 |
| `4H` | `S12` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | +0.2819 | 438 | 85.0% | 1.4636 | +0.3305 | +8165.4 | 163 | 64.71% | 1.3508 | +0.2557 | +2365.7 |
| `4H` | `C43` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | +0.2712 | 1618 | 90.0% | 1.3914 | +0.2886 | +37835.7 | 535 | 70.59% | 1.3536 | +0.2619 | +11757.7 |
| `4H` | `C43` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | +0.2709 | 1673 | 90.0% | 1.3904 | +0.2879 | +38970.1 | 528 | 70.59% | 1.3534 | +0.2618 | +11470.9 |
| `1H` | `C06` | `fixed_2_0r` | `LOCAL_EMA100_CAUSAL` | +0.2682 | 821 | 65.0% | 1.1085 | +0.0723 | +4093.1 | 277 | 58.82% | 1.6738 | +0.3737 | +9838.7 |
| `4H` | `C45` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | +0.2678 | 672 | 70.0% | 1.2993 | +0.2227 | +10035.1 | 198 | 64.71% | 1.4022 | +0.2921 | +4238.2 |
| `1H` | `C02` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | +0.2670 | 2379 | 75.0% | 1.1184 | +0.0944 | +13720.0 | 951 | 82.35% | 1.4942 | +0.3599 | +31482.4 |

## 3. Fase 2 — Carteira Multi-Ativo (`reference_50_5x`, `taker_taker`, sem muleta maker)

| TF | Estrat. | Saída | Filtro | W1 tr | W1 Ret% | W1 PF | W1 E[R] | W1 DD% | W1 St03% | W2 tr | W2 Ret% | W2 PF | W2 E[R] | W2 DD% | W2 St03% | Liq |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `4H` | `S19` | `fixed_2_0r` | `4H_EMA200_CAUSAL` | 80 | 45.37% | 1.3885 | 0.2768 | 23.07% | 28.1% | 41 | 41.96% | 1.8593 | 0.4924 | 9.17% | 37.54% | 0 |
| `4H` | `S19` | `fixed_2_0r` | `LOCAL_EMA100_CAUSAL` | 80 | 45.37% | 1.3885 | 0.2768 | 23.07% | 28.1% | 40 | 36.54% | 1.7646 | 0.4569 | 9.2% | 32.26% | 0 |
| `1H` | `S25` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 231 | 57.13% | 1.1276 | 0.1484 | 46.97% | 17.56% | 88 | 82.59% | 1.42 | 0.3885 | 22.37% | 65.01% | 0 |
| `1H` | `C35` | `fixed_2_0r` | `LOCAL_EMA100_CAUSAL` | 205 | 9.45% | 1.0399 | 0.0511 | 43.18% | -5.94% | 70 | 42.1% | 1.473 | 0.2808 | 14.51% | 37.6% | 0 |
| `1H` | `S60` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 383 | 28.3% | 1.0478 | 0.0816 | 54.47% | -14.46% | 136 | 72.98% | 1.3023 | 0.2508 | 25.72% | 53.87% | 0 |
| `4H` | `S59` | `fixed_2_0r` | `LOCAL_EMA100_CAUSAL` | 118 | 109.3% | 1.5188 | 0.3514 | 18.98% | 78.82% | 74 | 17.09% | 1.1727 | 0.1471 | 18.46% | 8.59% | 0 |
| `4H` | `S40` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 88 | 30.8% | 1.2078 | 0.194 | 27.31% | 5.91% | 65 | 13.0% | 1.1236 | 0.1429 | 28.45% | 1.81% | 0 |
| `4H` | `S59` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 49 | 68.48% | 1.8883 | 0.6109 | 15.52% | 49.17% | 51 | 5.99% | 1.0717 | 0.1171 | 19.65% | -3.91% | 0 |
| `4H` | `S12` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | 82 | 22.32% | 1.1761 | 0.174 | 21.89% | -0.92% | 57 | 1.03% | 1.0113 | 0.0785 | 26.31% | -9.95% | 0 |
| `4H` | `S59` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | 59 | 61.54% | 1.5972 | 0.482 | 19.7% | 37.09% | 53 | 0.24% | 1.0027 | 0.0768 | 22.31% | -10.12% | 0 |
| `4H` | `S08` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | 63 | 92.1% | 1.7415 | 0.5952 | 29.49% | 59.98% | 62 | 1.1% | 1.0117 | 0.0635 | 23.09% | -9.79% | 0 |
| `4H` | `C45` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 226 | 10.34% | 1.0251 | 0.0772 | 52.11% | -26.21% | 107 | -0.41% | 0.9973 | 0.0444 | 30.34% | -12.52% | 0 |

## 4. Baselines Puros `SHORT` de Referência (`reference_50_5x` e `reference_20_5x`)

| Baseline | Janela | Perfil | Exec | Trades | WR% | Ret% | PF | E[R] | DD% | St03% |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| `C51_SHORT_3_5R` | `W1_2025_2026_BEAR_MIX` | `reference_50_5x` | `taker_taker` | 425 | 26.82% | 76.02% | 1.1461 | 0.1089 | 47.8% | 45.88% |
| `C51_SHORT_3_5R` | `W1_2025_2026_BEAR_MIX` | `reference_50_5x` | `maker_taker` | 431 | 27.15% | 122.64% | 1.2223 | 0.137 | 44.47% | 90.08% |
| `C51_SHORT_3_5R` | `W1_2025_2026_BEAR_MIX` | `reference_20_5x` | `taker_taker` | 452 | 26.55% | 60.34% | 1.0915 | 0.096 | 40.4% | 23.96% |
| `C51_SHORT_3_5R` | `W1_2025_2026_BEAR_MIX` | `reference_20_5x` | `maker_taker` | 458 | 26.86% | 104.82% | 1.1459 | 0.1254 | 39.48% | 64.97% |
| `C43_SHORT_2R` | `W1_2025_2026_BEAR_MIX` | `reference_50_5x` | `taker_taker` | 1316 | 42.78% | 1863.69% | 1.3783 | 0.1391 | 54.9% | 1677.16% |
| `C43_SHORT_2R` | `W1_2025_2026_BEAR_MIX` | `reference_50_5x` | `maker_taker` | 1336 | 43.71% | 7558.75% | 1.5648 | 0.1892 | 46.48% | 7031.28% |
| `C43_SHORT_2R` | `W1_2025_2026_BEAR_MIX` | `reference_20_5x` | `taker_taker` | 1314 | 42.77% | 1845.42% | 1.3781 | 0.1386 | 54.76% | 1660.85% |
| `C43_SHORT_2R` | `W1_2025_2026_BEAR_MIX` | `reference_20_5x` | `maker_taker` | 1336 | 43.71% | 7507.76% | 1.565 | 0.1896 | 46.45% | 6984.11% |
| `C51_SHORT_3_5R` | `W2_2024_BULL_MIX` | `reference_50_5x` | `taker_taker` | 147 | 26.53% | 24.29% | 1.1009 | 0.1132 | 25.2% | 14.13% |
| `C51_SHORT_3_5R` | `W2_2024_BULL_MIX` | `reference_50_5x` | `maker_taker` | 147 | 27.21% | 40.83% | 1.1571 | 0.1577 | 24.73% | 29.88% |
| `C51_SHORT_3_5R` | `W2_2024_BULL_MIX` | `reference_20_5x` | `taker_taker` | 168 | 26.79% | 27.88% | 1.0976 | 0.1221 | 24.9% | 16.15% |
| `C51_SHORT_3_5R` | `W2_2024_BULL_MIX` | `reference_20_5x` | `maker_taker` | 166 | 28.31% | 68.67% | 1.2223 | 0.2007 | 24.62% | 55.85% |
| `C43_SHORT_2R` | `W2_2024_BULL_MIX` | `reference_50_5x` | `taker_taker` | 647 | 39.88% | 92.69% | 1.061 | 0.0748 | 60.51% | 50.47% |
| `C43_SHORT_2R` | `W2_2024_BULL_MIX` | `reference_50_5x` | `maker_taker` | 651 | 40.71% | 241.92% | 1.1222 | 0.1197 | 47.14% | 185.91% |
| `C43_SHORT_2R` | `W2_2024_BULL_MIX` | `reference_20_5x` | `taker_taker` | 647 | 39.88% | 93.57% | 1.0617 | 0.0748 | 60.3% | 51.4% |
| `C43_SHORT_2R` | `W2_2024_BULL_MIX` | `reference_20_5x` | `maker_taker` | 651 | 40.71% | 239.43% | 1.1228 | 0.1197 | 47.04% | 184.24% |

## 5. Ressalvas

- offline_cache_only: zero chamadas à API pública da Bitget; dados carregados exclusivamente do cache local do Lote 13 (batch13-shard-0..4, Run 52400568469).
- no_new_holdout_unlocked: estudo multi-regime sobre W1_2025_2026_BEAR_MIX (20 moedas) e W2_2024_BULL_MIX (17 moedas reais) sem desbloquear nenhum holdout novo.
- w2_bull_weight_alert: como W1 (2025-2026) foi mais vendedora, estratégias SHORT tendem a parecer infladas em W1; o ranking dá peso especial (65% W2 / 35% W1) à janela oposta W2_2024_BULL_MIX.
- mtf_4h_skipped: as 5 estratégias MTF (S67, S68, S69, S70, S71) foram executadas normalmente em 1H com `htf_bars=macro_4h` fechado e explicitamente puladas em 4H por ausência de série HTF superior no cache (evitando look-ahead/auto-referência).
- maker_taker_ohlcv: simulação em barras OHLCV não modela fila do livro de ofertas, execução parcial nem não-preenchimento (non-fill) de ordens limite maker; stop-loss, trailing e breakeven são sempre executados como taker (0,06% / 3 bps).
- 4h_mark_aggregation: barras 4H simuladas são agregadas causalmente de 1H (market+mark) para preservar preço de marca real na checagem de liquidação; o filtro 4H_EMA200_CAUSAL usa a série 4H do cache com warmup pré-janela de 45 dias.
- availability_2024: INITUSDT, HOMEUSDT e SKYAIUSDT inexistem em W2_2024 (zero imputação); HYPEUSDT possui histórico curto em dez/2024 (304 barras 1H / 76 barras 4H, abaixo do warmup de EMA200 4H).
