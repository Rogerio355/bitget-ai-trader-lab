# Painel Global Unificado — Scanners Paper Trading `2H` (Read-Only)

- **Gerado em (UTC):** `2026-12-28T11:22:02Z`
- **Scanners consolidados:** `6`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Fonte:** branches `paper-state/*` (sem modificar nenhum scanner individual)

## 1. Saúde Operacional dos Scanners

| Scanner | Família | Cron (UTC) | Último Candle `2H` | Ciclos | Moedas | Sinais | Forming Desc. | SHA-256 |
|---|---|---|---:|---:|---:|---:|---:|---:|
| `C43_SHORT_2R` | `CANDLES` | `5 */2 * * *` | `2026-12-28T04:00:00Z` | 8 | 117 | 0 | 0 | `FALHA` |
| `C09_SHORT_2R` | `CANDLES` | `10 */2 * * *` | `2026-12-28T08:00:00Z` | 6 | 125 | 0 | 0 | `FALHA` |
| `S43_SHORT_ATR2R` | `OSCILLATOR` | `15 */2 * * *` | `2026-12-28T06:00:00Z` | 6 | 120 | 0 | 0 | `FALHA` |
| `COMBINED_1C_1O_SHORT_2R` | `COMBINED_1C_1O` | `20 */2 * * *` | `2026-12-28T06:00:00Z` | 4 | 120 | 0 | 0 | `FALHA` |
| `S60_SHORT_ATR2R` | `ICHIMOKU` | `25 */2 * * *` | `2026-12-28T06:00:00Z` | 2 | 120 | 0 | 0 | `FALHA` |
| `S32_SHORT_ATR2R` | `MA_TRIPLE` | `30 */2 * * *` | `2026-12-28T10:00:00Z` | 1 | 126 | 0 | 0 | `FALHA` |

## 2. Comparativo — Perfil `reference_50_5x` (US\$ 50,00 · 5x · risco 2%)

| Scanner | Equity Atual | Ret. Líq. | Abertas | Fechados | PF | `E[R]` | Funding Real | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `C43_SHORT_2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `C09_SHORT_2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `S43_SHORT_ATR2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `COMBINED_1C_1O_SHORT_2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `S60_SHORT_ATR2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `S32_SHORT_ATR2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |

## 2. Comparativo — Perfil `reference_20_5x` (US\$ 20,00 · 5x · risco 2%)

| Scanner | Equity Atual | Ret. Líq. | Abertas | Fechados | PF | `E[R]` | Funding Real | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `C43_SHORT_2R` | US\$ 20.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `C09_SHORT_2R` | US\$ 20.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `S43_SHORT_ATR2R` | US\$ 20.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `COMBINED_1C_1O_SHORT_2R` | US\$ 20.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `S60_SHORT_ATR2R` | US\$ 20.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `S32_SHORT_ATR2R` | US\$ 20.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |

## 2. Comparativo — Perfil `reference_50_5x_1pct` (US\$ 50,00 · 5x · risco 1%)

| Scanner | Equity Atual | Ret. Líq. | Abertas | Fechados | PF | `E[R]` | Funding Real | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `C43_SHORT_2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `C09_SHORT_2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `S43_SHORT_ATR2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `COMBINED_1C_1O_SHORT_2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `S60_SHORT_ATR2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
| `S32_SHORT_ATR2R` | US\$ 50.00 | +0.00% | 0/2 | 0 | — | — | +0.0000 | 0.00% | 0 |
