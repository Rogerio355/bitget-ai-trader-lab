# Paper Trading Scanner — `C34_LONG_3_5R` `30m` (Read-Only)

- **Atualizado em (UTC):** `2027-01-02T08:42:38Z`
- **Último candle `30m` fechado (UTC):** `2027-01-02T08:30:00Z`
- **Estratégia / Lado:** `C34` (`LONG`)
- **Saída:** `fixed_3_5r` (Fixo 3.5R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Cron UTC:** `02,32 * * * *` | **Branch:** `paper-state/c34-long-30m`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `17`
- **SHA-256 estado:** `ad9547966a1122dbb44125266e3f3a52e5e0c4e2f9a0e42824e554da859c9da6`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES: `0`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `0`

## Perfis de Observação (máx. 2 posições simultâneas)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.02 | -1.96% | 1/2 | 1 | — | +0.0077 | 1.96% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.61 | -1.95% | 1/2 | 1 | — | +0.0027 | 1.95% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.51 | -0.98% | 1/2 | 1 | — | +0.0038 | 0.98% | 0 |

## Sinais no último candle `30m` (1)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `BANUSDT` | `LONG` | 0.19716 | 0.0103187 | 25122971 |
