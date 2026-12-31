# Paper Trading Shadow Scanner — `E2_HTF_ONLY_SHADOW` (Read-Only)

- **Atualizado em (UTC):** `2026-12-31T16:40:20Z`
- **Último candle `2H` (clock mestre) fechado (UTC):** `2026-12-31T16:00:00Z`
- **Componentes (mesmos 2 slots globais):** `C05_LONG_HYBRID | 4H`, `S32_LS_HYBRID | 6H`, `S14_LS_2R | 6H`
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h` | **Execução:** `taker_taker`
- **Lookback 1H:** `1800h` (900x 2H, 450x 4H, 300x 6H -> SMA200/EMA200 sem NaN; puladas NaN: `0`)
- **Incompletas desc.:** `{'2H': 0, '4H': 0, '6H': 260}` | **1H desalinhadas:** `0`
- **Cron UTC:** `33 */2 * * *` | **Branch:** `paper-state/e2-htf-only-shadow`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `3`
- **SHA-256 estado:** `35b1a93198232ff610a517a52f9994a5104c5da46ac9c01937c95fd79ef6976a`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `138`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `130`

## Perfis de Observação (máx. 2 posições simultâneas, `5x`, `taker_taker`)

| Perfil (Alias) | Capital | Risco | Equity | Ret. Líq. | Abertas | Fechados | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x_1pct` | US\$ 50.00 | 1.0% | US\$ 49.99 | -0.02% | 2/2 | 0 | +0.0012 | 0.03% | 0 |
| `reference_50_5x` (`reference_50_5x_2pct`) | US\$ 50.00 | 2.0% | US\$ 49.04 | -1.92% | 1/2 | 1 | +0.0452 | 1.92% | 0 |
| `reference_20_5x` (`reference_20_5x_2pct`) | US\$ 20.00 | 2.0% | US\$ 19.99 | -0.04% | 2/2 | 0 | +0.0009 | 0.05% | 0 |

## Atribuição por Estratégia (`C05` / `S32` / `S14`)

| Perfil | Componente | Abertas | Fechados | Wins | PnL Líq. (US\$) | Funding (US\$) |
|---|---|---:|---:|---:|---:|---:|
| `reference_50_5x_1pct` | `C05_LONG_HYBRID` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x_1pct` | `S32_LS_HYBRID` | 1 | 0 | 0 | +0.0000 | -0.0008 |
| `reference_50_5x_1pct` | `S14_LS_2R` | 1 | 0 | 0 | +0.0000 | +0.0020 |
| `reference_50_5x` | `C05_LONG_HYBRID` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x` | `S32_LS_HYBRID` | 1 | 0 | 0 | +0.0000 | -0.0017 |
| `reference_50_5x` | `S14_LS_2R` | 0 | 1 | 0 | -0.9913 | +0.0469 |
| `reference_20_5x` | `C05_LONG_HYBRID` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_20_5x` | `S32_LS_HYBRID` | 1 | 0 | 0 | +0.0000 | -0.0006 |
| `reference_20_5x` | `S14_LS_2R` | 1 | 0 | 0 | +0.0000 | +0.0016 |

## Separação `LONG` vs `SHORT`

| Perfil | Lado | Abertas | Fechados | Wins | PnL Líq. (US\$) | Funding (US\$) |
|---|---|---:|---:|---:|---:|---:|
| `reference_50_5x_1pct` | `LONG` | 2 | 0 | 0 | +0.0000 | +0.0012 |
| `reference_50_5x_1pct` | `SHORT` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x` | `LONG` | 1 | 1 | 0 | -0.9913 | +0.0452 |
| `reference_50_5x` | `SHORT` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_20_5x` | `LONG` | 2 | 0 | 0 | +0.0000 | +0.0009 |
| `reference_20_5x` | `SHORT` | 0 | 0 | 0 | +0.0000 | +0.0000 |

## Sinais no último ciclo `2026-12-31T16:00:00Z` (0)

_Nenhum sinal acionado neste ciclo._
