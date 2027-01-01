# Paper Trading Shadow Scanner — `C05_LONG_HYBRID_SWING5` `4H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-01T13:13:30Z`
- **Último candle `4H` fechado (UTC):** `2027-01-01T12:00:00Z`
- **Estratégia / Lado:** `C05` (`LONG`)
- **Stop estrutural:** `swing5_cap_3atr` (janela `5` barras fechadas, teto `3.0x ATR14`)
- **Saída:** `hybrid_p50_2_0r_be_trail` (Híbrido 50% 2.0R + BE + Trail 2.0x)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=4)` (lookback `1200h`, incompletas desc.: `2`, 1H desalinhadas: `0`, stop inválido desc.: `0`)
- **Cron UTC:** `41 */4 * * *` | **Branch:** `paper-state/c05-long-hybrid-swing5-4h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `3`
- **SHA-256 estado:** `2950d103b2bf95944d9b86efc46d0d232f26f129ea6fa844ebbb370a1378ef75`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `120`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `112`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.02 | -1.95% | 2/2 | 1 | — | -0.0055 | 1.95% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.63 | -1.86% | 2/2 | 1 | — | -0.0022 | 1.86% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.53 | -0.95% | 2/2 | 1 | — | -0.0028 | 0.95% | 0 |

## Sinais no último candle `4H` (1)

| Moeda | Lado | Close | Swing5 Low | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|---:|
| `SNXXUSDT` | `LONG` | 13.822 | 13.365 | 0.45819545 | 11529137 |
