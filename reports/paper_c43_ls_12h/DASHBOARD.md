# Paper Trading Scanner — `C43_LS_3_5R` `12H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-02T06:59:46Z`
- **Último candle `12H` fechado (UTC):** `2027-01-02T00:00:00Z`
- **Estratégia / Lado:** `C43` (`LONG_AND_SHORT`)
- **Saída:** `fixed_3_5r` (Fixo 3.5R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=12)` (lookback `720h`, incompletas desc.: `3`, 1H desalinhadas: `0`)
- **Cron UTC:** `40 */12 * * *` | **Branch:** `paper-state/c43-ls-12h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `9`
- **SHA-256 estado:** `8e04360bb4426d8c3ec2b5068ac658e0e0897a7194044e7592b140ab606ede90`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `121`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `114`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 47.08 | -5.84% | 2/2 | 3 | — | +0.0128 | 5.84% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 18.86 | -5.69% | 2/2 | 3 | — | +0.0051 | 5.69% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 48.56 | -2.88% | 2/2 | 3 | — | +0.0064 | 2.88% | 0 |

## Sinais no último candle `12H` (5)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `MAGMAUSDT` | `LONG` | 3.5002 | 1.0657067 | 126052041 |
| `BTWUSDT` | `SHORT` | 0.27919 | 0.24753457 | 7902670 |
| `HOMEUSDT` | `LONG` | 0.009036 | 0.00200069 | 7725938 |
| `ICNTUSDT` | `SHORT` | 0.2407 | 0.05068279 | 2004478 |
| `FIGHTUSDT` | `SHORT` | 0.015133 | 0.00361419 | 1478941 |
