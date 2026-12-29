# Painel Global Unificado — Scanners Paper Trading `2H` & `30m` (Read-Only)

- **Gerado em (UTC):** `2026-12-29T02:05:41Z`
- **Scanners consolidados:** `10`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Fonte:** branches `paper-state/*` (descoberta automática, sem modificar scanners)

## 1. Saúde Operacional dos Scanners

| Scanner | TF | Família | Cron (UTC) | Último Candle | Ciclos | Moedas | Sinais | Forming Desc. | SHA-256 |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| `C43_SHORT_2R` | `2H` | `CANDLES` | `5 */2 * * *` | `2026-12-29T00:00:00Z` | 10 | 146 | 0 | 0 | `OK` |
| `C09_SHORT_2R` | `2H` | `CANDLES` | `10 */2 * * *` | `2026-12-28T20:00:00Z` | 7 | 152 | 0 | 0 | `OK` |
| `S43_SHORT_ATR2R` | `2H` | `OSCILLATOR` | `15 */2 * * *` | `2026-12-28T18:00:00Z` | 7 | 147 | 0 | 0 | `OK` |
| `COMBINED_1C_1O_SHORT_2R` | `2H` | `COMBINED_1C_1O` | `20 */2 * * *` | `2026-12-28T18:00:00Z` | 5 | 148 | 0 | 0 | `OK` |
| `S60_SHORT_ATR2R` | `2H` | `ICHIMOKU` | `25 */2 * * *` | `2026-12-28T18:00:00Z` | 3 | 148 | 0 | 0 | `OK` |
| `S32_SHORT_ATR2R` | `2H` | `MA_TRIPLE` | `30 */2 * * *` | `2026-12-28T22:00:00Z` | 2 | 148 | 0 | 0 | `OK` |
| `C43_LS_2R` | `2H` | `CANDLES_LS` | `35 */2 * * *` | `2026-12-28T22:00:00Z` | 1 | 147 | 0 | 0 | `OK` |
| `C34_LONG_3_5R` | `30m` | `CANDLES_LONG` | `02,32 * * * *` | `2026-12-28T23:00:00Z` | 1 | 147 | 0 | 0 | `OK` |
| `C51_SHORT_3_5R` | `30m` | `CANDLES_SHORT` | `07,37 * * * *` | `2026-12-28T23:00:00Z` | 1 | 147 | 0 | 0 | `OK` |
| `C35_SHORT_HYBRID` | `30m` | `CANDLES_HYBRID` | `12,42 * * * *` | `2026-12-28T23:00:00Z` | 1 | 147 | 0 | 0 | `OK` |

## 2. Comparativo — Perfil `reference_50_5x` (US\$ 50,00 · 5x · risco 2%)

| Scanner | Equity Atual | Ret. Líq. | Abertas | Fechados | PF | `E[R]` | Funding Real | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `C43_SHORT_2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `C09_SHORT_2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `S43_SHORT_ATR2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `COMBINED_1C_1O_SHORT_2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `S60_SHORT_ATR2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `S32_SHORT_ATR2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `C43_LS_2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `C34_LONG_3_5R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `C51_SHORT_3_5R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `C35_SHORT_HYBRID` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |

## 3. Comparativo — Perfil `reference_20_5x` (US\$ 20,00 · 5x · risco 2%)

| Scanner | Equity Atual | Ret. Líq. | Abertas | Fechados | PF | `E[R]` | Funding Real | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `C43_SHORT_2R` | US\$ 20.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `C09_SHORT_2R` | US\$ 20.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `S43_SHORT_ATR2R` | US\$ 20.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `COMBINED_1C_1O_SHORT_2R` | US\$ 20.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `S60_SHORT_ATR2R` | US\$ 20.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `S32_SHORT_ATR2R` | US\$ 20.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `C43_LS_2R` | US\$ 20.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `C34_LONG_3_5R` | US\$ 20.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `C51_SHORT_3_5R` | US\$ 20.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `C35_SHORT_HYBRID` | US\$ 20.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |

## 4. Comparativo — Perfil `reference_50_5x_1pct` (US\$ 50,00 · 5x · risco 1%)

| Scanner | Equity Atual | Ret. Líq. | Abertas | Fechados | PF | `E[R]` | Funding Real | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `C43_SHORT_2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `C09_SHORT_2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `S43_SHORT_ATR2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `COMBINED_1C_1O_SHORT_2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `S60_SHORT_ATR2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `S32_SHORT_ATR2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `C43_LS_2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `C34_LONG_3_5R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `C51_SHORT_3_5R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `C35_SHORT_HYBRID` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
