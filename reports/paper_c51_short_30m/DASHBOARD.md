# Paper Trading Scanner — `C51_SHORT_3_5R` `30m` (Read-Only)

- **Atualizado em (UTC):** `2027-01-02T06:00:13Z`
- **Último candle `30m` fechado (UTC):** `2027-01-02T06:00:00Z`
- **Estratégia / Lado:** `C51` (`SHORT`)
- **Saída:** `fixed_3_5r` (Fixo 3.5R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Cron UTC:** `07,37 * * * *` | **Branch:** `paper-state/c51-short-30m`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `16`
- **SHA-256 estado:** `011c53f45c655d2094f71cd7a50ba32192f18767bdec6a01c465ce483db4ba2e`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES: `0`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `0`

## Perfis de Observação (máx. 2 posições simultâneas)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 48.23 | -3.54% | 2/2 | 1 | — | -0.0024 | 3.54% | 1 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.96 | -0.22% | 2/2 | 0 | — | +0.0000 | 0.22% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.95 | -0.11% | 2/2 | 0 | — | +0.0000 | 0.11% | 0 |

## Sinais no último candle `30m` (3)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `GENIUSUSDT` | `SHORT` | 0.196 | 0.00197971 | 4440408 |
| `MRVLUSDT` | `SHORT` | 151.72 | 0.55134092 | 2185786 |
| `MUUUSDT` | `SHORT` | 10.026 | 0.0844806 | 1462812 |
