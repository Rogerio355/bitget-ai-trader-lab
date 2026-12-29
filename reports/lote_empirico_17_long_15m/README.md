# Lote Empírico 17 — Varredura Sistemática de `LONG` em `15m` (Multi-Regime)

- **Janelas:** `W1_2025_2026_BEAR_MIX` (20 moedas) vs `W2_2024_BULL_MIX` (17 moedas reais, zero imputação).
- **Travas:** `LIVE_TRADING_ENABLED = False`, zero API keys, nenhum holdout novo.
- **Fase 1:** `122` templates `LONG` × `3` saídas × `2` filtros × `2` execuções = `1464` configs (`41674` linhas).
- **Sobreviventes do gate (`net > 0`, `n >= 30`, `>= 55%` moedas pos. em W1 e W2):** `0` em `taker_taker` · **`2` em `maker_taker`**.
- **Fase 2 (carteira 2 slots, 5x, `volume_24h`):** `3` candidatos únicos, `24` sims, `0` liquidações.

## 1. Sobreviventes Fase 1 — `taker_taker` (Top 12)

| Estrat. | Saída | Filtro | W1 tr | W1 %pos | W1 PF | W1 E[R] | W1 St03 | W2 tr | W2 %pos | W2 PF | W2 E[R] | W2 St03 |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| _Nenhum sobrevivente em `taker_taker`._ | — | — | — | — | — | — | — | — | — | — | — | — |

## 2. Sobreviventes Fase 1 — `maker_taker` realista (Top 12)

| Estrat. | Saída | Filtro | W1 tr | W1 %pos | W1 PF | W1 E[R] | W1 St03 | W2 tr | W2 %pos | W2 PF | W2 E[R] | W2 St03 |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `C28` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 2002 | 60.0% | 1.0038 | +0.0032 | -3781.1 | 1258 | 64.71% | 1.1001 | +0.0807 | +7322.2 |
| `C50` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 1113 | 65.0% | 1.0006 | +0.0005 | -2783.0 | 585 | 58.82% | 1.1562 | +0.1217 | +5428.6 |

## 3. Fase 2 — Carteira Multi-Ativo (`reference_50_5x`, 2 slots, 5x, `volume_24h`)

| Estrat. | Saída | Filtro | Exec | W1 tr | W1 Ret% | W1 PF | W1 DD% | W1 St03% | W2 tr | W2 Ret% | W2 PF | W2 DD% | W2 St03% |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `C50` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `maker_taker` | 690 | 13.01% | 1.0101 | 54.51% | -24.66% | 399 | 206.02% | 1.1574 | 44.43% | 164.56% |
| `C34` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `maker_taker` | 503 | 202.92% | 1.1799 | 44.07% | 149.82% | 301 | -32.84% | 0.9064 | 52.72% | -47.71% |
| `C50` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `taker_taker` | 688 | -42.08% | 0.9582 | 71.22% | -71.04% | 390 | 96.44% | 1.092 | 47.16% | 61.98% |
| `C34` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `taker_taker` | 486 | 33.98% | 1.0502 | 46.87% | 2.1% | 300 | -47.35% | 0.8523 | 61.89% | -60.54% |
| `C28` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `maker_taker` | 1420 | -76.57% | 0.8863 | 89.48% | -93.13% | 940 | -4.17% | 0.9975 | 62.14% | -43.34% |
| `C28` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `taker_taker` | 1183 | -94.87% | 0.7763 | 96.02% | -105.38% | 925 | -68.93% | 0.9278 | 80.88% | -91.5% |

## 4. Baseline de Referência — `C34_LONG_3_5R | 30m` (Lote 16, `reference_50_5x`)

| Janela | Exec | Trades | Ret% | PF | E[R] | DD% | St03% |
|---|---|---:|---:|---:|---:|---:|---:|
| `W1_2025_2026_BEAR_MIX` | `taker_taker` | 241 | 101.65% | 1.2334 | 0.1931 | 42.87% | 76.76% |
| `W1_2025_2026_BEAR_MIX` | `maker_taker` | 243 | 139.09% | 1.2948 | 0.229 | 38.27% | 112.17% |
| `W2_2024_BULL_MIX` | `taker_taker` | 111 | 42.76% | 1.242 | 0.1937 | 39.17% | 31.85% |
| `W2_2024_BULL_MIX` | `maker_taker` | 111 | 47.96% | 1.2695 | 0.2078 | 37.48% | 36.7% |

## 5. Ressalvas

- maker_taker_ohlcv: simulação em barras OHLCV não modela posição na fila do livro de ofertas, execução parcial nem não-preenchimento (non-fill) de ordens limite maker; stop-loss, trailing e breakeven são sempre executados como taker (0,06% / 3 bps).
- availability_2024: moedas listadas após 2024-01-01 participam apenas com seus candles reais disponíveis (zero imputação); INITUSDT, HOMEUSDT e SKYAIUSDT inexistem em W2_2024 e são documentadas em availability_2024.csv.
- no_new_holdout_unlocked: estudo multi-regime sobre W1_2025_2026_BEAR_MIX e W2_2024_BULL_MIX sem desbloquear nenhum holdout novo.
- baseline_30m_reference: deltas contra C34_LONG_3_5R | 30m utilizam os resultados exatos auditados no Lote 16 (mesmas janelas W1/W2, mesmas moedas, mesmos perfis e custos).
