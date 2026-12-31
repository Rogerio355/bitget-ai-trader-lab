# Paper Trading Shadow Scanner — `E2_HTF_ONLY_SHADOW` (Read-Only)

- **Atualizado em (UTC):** `2026-12-31T07:07:50Z`
- **Último candle `2H` (clock mestre) fechado (UTC):** `2026-12-31T06:00:00Z`
- **Componentes (mesmos 2 slots globais):** `C05_LONG_HYBRID | 4H`, `S32_LS_HYBRID | 6H`, `S14_LS_2R | 6H`
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h` | **Execução:** `taker_taker`
- **Lookback 1H:** `1800h` (900x 2H, 450x 4H, 300x 6H -> SMA200/EMA200 sem NaN; puladas NaN: `2`)
- **Incompletas desc.:** `{'2H': 2, '4H': 292, '6H': 2}` | **1H desalinhadas:** `0`
- **Cron UTC:** `33 */2 * * *` | **Branch:** `paper-state/e2-htf-only-shadow`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `2`
- **SHA-256 estado:** `905e99e3156416477fc9d8c84eeced81d5f7c0d7e59bed26d037e5e8b4eec6cc`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `156`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `146`

## Perfis de Observação (máx. 2 posições simultâneas, `5x`, `taker_taker`)

| Perfil (Alias) | Capital | Risco | Equity | Ret. Líq. | Abertas | Fechados | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x_1pct` | US\$ 50.00 | 1.0% | US\$ 49.99 | -0.03% | 2/2 | 0 | +0.0000 | 0.03% | 0 |
| `reference_50_5x` (`reference_50_5x_2pct`) | US\$ 50.00 | 2.0% | US\$ 49.98 | -0.03% | 2/2 | 0 | +0.0000 | 0.03% | 0 |
| `reference_20_5x` (`reference_20_5x_2pct`) | US\$ 20.00 | 2.0% | US\$ 19.99 | -0.05% | 2/2 | 0 | +0.0000 | 0.05% | 0 |

## Atribuição por Estratégia (`C05` / `S32` / `S14`)

| Perfil | Componente | Abertas | Fechados | Wins | PnL Líq. (US\$) | Funding (US\$) |
|---|---|---:|---:|---:|---:|---:|
| `reference_50_5x_1pct` | `C05_LONG_HYBRID` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x_1pct` | `S32_LS_HYBRID` | 1 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x_1pct` | `S14_LS_2R` | 1 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x` | `C05_LONG_HYBRID` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x` | `S32_LS_HYBRID` | 1 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x` | `S14_LS_2R` | 1 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_20_5x` | `C05_LONG_HYBRID` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_20_5x` | `S32_LS_HYBRID` | 1 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_20_5x` | `S14_LS_2R` | 1 | 0 | 0 | +0.0000 | +0.0000 |

## Separação `LONG` vs `SHORT`

| Perfil | Lado | Abertas | Fechados | Wins | PnL Líq. (US\$) | Funding (US\$) |
|---|---|---:|---:|---:|---:|---:|
| `reference_50_5x_1pct` | `LONG` | 2 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x_1pct` | `SHORT` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x` | `LONG` | 2 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_50_5x` | `SHORT` | 0 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_20_5x` | `LONG` | 2 | 0 | 0 | +0.0000 | +0.0000 |
| `reference_20_5x` | `SHORT` | 0 | 0 | 0 | +0.0000 | +0.0000 |

## Sinais no último ciclo `2026-12-31T06:00:00Z` (6)

| Componente | TF | Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---|---|---:|---:|---:|
| `S32_LS_HYBRID` | `6H` | `HYPEUSDT` | `LONG` | 70.01 | 1.95371777 | 40518746 |
| `S14_LS_2R` | `6H` | `ENJUSDT` | `LONG` | 0.02352 | 0.00140251 | 18298849 |
| `S14_LS_2R` | `6H` | `ICNTUSDT` | `SHORT` | 0.2772 | 0.04438405 | 5901849 |
| `S14_LS_2R` | `6H` | `KGENUSDT` | `LONG` | 0.07688 | 0.00486209 | 2547991 |
| `S14_LS_2R` | `6H` | `XPTUSDT` | `LONG` | 1427.18 | 24.27518594 | 1478134 |
| `S32_LS_HYBRID` | `6H` | `XPTUSDT` | `LONG` | 1427.18 | 24.27518594 | 1478134 |
