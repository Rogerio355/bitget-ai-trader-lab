# Paper Trading Scanner — `C43_LS_3_5R` `12H` (Read-Only)

- **Atualizado em (UTC):** `2026-12-31T20:09:43Z`
- **Último candle `12H` fechado (UTC):** `2026-12-31T12:00:00Z`
- **Estratégia / Lado:** `C43` (`LONG_AND_SHORT`)
- **Saída:** `fixed_3_5r` (Fixo 3.5R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=12)` (lookback `720h`, incompletas desc.: `0`, 1H desalinhadas: `0`)
- **Cron UTC:** `40 */12 * * *` | **Branch:** `paper-state/c43-ls-12h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `6`
- **SHA-256 estado:** `3de005ed32180cb6d684966c9b3bb930066612605628765a9ca772da41903399`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `136`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `128`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 48.02 | -3.96% | 2/2 | 2 | — | +0.0077 | 3.96% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.24 | -3.80% | 2/2 | 2 | — | +0.0031 | 3.80% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.04 | -1.92% | 2/2 | 2 | — | +0.0038 | 1.92% | 0 |

## Sinais no último candle `12H` (10)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `KORUUSDT` | `SHORT` | 5.806 | 0.39925189 | 37674450 |
| `SNDKUSDT` | `SHORT` | 85.39 | 3.23790843 | 30859615 |
| `SNXXUSDT` | `LONG` | 14.131 | 1.08233274 | 16151562 |
| `SKHYUSDT` | `SHORT` | 115.83 | 3.58756266 | 11482864 |
| `SKYAIUSDT` | `SHORT` | 0.0172 | 0.02018751 | 9489881 |
| `UNIUSDT` | `LONG` | 5.007 | 0.21904778 | 4680457 |
| `FIGHTUSDT` | `SHORT` | 0.016073 | 0.00416944 | 1577438 |
| `FRAXUSDT` | `SHORT` | 0.24473 | 0.05884199 | 1424350 |
| `PENDLEUSDT` | `SHORT` | 1.0246 | 0.05329449 | 1251182 |
| `GPROUSDT` | `LONG` | 0.7181 | 0.06179668 | 1157201 |
