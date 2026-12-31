# Paper Trading Scanner — `C51_SHORT_3_5R` `30m` (Read-Only)

- **Atualizado em (UTC):** `2026-12-31T12:11:12Z`
- **Último candle `30m` fechado (UTC):** `2026-12-31T12:00:00Z`
- **Estratégia / Lado:** `C51` (`SHORT`)
- **Saída:** `fixed_3_5r` (Fixo 3.5R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Cron UTC:** `07,37 * * * *` | **Branch:** `paper-state/c51-short-30m`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `10`
- **SHA-256 estado:** `2b64d292fd959f6a2511fbff7623f0ea35f8afac8228c4c702f56b1420200513`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES: `0`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `0`

## Perfis de Observação (máx. 2 posições simultâneas)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | -0.01% | 1/2 | 0 | — | +0.0000 | 0.01% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0/2 | 0 | — | +0.0000 | 0.00% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0/2 | 0 | — | +0.0000 | 0.00% | 0 |

## Sinais no último candle `30m` (1)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `BTWUSDT` | `SHORT` | 0.25899 | 0.01233476 | 7969295 |
