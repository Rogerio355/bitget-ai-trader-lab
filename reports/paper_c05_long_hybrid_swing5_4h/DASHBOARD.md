# Paper Trading Shadow Scanner — `C05_LONG_HYBRID_SWING5` `4H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-02T07:09:16Z`
- **Último candle `4H` fechado (UTC):** `2027-01-02T04:00:00Z`
- **Estratégia / Lado:** `C05` (`LONG`)
- **Stop estrutural:** `swing5_cap_3atr` (janela `5` barras fechadas, teto `3.0x ATR14`)
- **Saída:** `hybrid_p50_2_0r_be_trail` (Híbrido 50% 2.0R + BE + Trail 2.0x)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=4)` (lookback `1200h`, incompletas desc.: `3`, 1H desalinhadas: `0`, stop inválido desc.: `0`)
- **Cron UTC:** `41 */4 * * *` | **Branch:** `paper-state/c05-long-hybrid-swing5-4h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `5`
- **SHA-256 estado:** `f12ff5866c42f9f6e04af86e244a41eea6833615433d01474d0bfa5bb6fdba85`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `120`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `113`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.32 | -1.35% | 1/2 | 3 | — | +0.0041 | 1.95% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.75 | -1.25% | 1/2 | 3 | — | +0.0017 | 1.86% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.68 | -0.65% | 1/2 | 3 | — | +0.0021 | 0.95% | 0 |

## Sinais no último candle `4H` (1)

| Moeda | Lado | Close | Swing5 Low | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|---:|
| `STRKUSDT` | `LONG` | 0.073323 | 0.070652 | 0.00505145 | 11042633 |
