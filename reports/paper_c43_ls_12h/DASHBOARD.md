# Paper Trading Scanner — `C43_LS_3_5R` `12H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-01T20:24:08Z`
- **Último candle `12H` fechado (UTC):** `2027-01-01T12:00:00Z`
- **Estratégia / Lado:** `C43` (`LONG_AND_SHORT`)
- **Saída:** `fixed_3_5r` (Fixo 3.5R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=12)` (lookback `720h`, incompletas desc.: `1`, 1H desalinhadas: `0`)
- **Cron UTC:** `40 */12 * * *` | **Branch:** `paper-state/c43-ls-12h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `8`
- **SHA-256 estado:** `f03013baad93a14ef5e11d2fb7dfd7c52c46c60ed1c6e6af3db07e61b5248d94`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `97`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `90`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 47.08 | -5.83% | 2/2 | 3 | — | +0.0155 | 5.84% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 18.86 | -5.68% | 2/2 | 3 | — | +0.0062 | 5.69% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 48.56 | -2.88% | 2/2 | 3 | — | +0.0078 | 2.88% | 0 |

## Sinais no último candle `12H` (38)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `BTCUSDT` | `SHORT` | 49442.3 | 1588.19910804 | 1180807837 |
| `SOXLUSDT` | `SHORT` | 33.84 | 2.73769691 | 108318596 |
| `ANTUSDT` | `LONG` | 142.93 | 5.71651523 | 46938263 |
| `CLUSDT` | `SHORT` | 80.817 | 1.42409774 | 33772299 |
| `SOXSUSDT` | `SHORT` | 41.781 | 2.58495442 | 23400472 |
| `KORUUSDT` | `SHORT` | 5.839 | 0.37904844 | 12336716 |
| `TAOUSDT` | `SHORT` | 154.0 | 9.37182822 | 10636542 |
| `SNDKUSDT` | `SHORT` | 84.5 | 3.10934355 | 10384129 |
| `BTWUSDT` | `SHORT` | 0.28966 | 0.26196383 | 9862776 |
| `SPCXUSDT` | `LONG` | 153.77 | 3.20377833 | 9411842 |
| `PEPEUSDT` | `LONG` | 3.7266e-06 | 1.6e-07 | 8682058 |
| `PUMPUSDT` | `LONG` | 0.003683 | 0.00022089 | 7672606 |
| `DOGEUSDT` | `SHORT` | 0.04651 | 0.0017314 | 6007231 |
| `OPENAIUSDT` | `LONG` | 1393.31 | 34.34120527 | 5888379 |
| `BZUSDT` | `LONG` | 90.143 | 1.48339873 | 5299040 |
