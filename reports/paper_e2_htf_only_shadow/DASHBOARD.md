# Paper Trading Shadow Scanner — `E2_HTF_ONLY_SHADOW` (Read-Only)

- **Atualizado em (UTC):** `2027-01-01T16:53:11Z`
- **Último candle `2H` (clock mestre) fechado (UTC):** `2027-01-01T16:00:00Z`
- **Componentes (mesmos 2 slots globais):** `C05_LONG_HYBRID | 4H`, `S32_LS_HYBRID | 6H`, `S14_LS_2R | 6H`
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h` | **Execução:** `taker_taker`
- **Lookback 1H:** `1800h` (900x 2H, 450x 4H, 300x 6H -> SMA200/EMA200 sem NaN; puladas NaN: `1`)
- **Incompletas desc.:** `{'2H': 1, '4H': 1, '6H': 190}` | **1H desalinhadas:** `0`
- **Cron UTC:** `33 */2 * * *` | **Branch:** `paper-state/e2-htf-only-shadow`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `6`
- **SHA-256 estado:** `9a61e467a6fbc67c4219f0753df05a3bf851b83f8005189ce772b06a9262df81`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `102`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `95`

## Perfis de Observação (máx. 2 posições simultâneas, `5x`, `taker_taker`)

| Perfil (Alias) | Capital | Risco | Equity | Ret. Líq. | Abertas | Fechados | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x_1pct` | US\$ 50.00 | 1.0% | US\$ 49.99 | -0.02% | 2/2 | 0 | +0.0019 | 0.03% | 0 |
| `reference_50_5x` (`reference_50_5x_2pct`) | US\$ 50.00 | 2.0% | US\$ 49.03 | -1.95% | 2/2 | 1 | +0.0398 | 1.95% | 0 |
| `reference_20_5x` (`reference_20_5x_2pct`) | US\$ 20.00 | 2.0% | US\$ 19.99 | -0.04% | 2/2 | 0 | +0.0016 | 0.05% | 0 |

## Atribuição por Estratégia (`C05` / `S32` / `S14`)

| Perfil | Componente | Abertas | Fechados | Wins | PnL Líq. (US\$) | Funding (US\$) |
|---|---|---:|---:|---:|---:|---:|
| `reference_50_5x_1pct` | `C05_LONG_HYBRID` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x_1pct` | `S32_LS_HYBRID` | 1 | 0 | 0 | +0.0000 | -0.0030 |
| `reference_50_5x_1pct` | `S14_LS_2R` | 1 | 0 | 0 | +0.0000 | +0.0050 |
| `reference_50_5x` | `C05_LONG_HYBRID` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x` | `S32_LS_HYBRID` | 2 | 0 | 0 | +0.0000 | -0.0071 |
| `reference_50_5x` | `S14_LS_2R` | 0 | 1 | 0 | -0.9913 | +0.0469 |
| `reference_20_5x` | `C05_LONG_HYBRID` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_20_5x` | `S32_LS_HYBRID` | 1 | 0 | 0 | +0.0000 | -0.0023 |
| `reference_20_5x` | `S14_LS_2R` | 1 | 0 | 0 | +0.0000 | +0.0039 |

## Separação `LONG` vs `SHORT`

| Perfil | Lado | Abertas | Fechados | Wins | PnL Líq. (US\$) | Funding (US\$) |
|---|---|---:|---:|---:|---:|---:|
| `reference_50_5x_1pct` | `LONG` | 2 | 0 | 0 | +0.0000 | +0.0019 |
| `reference_50_5x_1pct` | `SHORT` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x` | `LONG` | 2 | 1 | 0 | -0.9913 | +0.0398 |
| `reference_50_5x` | `SHORT` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_20_5x` | `LONG` | 2 | 0 | 0 | +0.0000 | +0.0016 |
| `reference_20_5x` | `SHORT` | 0 | 0 | 0 | +0.0000 | +0.0000 |

## Sinais no último ciclo `2027-01-01T16:00:00Z` (0)

_Nenhum sinal acionado neste ciclo._
