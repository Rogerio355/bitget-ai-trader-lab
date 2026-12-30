# Lote Empírico 18 — Varredura Sistemática EXCLUSIVA de `LONG` em `1H` e `4H`

- **Fonte de dados:** `batch13-shard-0..4 (Run 52400568469)` — **zero chamadas à API Bitget**.
- **Travas:** `LIVE_TRADING_ENABLED = False`, zero API keys, nenhum holdout novo.
- **Cobertura:** `1H` (20/17 moedas, `122` templates) · `4H` (20/16 moedas, `117` não-MTF; puladas: `S67`, `S68`, `S69`, `S70`, `S71`).
- **Fase 1:** `2868` configs (`78960` linhas por moeda/TF).
- **Sobreviventes do gate (`net > 0`, `n >= 30`, `>= 55%` moedas pos. em W1 e W2):** **`111` em `taker_taker`** · `155` em `maker_taker`.
- **Fase 2 (carteira 2 slots, 5x, `volume_24h`, prioridade TT):** `12` candidatos únicos, `96` sims, `0` liquidações.

## 1. Sobreviventes Fase 1 — `taker_taker` (Top 15)

| TF | Estrat. | Saída | Filtro | W1 tr | W1 %pos | W1 PF | W1 E[R] | W1 St03 | W2 tr | W2 %pos | W2 PF | W2 E[R] | W2 St03 |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `4H` | `C50` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 113 | 75.0% | 1.5209 | +0.3678 | +2689.3 | 62 | 62.5% | 2.2944 | +0.7895 | +4474.2 |
| `4H` | `C50` | `fixed_2_0r` | `4H_EMA200_CAUSAL` | 128 | 75.0% | 1.6461 | +0.3565 | +3834.3 | 67 | 56.25% | 1.7658 | +0.4088 | +2470.0 |
| `4H` | `C05` | `hybrid_p50_2_0r_be_trail` | `4H_EMA200_CAUSAL` | 105 | 70.0% | 1.6137 | +0.3386 | +3153.4 | 104 | 62.5% | 1.9579 | +0.4884 | +4623.1 |
| `4H` | `C05` | `fixed_2_0r` | `4H_EMA200_CAUSAL` | 105 | 65.0% | 1.5405 | +0.3106 | +2981.0 | 105 | 68.75% | 1.5541 | +0.3175 | +3016.6 |
| `4H` | `C32` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | 100 | 60.0% | 1.3529 | +0.2615 | +1936.5 | 48 | 56.25% | 1.6789 | +0.4672 | +1863.0 |
| `4H` | `S59` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 270 | 60.0% | 1.3654 | +0.2675 | +5452.2 | 134 | 56.25% | 1.3341 | +0.2461 | +2319.6 |
| `4H` | `C43` | `hybrid_p50_2_0r_be_trail` | `4H_EMA200_CAUSAL` | 837 | 75.0% | 1.3957 | +0.2457 | +16710.1 | 517 | 56.25% | 1.3993 | +0.2573 | +10975.0 |
| `4H` | `C50` | `hybrid_p50_2_0r_be_trail` | `4H_EMA200_CAUSAL` | 124 | 85.0% | 1.784 | +0.2379 | +2600.1 | 65 | 68.75% | 2.1539 | +0.4599 | +2813.4 |
| `4H` | `C50` | `fixed_2_0r` | `LOCAL_EMA100_CAUSAL` | 138 | 65.0% | 1.394 | +0.2341 | +2498.3 | 76 | 62.5% | 2.0331 | +0.5141 | +3562.5 |
| `4H` | `S27` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 260 | 60.0% | 1.3123 | +0.2314 | +4111.4 | 133 | 62.5% | 1.3995 | +0.2899 | +2807.1 |
| `4H` | `C08` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 596 | 70.0% | 1.2981 | +0.2230 | +9228.8 | 291 | 75.0% | 1.4415 | +0.3199 | +7273.1 |
| `4H` | `C43` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 896 | 70.0% | 1.2842 | +0.2184 | +15577.5 | 550 | 56.25% | 1.2576 | +0.1986 | +8465.2 |
| `4H` | `C43` | `hybrid_p50_2_0r_be_trail` | `LOCAL_EMA100_CAUSAL` | 840 | 70.0% | 1.3188 | +0.1968 | +12901.4 | 502 | 56.25% | 1.3553 | +0.2324 | +9530.2 |
| `4H` | `C50` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | 122 | 60.0% | 1.2549 | +0.1905 | +1001.0 | 71 | 81.25% | 2.7843 | +1.0017 | +6581.5 |
| `4H` | `C20` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | 1071 | 70.0% | 1.2476 | +0.1905 | +15363.5 | 573 | 56.25% | 1.2853 | +0.2168 | +9634.0 |

## 2. Sobreviventes Fase 1 — `maker_taker` realista (Top 15)

| TF | Estrat. | Saída | Filtro | W1 tr | W1 %pos | W1 PF | W1 E[R] | W1 St03 | W2 tr | W2 %pos | W2 PF | W2 E[R] | W2 St03 |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `4H` | `C50` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 113 | 75.0% | 1.544 | +0.3799 | +2825.4 | 62 | 62.5% | 2.3273 | +0.8009 | +4545.0 |
| `4H` | `C50` | `fixed_2_0r` | `4H_EMA200_CAUSAL` | 128 | 75.0% | 1.6759 | +0.3688 | +3991.3 | 67 | 56.25% | 1.795 | +0.4199 | +2544.3 |
| `4H` | `C05` | `hybrid_p50_2_0r_be_trail` | `4H_EMA200_CAUSAL` | 105 | 70.0% | 1.6841 | +0.3671 | +3453.1 | 104 | 62.5% | 2.0358 | +0.5135 | +4884.1 |
| `4H` | `C05` | `fixed_2_0r` | `4H_EMA200_CAUSAL` | 105 | 65.0% | 1.6061 | +0.3391 | +3280.7 | 105 | 68.75% | 1.6136 | +0.3427 | +3281.2 |
| `4H` | `C43` | `hybrid_p50_2_0r_be_trail` | `4H_EMA200_CAUSAL` | 837 | 80.0% | 1.4789 | +0.2865 | +20131.5 | 517 | 56.25% | 1.4704 | +0.2931 | +12825.2 |
| `4H` | `C32` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | 100 | 60.0% | 1.3881 | +0.2818 | +2139.5 | 48 | 56.25% | 1.7116 | +0.4824 | +1935.9 |
| `4H` | `S59` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 270 | 60.0% | 1.3915 | +0.2827 | +5861.4 | 134 | 56.25% | 1.3579 | +0.2601 | +2506.8 |
| `4H` | `C50` | `hybrid_p50_2_0r_be_trail` | `4H_EMA200_CAUSAL` | 124 | 85.0% | 1.8424 | +0.2503 | +2753.5 | 65 | 68.75% | 2.203 | +0.4713 | +2887.7 |
| `4H` | `C50` | `fixed_2_0r` | `LOCAL_EMA100_CAUSAL` | 138 | 65.0% | 1.4202 | +0.2467 | +2672.3 | 76 | 62.5% | 2.0681 | +0.5258 | +3651.4 |
| `4H` | `S27` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 260 | 65.0% | 1.3374 | +0.2464 | +4501.6 | 133 | 62.5% | 1.424 | +0.3037 | +2991.0 |
| `4H` | `C08` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 596 | 70.0% | 1.3329 | +0.2443 | +10496.7 | 291 | 75.0% | 1.4764 | +0.3390 | +7827.5 |
| `4H` | `C43` | `hybrid_p50_2_0r_be_trail` | `LOCAL_EMA100_CAUSAL` | 840 | 75.0% | 1.3987 | +0.2373 | +16300.3 | 502 | 56.25% | 1.4251 | +0.2686 | +11349.3 |
| `4H` | `C43` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 896 | 75.0% | 1.35 | +0.2594 | +19242.5 | 550 | 62.5% | 1.3153 | +0.2350 | +10465.1 |
| `4H` | `C20` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | 1071 | 75.0% | 1.3022 | +0.2253 | +19087.0 | 573 | 62.5% | 1.3335 | +0.2464 | +11329.4 |
| `4H` | `C50` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | 122 | 60.0% | 1.2749 | +0.2030 | +1153.2 | 71 | 81.25% | 2.8253 | +1.0137 | +6666.4 |

## 3. Fase 2 — Carteira Multi-Ativo (`reference_50_5x`, `taker_taker` prioritário)

| TF | Estrat. | Saída | Filtro | Exec | Origem | W1 tr | W1 Ret% | W1 PF | W1 DD% | W1 St03% | W2 tr | W2 Ret% | W2 PF | W2 DD% | W2 St03% |
|---|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `4H` | `C05` | `hybrid_p50_2_0r_be_trail` | `4H_EMA200_CAUSAL` | `taker_taker` | `TT` | 83 | 63.81% | 1.6065 | 17.84% | 56.6% | 81 | 93.3% | 1.6674 | 15.95% | 83.18% |
| `4H` | `C05` | `fixed_2_0r` | `4H_EMA200_CAUSAL` | `taker_taker` | `TT` | 87 | 69.21% | 1.5616 | 16.96% | 63.3% | 91 | 52.76% | 1.3531 | 18.66% | 46.05% |
| `4H` | `S59` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `taker_taker` | `TT` | 134 | 50.75% | 1.2019 | 27.08% | 32.69% | 64 | 91.79% | 1.7474 | 24.19% | 79.09% |
| `4H` | `C43` | `hybrid_p50_2_0r_be_trail` | `4H_EMA200_CAUSAL` | `taker_taker` | `TT` | 388 | 103.35% | 1.1366 | 52.23% | 60.12% | 244 | 32.17% | 1.1104 | 40.38% | 14.17% |
| `4H` | `C08` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `taker_taker` | `TT` | 214 | 30.73% | 1.1097 | 45.96% | 8.62% | 112 | 32.96% | 1.1973 | 23.9% | 19.21% |
| `4H` | `C43` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `taker_taker` | `TT` | 434 | 30.39% | 1.039 | 50.58% | -8.82% | 295 | 47.4% | 1.1062 | 57.13% | 24.59% |
| `4H` | `C32` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `taker_taker` | `TT` | 77 | 35.57% | 1.3493 | 31.2% | 25.63% | 37 | 22.44% | 1.3728 | 19.62% | 16.12% |
| `4H` | `S27` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `taker_taker` | `TT` | 119 | 100.52% | 1.4123 | 23.41% | 78.91% | 66 | 21.92% | 1.1849 | 23.32% | 11.35% |
| `4H` | `C50` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `taker_taker` | `TT` | 50 | 21.61% | 1.2682 | 20.83% | 10.86% | 37 | 49.57% | 1.8211 | 14.95% | 43.79% |
| `4H` | `C50` | `fixed_2_0r` | `LOCAL_EMA100_CAUSAL` | `taker_taker` | `TT` | 74 | 20.99% | 1.2338 | 9.9% | 12.58% | 49 | 49.82% | 1.7378 | 13.77% | 44.59% |
| `4H` | `C50` | `hybrid_p50_2_0r_be_trail` | `4H_EMA200_CAUSAL` | `taker_taker` | `TT` | 68 | 17.38% | 1.3073 | 13.34% | 13.08% | 46 | 38.07% | 1.7286 | 16.25% | 35.49% |
| `4H` | `C50` | `fixed_2_0r` | `4H_EMA200_CAUSAL` | `taker_taker` | `TT` | 69 | 12.75% | 1.1466 | 17.09% | 5.76% | 46 | 37.58% | 1.6314 | 12.34% | 33.48% |
| `4H` | `C05` | `hybrid_p50_2_0r_be_trail` | `4H_EMA200_CAUSAL` | `maker_taker` | `TT` | 83 | 78.99% | 1.7532 | 17.74% | 71.36% | 81 | 100.65% | 1.7149 | 15.7% | 90.15% |
| `4H` | `C43` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `maker_taker` | `TT` | 438 | 63.26% | 1.073 | 44.6% | 19.09% | 301 | 89.93% | 1.1665 | 55.57% | 61.88% |
| `4H` | `C05` | `fixed_2_0r` | `4H_EMA200_CAUSAL` | `maker_taker` | `TT` | 87 | 83.07% | 1.6801 | 16.76% | 77.1% | 91 | 56.08% | 1.3739 | 18.71% | 49.25% |
| `4H` | `S59` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `maker_taker` | `TT` | 134 | 54.06% | 1.2149 | 26.54% | 35.75% | 64 | 92.86% | 1.7597 | 24.07% | 80.13% |
| `4H` | `C43` | `hybrid_p50_2_0r_be_trail` | `4H_EMA200_CAUSAL` | `maker_taker` | `TT` | 391 | 180.2% | 1.2034 | 40.59% | 128.15% | 246 | 42.1% | 1.1385 | 35.34% | 22.62% |
| `4H` | `C08` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `maker_taker` | `TT` | 215 | 40.85% | 1.1415 | 43.39% | 17.58% | 113 | 33.27% | 1.1962 | 23.71% | 19.24% |
| `4H` | `C32` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `maker_taker` | `TT` | 77 | 37.12% | 1.3667 | 30.95% | 27.08% | 37 | 22.98% | 1.3847 | 19.34% | 16.64% |
| `4H` | `S27` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `maker_taker` | `TT` | 119 | 102.95% | 1.4218 | 23.51% | 81.32% | 66 | 22.98% | 1.194 | 23.02% | 12.38% |
| `4H` | `C50` | `fixed_2_0r` | `LOCAL_EMA100_CAUSAL` | `maker_taker` | `TT` | 74 | 21.83% | 1.2444 | 9.68% | 13.4% | 49 | 50.17% | 1.7476 | 13.71% | 44.92% |
| `4H` | `C50` | `hybrid_p50_2_0r_be_trail` | `4H_EMA200_CAUSAL` | `maker_taker` | `TT` | 68 | 19.13% | 1.3416 | 13.11% | 14.8% | 46 | 38.83% | 1.747 | 16.06% | 36.25% |
| `4H` | `C50` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `maker_taker` | `TT` | 48 | 17.87% | 1.2384 | 20.88% | 6.57% | 37 | 49.77% | 1.831 | 14.88% | 44.0% |
| `4H` | `C50` | `fixed_2_0r` | `4H_EMA200_CAUSAL` | `maker_taker` | `TT` | 69 | 13.39% | 1.1544 | 17.1% | 6.36% | 46 | 37.86% | 1.638 | 12.38% | 33.75% |

## 4. Baseline de Referência — `C34_LONG_3_5R | 30m` (Lote 16, `reference_50_5x`)

| Janela | Exec | Trades | Ret% | PF | E[R] | DD% | St03% |
|---|---|---:|---:|---:|---:|---:|---:|
| `W1_2025_2026_BEAR_MIX` | `taker_taker` | 241 | 101.65% | 1.2334 | 0.1931 | 42.87% | 76.76% |
| `W1_2025_2026_BEAR_MIX` | `maker_taker` | 243 | 139.09% | 1.2948 | 0.229 | 38.27% | 112.17% |
| `W2_2024_BULL_MIX` | `taker_taker` | 111 | 42.76% | 1.242 | 0.1937 | 39.17% | 31.85% |
| `W2_2024_BULL_MIX` | `maker_taker` | 111 | 47.96% | 1.2695 | 0.2078 | 37.48% | 36.7% |

## 5. Ressalvas

- offline_cache_only: zero chamadas à API pública da Bitget; dados carregados exclusivamente do cache local do Lote 13 (batch13-shard-0..4, Run 52400568469).
- no_new_holdout_unlocked: estudo multi-regime sobre W1_2025_2026_BEAR_MIX (20 moedas) e W2_2024_BULL_MIX (17 moedas reais) sem desbloquear nenhum holdout novo.
- mtf_4h_skipped: as 5 estratégias MTF (S67, S68, S69, S70, S71) foram executadas normalmente em 1H com `htf_bars=macro_4h` fechado e explicitamente puladas em 4H por ausência de série HTF superior no cache (evitando look-ahead/auto-referência).
- maker_taker_ohlcv: simulação em barras OHLCV não modela fila do livro de ofertas, execução parcial nem não-preenchimento (non-fill) de ordens limite maker; stop-loss, trailing e breakeven são sempre executados como taker (0,06% / 3 bps).
- 4h_mark_aggregation: barras 4H simuladas são agregadas causalmente de 1H (market+mark) para preservar preço de marca real na checagem de liquidação; o filtro 4H_EMA200_CAUSAL usa a série 4H do cache com warmup pré-janela de 45 dias.
- availability_2024: INITUSDT, HOMEUSDT e SKYAIUSDT inexistem em W2_2024 (zero imputação).
