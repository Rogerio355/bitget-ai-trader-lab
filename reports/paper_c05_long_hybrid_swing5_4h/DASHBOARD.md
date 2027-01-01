# Paper Trading Shadow Scanner — `C05_LONG_HYBRID_SWING5` `4H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-01T01:40:36Z`
- **Último candle `4H` fechado (UTC):** `2027-01-01T00:00:00Z`
- **Estratégia / Lado:** `C05` (`LONG`)
- **Stop estrutural:** `swing5_cap_3atr` (janela `5` barras fechadas, teto `3.0x ATR14`)
- **Saída:** `hybrid_p50_2_0r_be_trail` (Híbrido 50% 2.0R + BE + Trail 2.0x)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=4)` (lookback `1200h`, incompletas desc.: `0`, 1H desalinhadas: `0`, stop inválido desc.: `0`)
- **Cron UTC:** `41 */4 * * *` | **Branch:** `paper-state/c05-long-hybrid-swing5-4h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `2`
- **SHA-256 estado:** `7ddcf711a18560043e50ca85e0bcd2fa6ef2a2556f587cf55ac59d2d2b22d3f7`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `135`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `127`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.05 | -1.91% | 1/2 | 1 | — | +0.0000 | 1.91% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.64 | -1.81% | 1/2 | 1 | — | +0.0000 | 1.81% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.54 | -0.92% | 1/2 | 1 | — | +0.0000 | 0.92% | 0 |

## Sinais no último candle `4H` (1)

| Moeda | Lado | Close | Swing5 Low | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|---:|
| `VVVUSDT` | `LONG` | 34.747 | 33.891 | 1.35509811 | 2719878 |
