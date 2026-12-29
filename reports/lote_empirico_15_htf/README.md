# Lote Empírico 15 — Varredura Offline HTF (`6H`, `12H` e `1D`)

- **Fonte de dados:** `batch13-shard-0..4 (Run 52400568469)` — **zero chamadas à API Bitget**.
- **Travas:** `LIVE_TRADING_ENABLED = False`, zero API keys, nenhum holdout novo desbloqueado.
- **Escopo:** `720` simulações de carteira (`2160` linhas incluindo `TOTAL`/`LONG`/`SHORT`).
- **Estratégias (12):** `C43`, `C09`, `C34`, `C51`, `C35`, `C02`, `S32`, `S60`, `S43`, `S14`, `S17`, `S53`
- **Saídas:** `fixed_2_0r`, `fixed_3_5r`, `hybrid_p50_2_0r_be_trail`.
- **Filtros:** `4H_EMA200_CAUSAL` em `6H`/`12H`/`1D` + `LOCAL_EMA100_CAUSAL` e `NO_MACRO_FILTER` como comparação no `6H`.
- **Carteira:** `reference_50_5x` e `reference_20_5x`, 5x, máx. 2 slots, `tie_breaker="volume_24h"`, `taker_taker`.

## 1. Resumo da Agregação Causal UTC (`1H -> 6H / 12H / 1D`)

- `W1_2025_2026_BEAR_MIX` | `6H`: `20` moedas, `43340` barras fechadas, `20` janelas incompletas descartadas, `0` barras 1H desalinhadas.
- `W1_2025_2026_BEAR_MIX` | `12H`: `20` moedas, `21660` barras fechadas, `20` janelas incompletas descartadas, `0` barras 1H desalinhadas.
- `W1_2025_2026_BEAR_MIX` | `1D`: `20` moedas, `10820` barras fechadas, `20` janelas incompletas descartadas, `0` barras 1H desalinhadas.
- `W2_2024_BULL_MIX` | `6H`: `17` moedas, `18313` barras fechadas, `24` janelas incompletas descartadas, `0` barras 1H desalinhadas.
- `W2_2024_BULL_MIX` | `12H`: `17` moedas, `9146` barras fechadas, `24` janelas incompletas descartadas, `0` barras 1H desalinhadas.
- `W2_2024_BULL_MIX` | `1D`: `17` moedas, `4562` barras fechadas, `25` janelas incompletas descartadas, `0` barras 1H desalinhadas.

## 2. Top 20 Candidatos Robustos (`reference_50_5x`, `TOTAL`, ambas as janelas)

| TF | Estrat. | Saída | Filtro | W1 tr | W1 Ret% | W1 PF | W1 DD% | W1 St03% | W2 tr | W2 Ret% | W2 PF | W2 DD% | W2 St03% | n≥30? | St03+>0? |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `12H` | `C43` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 202 | 203.61% | 1.4428 | 29.12% | 144.38% | 121 | 156.06% | 1.7585 | 24.6% | 132.7% | SIM | SIM |
| `6H` | `C43` | `fixed_2_0r` | `NO_MACRO_FILTER` | 686 | 367.13% | 1.1852 | 34.76% | 237.83% | 417 | 113.72% | 1.1762 | 33.23% | 77.24% | SIM | SIM |
| `12H` | `C43` | `fixed_2_0r` | `4H_EMA200_CAUSAL` | 289 | 254.3% | 1.3662 | 22.13% | 187.7% | 159 | 86.31% | 1.3355 | 18.84% | 63.48% | SIM | SIM |
| `6H` | `S32` | `hybrid_p50_2_0r_be_trail` | `4H_EMA200_CAUSAL` | 227 | 88.65% | 1.3703 | 23.38% | 59.32% | 108 | 77.71% | 1.6904 | 10.8% | 63.92% | SIM | SIM |
| `6H` | `S32` | `hybrid_p50_2_0r_be_trail` | `LOCAL_EMA100_CAUSAL` | 227 | 90.35% | 1.3718 | 22.6% | 60.94% | 108 | 77.71% | 1.6904 | 10.8% | 63.92% | SIM | SIM |
| `6H` | `S32` | `hybrid_p50_2_0r_be_trail` | `NO_MACRO_FILTER` | 228 | 83.36% | 1.3458 | 22.6% | 54.9% | 108 | 77.71% | 1.6904 | 10.8% | 63.92% | SIM | SIM |
| `6H` | `S14` | `fixed_2_0r` | `4H_EMA200_CAUSAL` | 118 | 63.33% | 1.4136 | 15.39% | 43.14% | 61 | 73.39% | 1.9711 | 13.46% | 64.03% | SIM | SIM |
| `6H` | `S14` | `fixed_2_0r` | `LOCAL_EMA100_CAUSAL` | 114 | 55.57% | 1.3739 | 17.84% | 35.85% | 60 | 85.43% | 2.1518 | 13.78% | 75.87% | SIM | SIM |
| `6H` | `S17` | `fixed_2_0r` | `4H_EMA200_CAUSAL` | 99 | 53.28% | 1.3322 | 31.55% | 30.1% | 64 | 56.93% | 1.7656 | 11.24% | 48.93% | SIM | SIM |
| `6H` | `S14` | `fixed_2_0r` | `NO_MACRO_FILTER` | 129 | 47.09% | 1.2723 | 23.32% | 25.21% | 61 | 66.87% | 1.9012 | 13.15% | 57.85% | SIM | SIM |
| `6H` | `S17` | `fixed_2_0r` | `LOCAL_EMA100_CAUSAL` | 101 | 44.92% | 1.293 | 29.24% | 22.81% | 64 | 50.72% | 1.6783 | 11.1% | 43.12% | SIM | SIM |
| `6H` | `S17` | `fixed_2_0r` | `NO_MACRO_FILTER` | 107 | 44.63% | 1.2765 | 29.14% | 22.03% | 66 | 59.81% | 1.7653 | 11.22% | 51.52% | SIM | SIM |
| `6H` | `C09` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | 118 | 42.27% | 1.207 | 30.13% | 13.98% | 67 | 38.05% | 1.3251 | 23.21% | 27.3% | SIM | SIM |
| `12H` | `C43` | `hybrid_p50_2_0r_be_trail` | `4H_EMA200_CAUSAL` | 172 | 137.19% | 1.5192 | 26.26% | 90.26% | 105 | 37.1% | 1.2688 | 20.24% | 17.84% | SIM | SIM |
| `6H` | `C09` | `fixed_2_0r` | `NO_MACRO_FILTER` | 215 | 31.81% | 1.1151 | 29.79% | 4.99% | 151 | 56.24% | 1.2592 | 24.44% | 42.01% | SIM | SIM |
| `6H` | `C09` | `hybrid_p50_2_0r_be_trail` | `NO_MACRO_FILTER` | 225 | 62.14% | 1.2411 | 24.61% | 33.52% | 114 | 31.76% | 1.241 | 18.29% | 18.94% | SIM | SIM |
| `6H` | `S43` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | 87 | 37.6% | 1.2615 | 17.21% | 18.14% | 47 | 31.07% | 1.4359 | 17.49% | 22.5% | SIM | SIM |
| `6H` | `S60` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 83 | 29.93% | 1.2377 | 23.76% | 9.26% | 67 | 36.09% | 1.3426 | 19.17% | 25.24% | SIM | SIM |
| `12H` | `C02` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 55 | 75.86% | 1.9627 | 15.35% | 57.54% | 33 | 29.51% | 1.5655 | 12.07% | 21.73% | SIM | SIM |
| `6H` | `S17` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | 41 | 42.99% | 1.6952 | 13.91% | 28.89% | 42 | 28.44% | 1.4897 | 16.67% | 18.05% | SIM | SIM |

## 3. Ressalvas

- offline_cache_only: zero chamadas à API pública da Bitget; dados carregados exclusivamente do cache local do Lote 13 (batch13-shard-0..4, Run 52400568469).
- no_new_holdout_unlocked: nenhum holdout novo foi desbloqueado; estudo exploratório sobre W1_2025_2026_BEAR_MIX (20 moedas) e W2_2024_BULL_MIX (17 moedas reais).
- htf_warmup_1d: estratégias com médias longas (S32/S14/S17/S43, 200 barras) exigem 200 dias de warm-up em 1D; como o cache não foi estendido além da janela do Lote 13 (sem imputação e sem chamadas HTTP), W2_2024 (~366d) e W1_2025_2026 (~542d) têm menos barras efetivas e vários braços 1D ficam marcados com `insufficient_evidence` (< 30 trades).
- availability_2024: INITUSDT, HOMEUSDT e SKYAIUSDT inexistem em W2_2024 (zero imputação).
