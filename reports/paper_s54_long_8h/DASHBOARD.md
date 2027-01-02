# Paper Trading Shadow Scanner — `S54_LONG_8H` `8H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-02T10:45:12Z`
- **Último candle `8H` fechado (UTC):** `2027-01-02T08:00:00Z`
- **Estratégia / Lado:** `S54` (`LONG`)
- **Blindagem de margem:** `CAP_MARGIN_50PCT` (máx. `50%` do caixa livre por slot, sem alterar stop; aplicada no ciclo: `0`)
- **Saída:** `fixed_2_0r` (Fixo 2.0R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=8)` (lookback `720h`, incompletas desc.: `3`, 1H desalinhadas: `0`)
- **Cron UTC:** `23 */8 * * *` | **Branch:** `paper-state/s54-long-8h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `1`
- **SHA-256 estado:** `0c9e78654e38cb5ddac1d1959ffd189bee604ca86fb9b7347fefec5a95b82ff7`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `126`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `119`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | -0.01% | 1/2 | 0 | +0.0000 | 0.01% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0/2 | 0 | +0.0000 | 0.00% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0/2 | 0 | +0.0000 | 0.00% | 0 |

## Sinais no último candle `8H` (1)

| Moeda | Lado | Close | Stop Mode | ATR14 | Volume 24h (USDT) |
|---|---|---:|---|---:|---:|
| `AVNTUSDT` | `LONG` | 0.05436 | `atr` | 0.003924 | 6926722 |
