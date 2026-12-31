# Lote Empírico 24 — Funding Rate & Open Interest (`bitget_real` vs `binance_proxy`)

- **Travas:** `LIVE_TRADING_ENABLED = False`, zero API keys, zero imputação de dados.
- **Configuração:** `taker_taker`, `5x` isolado, `2` slots globais, `tie_breaker="volume_24h"`, filtro macro `4H_EMA200_CAUSAL`.
- **Aviso crítico:** resultados com `data_source = binance_proxy` servem **apenas para pesquisa de conceito** e nunca aprovam scanner ao vivo sem validação nos dados/paper trading da Bitget.

## 1. Resumo de Cobertura (`availability_funding_oi.csv`)

| Fonte | Janela | Métrica | Símbolos | Complete | Partial | Unavail | Missing | Cob. Média% |
|---|---|---|---:|---:|---:|---:|---:|---:|
| `binance_proxy` | `W1` | `funding` | 20 | 20 | 0 | 0 | 0 | 98.0% |
| `binance_proxy` | `W1` | `oi` | 20 | 20 | 0 | 0 | 0 | 100.0% |
| `binance_proxy` | `W2` | `funding` | 17 | 13 | 3 | 0 | 1 | 81.2% |
| `binance_proxy` | `W2` | `oi` | 17 | 10 | 6 | 1 | 0 | 74.5% |
| `bitget_real` | `W1` | `funding` | 20 | 0 | 20 | 0 | 0 | 25.5% |
| `bitget_real` | `W1` | `oi` | 20 | 0 | 0 | 20 | 0 | 0.0% |
| `bitget_real` | `W2` | `funding` | 20 | 0 | 0 | 17 | 3 | 0.0% |
| `bitget_real` | `W2` | `oi` | 20 | 0 | 0 | 17 | 3 | 0.0% |

## 2. Delta vs Baseline (`NONE`) — Filtros Anti-Lotação (`reference_50_5x`)

| Fonte | Campeão | Filtro | W1 Ret% | W1 DD% | W1 tr | W2 Ret% | W2 DD% | W2 tr | ΔMinRet | ΔMaxDD | Bloq/NoData (W1) |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `binance_proxy` | `C05_LONG_HYBRID` | `FUNDING_ANTI_CROWD_FIXED` | 63.81% | 17.84% | 83 | 77.94% | 15.86% | 76 | +0.00% | +0.00% | 2/3 |
| `binance_proxy` | `C05_LONG_HYBRID` | `FUNDING_ANTI_CROWD_STRICT` | 63.81% | 17.84% | 83 | 92.08% | 15.93% | 61 | +0.00% | +0.00% | 8/3 |
| `binance_proxy` | `C05_LONG_HYBRID` | `OI_FILTER_EXPAND_24H` | 25.12% | 7.86% | 19* | 10.08% | 8.59% | 15* | -53.73% | -9.25% | 145/0 |
| `binance_proxy` | `C43_LS_2R` | `FUNDING_ANTI_CROWD_FIXED` | 1911.61% | 60.39% | 1769 | 427.8% | 57.55% | 1006 | -80.24% | -6.34% | 732/878 |
| `binance_proxy` | `C43_LS_2R` | `FUNDING_ANTI_CROWD_STRICT` | 3754.64% | 55.02% | 1748 | 611.99% | 57.16% | 936 | +103.95% | -9.57% | 2043/878 |
| `binance_proxy` | `C43_LS_2R` | `OI_FILTER_EXPAND_24H` | 989.46% | 56.47% | 1356 | 29.79% | 63.2% | 761 | -478.25% | -3.53% | 11422/19 |
| `binance_proxy` | `S14_LS_2R` | `FUNDING_ANTI_CROWD_FIXED` | 59.06% | 15.77% | 116 | 69.19% | 13.29% | 60 | -4.27% | +0.38% | 14/13 |
| `binance_proxy` | `S14_LS_2R` | `FUNDING_ANTI_CROWD_STRICT` | 59.29% | 15.11% | 116 | 82.8% | 9.81% | 61 | -4.04% | -0.28% | 34/13 |
| `binance_proxy` | `S14_LS_2R` | `OI_FILTER_EXPAND_24H` | 51.63% | 17.65% | 102 | 14.65% | 16.56% | 49 | -48.68% | +2.26% | 176/0 |
| `binance_proxy` | `S32_LS_HYBRID` | `FUNDING_ANTI_CROWD_FIXED` | 51.71% | 35.0% | 233 | 85.95% | 10.8% | 102 | -26.00% | +11.62% | 67/86 |
| `binance_proxy` | `S32_LS_HYBRID` | `FUNDING_ANTI_CROWD_STRICT` | 104.37% | 21.18% | 214 | 44.72% | 11.58% | 96 | -32.99% | -2.20% | 177/86 |
| `binance_proxy` | `S32_LS_HYBRID` | `OI_FILTER_EXPAND_24H` | 102.75% | 12.16% | 182 | 40.23% | 10.76% | 102 | -37.48% | -11.22% | 1027/0 |

## 3. Gatilho Contrarian Simples (`FUNDING_EXTREME_CONTRARIAN | 4H`)

- Não executado: nenhuma fonte atingiu cobertura `>= 90%` de funding em W1 e W2.

_`*` indica `insufficient_evidence` (`< 30` trades fechados). Total de linhas de comparação detalhada (incl. LONG/SHORT): 336._
