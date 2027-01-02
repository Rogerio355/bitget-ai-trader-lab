# Paper Trading Shadow Scanner — `E2_HTF_ONLY_SHADOW` (Read-Only)

- **Atualizado em (UTC):** `2027-01-02T06:58:02Z`
- **Último candle `2H` (clock mestre) fechado (UTC):** `2027-01-02T06:00:00Z`
- **Componentes (mesmos 2 slots globais):** `C05_LONG_HYBRID | 4H`, `S32_LS_HYBRID | 6H`, `S14_LS_2R | 6H`
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h` | **Execução:** `taker_taker`
- **Lookback 1H:** `1800h` (900x 2H, 450x 4H, 300x 6H -> SMA200/EMA200 sem NaN; puladas NaN: `3`)
- **Incompletas desc.:** `{'2H': 3, '4H': 228, '6H': 3}` | **1H desalinhadas:** `0`
- **Cron UTC:** `33 */2 * * *` | **Branch:** `paper-state/e2-htf-only-shadow`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `8`
- **SHA-256 estado:** `6e888d11a7334196b381ac8e573ea5d143e1f2f95cb2cc0bf01648efeaadb4fc`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `121`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `114`

## Perfis de Observação (máx. 2 posições simultâneas, `5x`, `taker_taker`)

| Perfil (Alias) | Capital | Risco | Equity | Ret. Líq. | Abertas | Fechados | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x_1pct` | US\$ 50.00 | 1.0% | US\$ 49.99 | -0.02% | 2/2 | 0 | +0.0013 | 0.03% | 0 |
| `reference_50_5x` (`reference_50_5x_2pct`) | US\$ 50.00 | 2.0% | US\$ 48.05 | -3.89% | 2/2 | 2 | +0.0369 | 3.89% | 0 |
| `reference_20_5x` (`reference_20_5x_2pct`) | US\$ 20.00 | 2.0% | US\$ 19.99 | -0.04% | 2/2 | 0 | +0.0011 | 0.05% | 0 |

## Atribuição por Estratégia (`C05` / `S32` / `S14`)

| Perfil | Componente | Abertas | Fechados | Wins | PnL Líq. (US\$) | Funding (US\$) |
|---|---|---:|---:|---:|---:|---:|
| `reference_50_5x_1pct` | `C05_LONG_HYBRID` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x_1pct` | `S32_LS_HYBRID` | 1 | 0 | 0 | +0.0000 | -0.0037 |
| `reference_50_5x_1pct` | `S14_LS_2R` | 1 | 0 | 0 | +0.0000 | +0.0050 |
| `reference_50_5x` | `C05_LONG_HYBRID` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x` | `S32_LS_HYBRID` | 1 | 1 | 0 | -0.9550 | -0.0100 |
| `reference_50_5x` | `S14_LS_2R` | 1 | 1 | 0 | -0.9913 | +0.0469 |
| `reference_20_5x` | `C05_LONG_HYBRID` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_20_5x` | `S32_LS_HYBRID` | 1 | 0 | 0 | +0.0000 | -0.0027 |
| `reference_20_5x` | `S14_LS_2R` | 1 | 0 | 0 | +0.0000 | +0.0039 |

## Separação `LONG` vs `SHORT`

| Perfil | Lado | Abertas | Fechados | Wins | PnL Líq. (US\$) | Funding (US\$) |
|---|---|---:|---:|---:|---:|---:|
| `reference_50_5x_1pct` | `LONG` | 2 | 0 | 0 | +0.0000 | +0.0013 |
| `reference_50_5x_1pct` | `SHORT` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x` | `LONG` | 2 | 2 | 0 | -1.9462 | +0.0369 |
| `reference_50_5x` | `SHORT` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_20_5x` | `LONG` | 2 | 0 | 0 | +0.0000 | +0.0011 |
| `reference_20_5x` | `SHORT` | 0 | 0 | 0 | +0.0000 | +0.0000 |

## Sinais no último ciclo `2027-01-02T06:00:00Z` (3)

| Componente | TF | Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---|---|---:|---:|---:|
| `S14_LS_2R` | `6H` | `BZUSDT` | `LONG` | 96.939 | 1.54174506 | 18980834 |
| `S32_LS_HYBRID` | `6H` | `ATHUSDT` | `SHORT` | 0.002604 | 0.00014608 | 1709472 |
| `S32_LS_HYBRID` | `6H` | `SPELLUSDT` | `SHORT` | 4.677e-05 | 2.29e-06 | 1002025 |
