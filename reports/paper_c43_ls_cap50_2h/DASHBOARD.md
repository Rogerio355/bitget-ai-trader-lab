# Paper Trading Shadow Scanner — `C43_LS_2R_CAP50` `2H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-01T22:29:21Z`
- **Último candle `2H` fechado (UTC):** `2027-01-01T22:00:00Z`
- **Estratégia / Lado:** `C43` (`LONG_AND_SHORT`)
- **Blindagem de margem:** `CAP_MARGIN_50PCT` (máx. `50%` do caixa livre por slot, sem alterar stop; aplicada no ciclo: `0`)
- **Saída:** `fixed_2_0r` (Fixo 2.0R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Cron UTC:** `49 */2 * * *` | **Branch:** `paper-state/c43-ls-cap50-2h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `2`
- **SHA-256 estado:** `876da9af760d7f50b8e7317a053afa992de929d0992a2bcda913304d05d0dc99`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `98`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `91`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 53.35 | +6.69% | 2/2 | 2 | -0.0887 | 0.12% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 21.34 | +6.69% | 2/2 | 2 | -0.0354 | 0.12% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 51.67 | +3.33% | 2/2 | 2 | -0.0443 | 0.06% | 0 |

## Sinais no último candle `2H` (3)

| Moeda | Lado | Close | Stop Mode | ATR14 | Volume 24h (USDT) |
|---|---|---:|---|---:|---:|
| `USUSDT` | `LONG` | 0.002838 | `explicit` | 0.00019796 | 10249295 |
| `POWERUSDT` | `SHORT` | 0.09528 | `explicit` | 0.00669779 | 5870656 |
| `FRAXUSDT` | `SHORT` | 0.2571 | `explicit` | 0.01226636 | 1177550 |
