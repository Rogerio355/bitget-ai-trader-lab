# Paper Trading Scanner — `C43_LS_2R` `2H` (Read-Only)

- **Atualizado em (UTC):** `2026-12-31T02:55:46Z`
- **Último candle `2H` fechado (UTC):** `2026-12-31T02:00:00Z`
- **Estratégia / Lado:** `C43` (`LONG_AND_SHORT`)
- **Saída:** `fixed_2_0r` (Fixo 2.0R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Cron UTC:** `35 */2 * * *` | **Branch:** `paper-state/c43-ls-2h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `8`
- **SHA-256 estado:** `760d64f194a5d975d181839332e671cefb2ae3acd6b6b0ee2c2eb7fa0651bc74`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES: `0`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `0`

## Perfis de Observação (máx. 2 posições simultâneas)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.97 | -0.07% | 2/2 | 0 | — | +0.0000 | 0.07% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.96 | -0.21% | 2/2 | 0 | — | +0.0000 | 0.21% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.98 | -0.03% | 2/2 | 0 | — | +0.0000 | 0.03% | 0 |

## Sinais no último candle `2H` (13)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `MAGMAUSDT` | `LONG` | 3.89792 | 1.05472276 | 293533358 |
| `HOMEUSDT` | `LONG` | 0.013162 | 0.00117452 | 28367220 |
| `FIGHTUSDT` | `SHORT` | 0.016206 | 0.00194796 | 8323360 |
| `MUUUSDT` | `SHORT` | 11.188 | 0.24393028 | 2942680 |
| `CETUSUSDT` | `LONG` | 0.01382 | 0.00098027 | 2583902 |
| `BEATUSDT` | `LONG` | 0.05698 | 0.00224461 | 2322220 |
| `AVGOUSDT` | `LONG` | 394.36 | 2.95546848 | 2260716 |
| `MAGICUSDT` | `LONG` | 0.08457 | 0.00314792 | 1384394 |
| `CRMLUSDT` | `LONG` | 3.759 | 0.18911293 | 1321285 |
| `NDX100USDT` | `LONG` | 27548.0 | 109.7416698 | 1257057 |
| `BARDUSDT` | `LONG` | 0.1006 | 0.00364879 | 1189740 |
| `ORCLUSDT` | `LONG` | 113.55 | 0.92279404 | 1077088 |
| `IONQUSDT` | `LONG` | 34.04 | 0.68220456 | 1017735 |
