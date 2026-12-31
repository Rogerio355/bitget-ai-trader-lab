# Paper Trading Scanner — `C43_LS_3_5R` `12H` (Read-Only)

- **Atualizado em (UTC):** `2026-12-31T07:12:15Z`
- **Último candle `12H` fechado (UTC):** `2026-12-31T00:00:00Z`
- **Estratégia / Lado:** `C43` (`LONG_AND_SHORT`)
- **Saída:** `fixed_3_5r` (Fixo 3.5R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=12)` (lookback `720h`, incompletas desc.: `2`, 1H desalinhadas: `0`)
- **Cron UTC:** `40 */12 * * *` | **Branch:** `paper-state/c43-ls-12h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `5`
- **SHA-256 estado:** `525a0a458bbcba7ce0368f828d3e9b6f5a2d14674821b91030ef96f59dee8671`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `156`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `147`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.93 | -0.14% | 2/2 | 0 | — | +0.0000 | 0.14% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.97 | -0.14% | 2/2 | 0 | — | +0.0000 | 0.14% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.97 | -0.07% | 2/2 | 0 | — | +0.0000 | 0.07% | 0 |

## Sinais no último candle `12H` (7)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `SKYAIUSDT` | `SHORT` | 0.01759 | 0.02143572 | 21405063 |
| `ZHIPUUSDT` | `SHORT` | 45.69 | 3.31404447 | 7688127 |
| `MINIMAXUSDT` | `SHORT` | 24.349 | 2.03283461 | 6588546 |
| `ICNTUSDT` | `SHORT` | 0.309 | 0.05464594 | 5900523 |
| `GRAMUSDT` | `SHORT` | 0.6904 | 0.02665574 | 1323987 |
| `OUSDT` | `SHORT` | 0.1508 | 0.06326754 | 1246106 |
| `MINIMAXHKDUSDT` | `SHORT` | 190.48 | 15.53501971 | 1008812 |
