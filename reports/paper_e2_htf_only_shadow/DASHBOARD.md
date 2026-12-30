# Paper Trading Shadow Scanner — `E2_HTF_ONLY_SHADOW` (Read-Only)

- **Atualizado em (UTC):** `2026-12-30T23:14:34Z`
- **Último candle `2H` (clock mestre) fechado (UTC):** `2026-12-30T22:00:00Z`
- **Componentes (mesmos 2 slots globais):** `C05_LONG_HYBRID | 4H`, `S32_LS_HYBRID | 6H`, `S14_LS_2R | 6H`
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h` | **Execução:** `taker_taker`
- **Lookback 1H:** `1800h` (900x 2H, 450x 4H, 300x 6H -> SMA200/EMA200 sem NaN; puladas NaN: `0`)
- **Incompletas desc.:** `{'2H': 139, '4H': 276, '6H': 276}` | **1H desalinhadas:** `0`
- **Cron UTC:** `33 */2 * * *` | **Branch:** `paper-state/e2-htf-only-shadow`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `1`
- **SHA-256 estado:** `41e16f9e9ef40a9b53ea607d95c26872adb703705f3e65efdf89ee2a63428baa`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `146`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `138`

## Perfis de Observação (máx. 2 posições simultâneas, `5x`, `taker_taker`)

| Perfil (Alias) | Capital | Risco | Equity | Ret. Líq. | Abertas | Fechados | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x_1pct` | US\$ 50.00 | 1.0% | US\$ 50.00 | +0.00% | 0/2 | 0 | +0.0000 | 0.00% | 0 |
| `reference_50_5x` (`reference_50_5x_2pct`) | US\$ 50.00 | 2.0% | US\$ 50.00 | +0.00% | 0/2 | 0 | +0.0000 | 0.00% | 0 |
| `reference_20_5x` (`reference_20_5x_2pct`) | US\$ 20.00 | 2.0% | US\$ 20.00 | +0.00% | 0/2 | 0 | +0.0000 | 0.00% | 0 |

## Atribuição por Estratégia (`C05` / `S32` / `S14`)

| Perfil | Componente | Abertas | Fechados | Wins | PnL Líq. (US\$) | Funding (US\$) |
|---|---|---:|---:|---:|---:|---:|
| `reference_50_5x_1pct` | `C05_LONG_HYBRID` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x_1pct` | `S32_LS_HYBRID` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x_1pct` | `S14_LS_2R` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x` | `C05_LONG_HYBRID` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x` | `S32_LS_HYBRID` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x` | `S14_LS_2R` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_20_5x` | `C05_LONG_HYBRID` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_20_5x` | `S32_LS_HYBRID` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_20_5x` | `S14_LS_2R` | 0 | 0 | 0 | +0.0000 | +0.0000 |

## Separação `LONG` vs `SHORT`

| Perfil | Lado | Abertas | Fechados | Wins | PnL Líq. (US\$) | Funding (US\$) |
|---|---|---:|---:|---:|---:|---:|
| `reference_50_5x_1pct` | `LONG` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x_1pct` | `SHORT` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x` | `LONG` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x` | `SHORT` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_20_5x` | `LONG` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_20_5x` | `SHORT` | 0 | 0 | 0 | +0.0000 | +0.0000 |

## Sinais no último ciclo `2026-12-30T22:00:00Z` (0)

_Nenhum sinal acionado neste ciclo._
