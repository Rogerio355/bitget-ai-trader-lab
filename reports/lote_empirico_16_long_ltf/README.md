# Lote Empírico 16 — Varredura Sistemática EXCLUSIVA de `LONG` em LTF (`30m`)

- **Fonte de dados:** `batch13-shard-0..4 (Run 52400568469)` — **zero chamadas à API Bitget**.
- **Travas:** `LIVE_TRADING_ENABLED = False`, zero API keys, nenhum holdout novo desbloqueado.
- **Cobertura `15m`:** não simulado (ausente no cache local do Lote 13; ver ressalvas).
- **Fase 1:** `122` templates `LONG` × `3` saídas × `2` filtros × `2` execuções = `1464` configs avaliadas em `W1` e `W2`.
- **Sobreviventes do gate Fase 1** (`net > 0`, `n >= 30`, `>= 55%` moedas positivas nas DUAS janelas): **`6`** configs.
- **Fase 2 (carteira):** `7` candidatos únicos (Top da Fase 1 + baseline `C34 | fixed_3_5r | 4H_EMA200_CAUSAL`), `56` simulações, `0` liquidações.

## 1. Top 15 Sobreviventes da Fase 1 (ou Top 15 gerais se < 15)

| Estrat. | Saída | Filtro | Exec | W1 tr | W1 %pos | W1 PF | W1 E[R] | W1 St03 | W2 tr | W2 %pos | W2 PF | W2 E[R] | W2 St03 | Gate? |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `C20` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `maker_taker` | 9339 | 55.0% | 1.0664 | +0.0549 | +31767.5 | 4225 | 64.71% | 1.0591 | +0.0483 | +11676.8 | SIM |
| `C43` | `hybrid_p50_2_0r_be_trail` | `LOCAL_EMA100_CAUSAL` | `maker_taker` | 8394 | 75.0% | 1.1225 | +0.0835 | +55528.3 | 4124 | 58.82% | 1.0389 | +0.0269 | +4214.9 | SIM |
| `C08` | `hybrid_p50_2_0r_be_trail` | `4H_EMA200_CAUSAL` | `maker_taker` | 5628 | 65.0% | 1.1087 | +0.0625 | +25521.1 | 3242 | 58.82% | 1.0448 | +0.0266 | +3551.6 | SIM |
| `C43` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `maker_taker` | 8693 | 70.0% | 1.0697 | +0.0581 | +34853.9 | 4238 | 58.82% | 1.0294 | +0.0245 | +2685.6 | SIM |
| `C34` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `maker_taker` | 769 | 60.0% | 1.059 | +0.0465 | -29.3 | 246 | 58.82% | 1.1848 | +0.1408 | +2124.7 | SIM |
| `C43` | `fixed_2_0r` | `LOCAL_EMA100_CAUSAL` | `maker_taker` | 9452 | 60.0% | 1.0691 | +0.0475 | +34612.1 | 4664 | 58.82% | 1.0051 | +0.0035 | -3463.7 | SIM |

## 2. Fase 2 — Carteira Multi-Ativo (`reference_50_5x`, 2 slots, 5x, `volume_24h`)

| Estrat. | Saída | Filtro | Exec | W1 tr | W1 Ret% | W1 PF | W1 DD% | W1 St03% | W2 tr | W2 Ret% | W2 PF | W2 DD% | W2 St03% | Δ vs C34 (W1 / W2) |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `C43` | `hybrid_p50_2_0r_be_trail` | `LOCAL_EMA100_CAUSAL` | `maker_taker` | 3137 | 2123.85% | 1.1224 | 58.93% | 1754.5% | 1843 | 111.34% | 1.0341 | 67.22% | 49.89% | +1984.76pp / +63.38pp |
| `C34` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `maker_taker` | 243 | 139.09% | 1.2948 | 38.27% | 112.17% | 111 | 47.96% | 1.2695 | 37.48% | 36.7% | +0.00pp / +0.00pp |
| `C34` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `taker_taker` | 241 | 101.65% | 1.2334 | 42.87% | 76.76% | 111 | 42.76% | 1.242 | 39.17% | 31.85% | +0.00pp / +0.00pp |
| `C43` | `fixed_2_0r` | `LOCAL_EMA100_CAUSAL` | `maker_taker` | 4625 | 470.77% | 1.0476 | 64.22% | 341.28% | 2549 | 36.57% | 1.0133 | 73.58% | 1.79% | +331.68pp / -11.39pp |
| `C34` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `maker_taker` | 410 | 7.97% | 1.0129 | 57.2% | -25.76% | 161 | -3.75% | 0.9827 | 44.65% | -17.77% | -131.12pp / -51.71pp |
| `C34` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `taker_taker` | 410 | -11.87% | 0.9785 | 60.95% | -41.47% | 167 | -16.97% | 0.9221 | 45.93% | -30.4% | -113.52pp / -59.73pp |
| `C20` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `maker_taker` | 3239 | 210.4% | 1.0163 | 74.35% | -58.25% | 1771 | -18.69% | 0.9834 | 87.83% | -41.98% | +71.31pp / -66.65pp |
| `C43` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `maker_taker` | 3602 | 1129.17% | 1.0638 | 76.52% | 807.36% | 2034 | -52.69% | 0.9692 | 71.41% | -83.27% | +990.08pp / -100.65pp |
| `C08` | `hybrid_p50_2_0r_be_trail` | `4H_EMA200_CAUSAL` | `maker_taker` | 2405 | 1102.92% | 1.1738 | 55.93% | 942.18% | 1477 | -57.77% | 0.9587 | 82.79% | -92.69% | +963.83pp / -105.73pp |
| `C43` | `hybrid_p50_2_0r_be_trail` | `LOCAL_EMA100_CAUSAL` | `taker_taker` | 3118 | -71.86% | 0.9541 | 91.73% | -104.32% | 1833 | -81.19% | 0.9171 | 88.15% | -99.53% | -173.51pp / -123.95pp |
| `C08` | `hybrid_p50_2_0r_be_trail` | `4H_EMA200_CAUSAL` | `taker_taker` | 2401 | -10.61% | 0.9921 | 83.78% | -44.35% | 1444 | -86.52% | 0.9001 | 92.43% | -107.77% | -112.26pp / -129.28pp |
| `C43` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `taker_taker` | 3406 | -87.86% | 0.932 | 96.3% | -111.19% | 1956 | -92.78% | 0.8716 | 92.94% | -105.29% | -189.51pp / -135.54pp |
| `C20` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `taker_taker` | 2927 | -95.32% | 0.9496 | 98.39% | -135.55% | 1747 | -88.96% | 0.8451 | 94.55% | -101.09% | -196.97pp / -131.72pp |
| `C43` | `fixed_2_0r` | `LOCAL_EMA100_CAUSAL` | `taker_taker` | 2499 | -97.05% | 0.893 | 98.51% | -109.67% | 2439 | -93.93% | 0.8771 | 94.23% | -103.88% | -198.70pp / -136.69pp |

## 3. Ressalvas

- offline_cache_only: zero chamadas à API pública da Bitget; dados carregados exclusivamente do cache local do Lote 13 (batch13-shard-0..4, Run 52400568469).
- no_new_holdout_unlocked: nenhum holdout novo foi desbloqueado; estudo sobre W1_2025_2026_BEAR_MIX (20 moedas) e W2_2024_BULL_MIX (17 moedas reais).
- 15m_absent_from_lote13_cache: o cache local do Lote 13 contém apenas 30m, 1H e 4H (não contém 15m). Como a execução exige zero HTTP e zero imputação — e o cache do Lote 12 cobre apenas 2025-12-25..2026-12-25 (sem W2_2024 e com holdout selado) — a varredura cobriu integralmente 30m nas duas janelas opostas; 15m exigiria coleta sharded futura caso aprovado.
- maker_taker_ohlcv: simulação em barras OHLCV não simula fila do livro de ofertas, execução parcial nem não-preenchimento (non-fill) de ordens limite maker; stop-loss, trailing e breakeven são sempre executados como taker (0,06% / 3 bps).
- availability_2024: INITUSDT, HOMEUSDT e SKYAIUSDT inexistem em W2_2024 (zero imputação).
