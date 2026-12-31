# Paper Trading Shadow Scanner — `C05_LONG_HYBRID_SWING5` `4H` (Read-Only)

- **Atualizado em (UTC):** `2026-12-31T20:55:04Z`
- **Último candle `4H` fechado (UTC):** `2026-12-31T20:00:00Z`
- **Estratégia / Lado:** `C05` (`LONG`)
- **Stop estrutural:** `swing5_cap_3atr` (janela `5` barras fechadas, teto `3.0x ATR14`)
- **Saída:** `hybrid_p50_2_0r_be_trail` (Híbrido 50% 2.0R + BE + Trail 2.0x)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=4)` (lookback `1200h`, incompletas desc.: `0`, 1H desalinhadas: `0`, stop inválido desc.: `0`)
- **Cron UTC:** `41 */4 * * *` | **Branch:** `paper-state/c05-long-hybrid-swing5-4h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `1`
- **SHA-256 estado:** `19b39cf678352b00b1264ea48806ead08f4b95a3d1fa07b24638a370bd7f5555`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `138`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `130`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.93 | -0.14% | 1/2 | 0 | — | +0.0000 | 0.14% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.97 | -0.13% | 1/2 | 0 | — | +0.0000 | 0.13% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.97 | -0.07% | 1/2 | 0 | — | +0.0000 | 0.07% | 0 |

## Sinais no último candle `4H` (1)

| Moeda | Lado | Close | Swing5 Low | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|---:|
| `AVGOUSDT` | `LONG` | 388.47 | 385.95 | 4.16960806 | 1860905 |
