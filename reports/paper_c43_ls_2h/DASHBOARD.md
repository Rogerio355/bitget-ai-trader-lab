# Paper Trading Scanner — `C43_LS_2R` `2H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-01T13:04:50Z`
- **Último candle `2H` fechado (UTC):** `2027-01-01T12:00:00Z`
- **Estratégia / Lado:** `C43` (`LONG_AND_SHORT`)
- **Saída:** `fixed_2_0r` (Fixo 2.0R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Cron UTC:** `35 */2 * * *` | **Branch:** `paper-state/c43-ls-2h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `12`
- **SHA-256 estado:** `35263d1b37f0b5c682982835bb9489e50f4163ad9ad3c9b1aad77fc3cb559b61`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES: `0`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `0`

## Perfis de Observação (máx. 2 posições simultâneas)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 39.50 | -21.00% | 2/2 | 6 | — | +0.0266 | 23.70% | 1 |
| `reference_20_5x` | US\$ 20.00 | US\$ 15.95 | -20.26% | 2/2 | 6 | — | +0.1341 | 20.26% | 1 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 43.51 | -12.99% | 2/2 | 6 | — | +0.0038 | 12.99% | 1 |

## Sinais no último candle `2H` (18)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `MAGMAUSDT` | `LONG` | 2.92769 | 0.85650178 | 162910032 |
| `SOXSUSDT` | `SHORT` | 41.781 | 0.75441278 | 42744677 |
| `HOMEUSDT` | `LONG` | 0.009143 | 0.00106006 | 27783614 |
| `SNDKUSDT` | `SHORT` | 84.5 | 0.79678449 | 25790970 |
| `TRIAUSDT` | `LONG` | 0.002968 | 0.00033129 | 25442658 |
| `RIVERUSDT` | `LONG` | 1.1201 | 0.07287977 | 8877623 |
| `ONDOUSDT` | `SHORT` | 0.139 | 0.00301501 | 6256733 |
| `NATGASUSDT` | `SHORT` | 2.678 | 0.02587542 | 4957740 |
| `BNBUSDT` | `SHORT` | 462.86 | 3.91339237 | 4291300 |
| `VVVUSDT` | `LONG` | 35.219 | 0.86772132 | 2609804 |
| `MUUUSDT` | `SHORT` | 10.693 | 0.17305144 | 2465263 |
| `LTCUSDT` | `SHORT` | 39.86 | 0.46819292 | 1803109 |
| `GPROUSDT` | `LONG` | 0.6402 | 0.02429346 | 1558795 |
| `BEATUSDT` | `LONG` | 0.05162 | 0.00194137 | 1508882 |
| `PROVEUSDT` | `SHORT` | 0.1034 | 0.00536301 | 1476001 |
