# Paper Trading Scanner — `C43_LS_2R` `2H` (Read-Only)

- **Atualizado em (UTC):** `2026-12-31T12:38:07Z`
- **Último candle `2H` fechado (UTC):** `2026-12-31T12:00:00Z`
- **Estratégia / Lado:** `C43` (`LONG_AND_SHORT`)
- **Saída:** `fixed_2_0r` (Fixo 2.0R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Cron UTC:** `35 */2 * * *` | **Branch:** `paper-state/c43-ls-2h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `9`
- **SHA-256 estado:** `e38f4ea44dc5b27b4b0dfd69144f6782533a08e9fd8f8572433dbeb8c8a55cef`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES: `0`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `0`

## Perfis de Observação (máx. 2 posições simultâneas)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 41.35 | -17.31% | 2/2 | 1 | — | -0.0020 | 17.31% | 1 |
| `reference_20_5x` | US\$ 20.00 | US\$ 17.08 | -14.61% | 2/2 | 2 | — | +0.0089 | 14.61% | 1 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 45.67 | -8.66% | 2/2 | 1 | — | -0.0010 | 8.66% | 1 |

## Sinais no último candle `2H` (23)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `NEARUSDT` | `LONG` | 2.6569 | 0.06304486 | 31816677 |
| `REDUSDT` | `LONG` | 0.1014 | 0.0101499 | 19378334 |
| `SUIUSDT` | `SHORT` | 0.5678 | 0.01039818 | 14651397 |
| `ALGOUSDT` | `LONG` | 0.11694 | 0.0031247 | 8439423 |
| `WLDUSDT` | `LONG` | 0.2554 | 0.00550674 | 6600918 |
| `BNBUSDT` | `SHORT` | 473.87 | 4.62098274 | 5778308 |
| `ARBUSDT` | `SHORT` | 0.0991 | 0.00190582 | 5705015 |
| `APTUSDT` | `SHORT` | 0.3351 | 0.00576439 | 5576105 |
| `XLMUSDT` | `SHORT` | 0.10895 | 0.00155636 | 5073760 |
| `ONDOUSDT` | `SHORT` | 0.1438 | 0.00329968 | 5069350 |
| `BIOUSDT` | `LONG` | 0.01418 | 0.00041544 | 2409831 |
| `OPUSDT` | `LONG` | 0.06542 | 0.00128511 | 2339126 |
| `BLESSUSDT` | `SHORT` | 0.011133 | 0.0005284 | 2295014 |
| `DASHUSDT` | `LONG` | 36.3 | 0.97203507 | 2059666 |
| `BEATUSDT` | `LONG` | 0.05316 | 0.00215394 | 2058125 |
