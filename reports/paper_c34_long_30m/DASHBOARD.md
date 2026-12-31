# Paper Trading Scanner — `C34_LONG_3_5R` `30m` (Read-Only)

- **Atualizado em (UTC):** `2026-12-31T11:23:54Z`
- **Último candle `30m` fechado (UTC):** `2026-12-31T11:00:00Z`
- **Estratégia / Lado:** `C34` (`LONG`)
- **Saída:** `fixed_3_5r` (Fixo 3.5R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Cron UTC:** `02,32 * * * *` | **Branch:** `paper-state/c34-long-30m`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `10`
- **SHA-256 estado:** `ea8787631e073e3ef194fde6b24d2c227274833eab73277168a40805cf819193`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES: `0`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `0`

## Perfis de Observação (máx. 2 posições simultâneas)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.94 | -0.12% | 2/2 | 0 | — | +0.0025 | 0.12% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.98 | -0.12% | 2/2 | 0 | — | +0.0009 | 0.12% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.97 | -0.06% | 2/2 | 0 | — | +0.0012 | 0.06% | 0 |

## Sinais no último candle `30m` (1)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `AEROUSDT` | `LONG` | 0.4489 | 0.00581786 | 1464363 |
