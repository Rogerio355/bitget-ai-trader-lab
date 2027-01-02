# Paper Trading Scanner — `S32_LS_HYBRID` `6H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-02T07:15:38Z`
- **Último candle `6H` fechado (UTC):** `2027-01-02T06:00:00Z`
- **Estratégia / Lado:** `S32` (`LONG_AND_SHORT`)
- **Saída:** `hybrid_p50_2_0r_be_trail` (Híbrido 50% 2.0R + BE + Trail 2.0x)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=6)` (lookback `1440h`, incompletas desc.: `3`, 1H desalinhadas: `0`)
- **Cron UTC:** `50 */6 * * *` | **Branch:** `paper-state/s32-ls-6h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `9`
- **SHA-256 estado:** `dbc089bece015007d53de2fac8710dbc46eb15e2ad60cd4751fad50561bb3e6d`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `121`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `114`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.74 | -0.52% | 2/2 | 1 | — | +0.0032 | 0.52% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.90 | -0.48% | 1/2 | 1 | — | +0.0011 | 0.48% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.87 | -0.25% | 1/2 | 1 | — | +0.0013 | 0.25% | 0 |

## Sinais no último candle `6H` (1)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `ATHUSDT` | `SHORT` | 0.002604 | 0.00014608 | 1731583 |
