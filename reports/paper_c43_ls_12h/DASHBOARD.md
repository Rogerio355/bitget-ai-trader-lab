# Paper Trading Scanner — `C43_LS_3_5R` `12H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-01T07:33:08Z`
- **Último candle `12H` fechado (UTC):** `2027-01-01T00:00:00Z`
- **Estratégia / Lado:** `C43` (`LONG_AND_SHORT`)
- **Saída:** `fixed_3_5r` (Fixo 3.5R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=12)` (lookback `720h`, incompletas desc.: `1`, 1H desalinhadas: `0`)
- **Cron UTC:** `40 */12 * * *` | **Branch:** `paper-state/c43-ls-12h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `7`
- **SHA-256 estado:** `7f2fdc504d7df1fbcd066eab90230bbfad138c67fb49aa98912315842f41d2ae`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `124`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `116`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 47.08 | -5.84% | 2/2 | 3 | — | +0.0107 | 5.84% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 18.86 | -5.69% | 2/2 | 3 | — | +0.0043 | 5.69% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 48.56 | -2.88% | 2/2 | 3 | — | +0.0054 | 2.88% | 0 |

## Sinais no último candle `12H` (5)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `TAOUSDT` | `SHORT` | 156.26 | 9.72310054 | 17624760 |
| `SKYAIUSDT` | `SHORT` | 0.01682 | 0.0189069 | 6648520 |
| `INITUSDT` | `LONG` | 0.18566 | 0.03239474 | 2745317 |
| `BLESSUSDT` | `SHORT` | 0.011018 | 0.00126021 | 1241855 |
| `TRUSTUSDT` | `LONG` | 0.07008 | 0.01141119 | 1092245 |
