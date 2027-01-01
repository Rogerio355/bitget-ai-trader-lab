# Paper Trading Scanner — `S14_LS_2R` `6H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-01T20:35:54Z`
- **Último candle `6H` fechado (UTC):** `2027-01-01T18:00:00Z`
- **Estratégia / Lado:** `S14` (`LONG_AND_SHORT`)
- **Saída:** `fixed_2_0r` (Fixo 2.0R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=6)` (lookback `1800h`, incompletas desc.: `1`, 1H desalinhadas: `0`)
- **Cron UTC:** `55 */6 * * *` | **Branch:** `paper-state/s14-ls-6h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `8`
- **SHA-256 estado:** `cc4a54073ced3a77b8e5a2f514006e5574d897e48acf3077046ad547819764d2`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `97`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `90`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.06 | -1.89% | 2/2 | 1 | — | +0.0671 | 1.89% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.99 | -0.04% | 2/2 | 0 | — | +0.0026 | 0.04% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.99 | -0.02% | 2/2 | 0 | — | +0.0034 | 0.02% | 0 |

## Sinais no último candle `6H` (3)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `POPCATUSDT` | `LONG` | 0.03141 | 0.00198415 | 9780988 |
| `POWERUSDT` | `SHORT` | 0.09601 | 0.01165295 | 5766334 |
| `PIUSDT` | `LONG` | 0.06082 | 0.00172329 | 1946176 |
