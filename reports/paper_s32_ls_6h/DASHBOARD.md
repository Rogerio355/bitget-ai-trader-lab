# Paper Trading Scanner — `S32_LS_HYBRID` `6H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-01T07:43:12Z`
- **Último candle `6H` fechado (UTC):** `2027-01-01T06:00:00Z`
- **Estratégia / Lado:** `S32` (`LONG_AND_SHORT`)
- **Saída:** `hybrid_p50_2_0r_be_trail` (Híbrido 50% 2.0R + BE + Trail 2.0x)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=6)` (lookback `1440h`, incompletas desc.: `1`, 1H desalinhadas: `0`)
- **Cron UTC:** `50 */6 * * *` | **Branch:** `paper-state/s32-ls-6h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `7`
- **SHA-256 estado:** `60b1943a5bd805321da757e77c9d510dc4a264bcf81e4571c0e240b14d5494a1`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `125`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `117`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.98 | -0.04% | 2/2 | 0 | — | +0.0054 | 0.05% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.99 | -0.04% | 2/2 | 0 | — | +0.0020 | 0.05% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.99 | -0.02% | 2/2 | 0 | — | +0.0024 | 0.03% | 0 |

## Sinais no último candle `6H` (3)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `ZECUSDT` | `LONG` | 1008.61 | 47.33497042 | 207140557 |
| `VVVUSDT` | `LONG` | 35.299 | 1.57285282 | 2854260 |
| `BMNRUSDT` | `SHORT` | 12.721 | 0.42005094 | 1450622 |
