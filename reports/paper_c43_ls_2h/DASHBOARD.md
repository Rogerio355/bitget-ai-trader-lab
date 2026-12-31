# Paper Trading Scanner — `C43_LS_2R` `2H` (Read-Only)

- **Atualizado em (UTC):** `2026-12-31T20:59:31Z`
- **Último candle `2H` fechado (UTC):** `2026-12-31T20:00:00Z`
- **Estratégia / Lado:** `C43` (`LONG_AND_SHORT`)
- **Saída:** `fixed_2_0r` (Fixo 2.0R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Cron UTC:** `35 */2 * * *` | **Branch:** `paper-state/c43-ls-2h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `10`
- **SHA-256 estado:** `f39c7f1339207c6dde6ee3b20f08c9e114146fd9714467ea14cdcfda43b30752`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES: `0`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `0`

## Perfis de Observação (máx. 2 posições simultâneas)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 39.70 | -20.60% | 2/2 | 3 | — | -0.0043 | 20.60% | 1 |
| `reference_20_5x` | US\$ 20.00 | US\$ 16.81 | -15.93% | 2/2 | 3 | — | +0.0780 | 15.93% | 1 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 44.78 | -10.43% | 2/2 | 3 | — | -0.0025 | 10.43% | 1 |

## Sinais no último candle `2H` (35)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `SOXLUSDT` | `SHORT` | 33.26 | 0.98750902 | 385506072 |
| `ZECUSDT` | `LONG` | 1028.65 | 31.35880036 | 271348063 |
| `XRPUSDT` | `SHORT` | 0.7405 | 0.00954441 | 88328258 |
| `SOXSUSDT` | `SHORT` | 42.438 | 1.00988742 | 64328887 |
| `STRKUSDT` | `LONG` | 0.074698 | 0.00405864 | 21506344 |
| `ENAUSDT` | `LONG` | 0.12181 | 0.00319995 | 20342625 |
| `PEPEUSDT` | `LONG` | 3.7314e-06 | 7e-08 | 20152052 |
| `MINAUSDT` | `LONG` | 0.04219 | 0.0020657 | 16574468 |
| `SUIUSDT` | `SHORT` | 0.5476 | 0.01108365 | 15578367 |
| `ADAUSDT` | `SHORT` | 0.124 | 0.00207029 | 13629491 |
| `REDUSDT` | `LONG` | 0.1007 | 0.00858322 | 11428044 |
| `PUMPUSDT` | `LONG` | 0.003649 | 0.00012178 | 10911638 |
| `COPPERUSDT` | `LONG` | 6.05 | 0.10515732 | 9578817 |
| `BNBUSDT` | `SHORT` | 461.69 | 4.77670496 | 6749972 |
| `APTUSDT` | `SHORT` | 0.3198 | 0.00620711 | 6450392 |
