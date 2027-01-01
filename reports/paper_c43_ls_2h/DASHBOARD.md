# Paper Trading Scanner — `C43_LS_2R` `2H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-01T21:25:38Z`
- **Último candle `2H` fechado (UTC):** `2027-01-01T20:00:00Z`
- **Estratégia / Lado:** `C43` (`LONG_AND_SHORT`)
- **Saída:** `fixed_2_0r` (Fixo 2.0R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Cron UTC:** `35 */2 * * *` | **Branch:** `paper-state/c43-ls-2h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `13`
- **SHA-256 estado:** `dc962373078f861f7be3168ce7f14290ce63342a1a19a0cf63ab8829cdf0b38e`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES: `0`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `0`

## Perfis de Observação (máx. 2 posições simultâneas)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 40.88 | -18.23% | 2/2 | 7 | — | +0.0530 | 23.70% | 1 |
| `reference_20_5x` | US\$ 20.00 | US\$ 15.71 | -21.44% | 2/2 | 7 | — | +0.1341 | 21.44% | 1 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 44.19 | -11.61% | 2/2 | 7 | — | +0.0170 | 12.99% | 1 |

## Sinais no último candle `2H` (27)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `SOXLUSDT` | `SHORT` | 33.63 | 0.59095395 | 72453240 |
| `ANTUSDT` | `LONG` | 142.7 | 1.56916309 | 44226382 |
| `XRPUSDT` | `SHORT` | 0.7509 | 0.0075238 | 41288253 |
| `NEARUSDT` | `LONG` | 2.6845 | 0.06682932 | 23276856 |
| `SOXSUSDT` | `SHORT` | 42.037 | 0.63757188 | 19902104 |
| `HOMEUSDT` | `LONG` | 0.009412 | 0.00090785 | 16942443 |
| `BICOUSDT` | `LONG` | 0.00939 | 0.00061848 | 15790312 |
| `C98USDT` | `LONG` | 0.00807 | 0.00064365 | 11148706 |
| `WLDUSDT` | `SHORT` | 0.2295 | 0.00592362 | 10749811 |
| `KORUUSDT` | `SHORT` | 5.81 | 0.07420104 | 9640423 |
| `SNDKUSDT` | `SHORT` | 83.95 | 0.69370762 | 9058794 |
| `OPENAIUSDT` | `LONG` | 1394.08 | 7.42538862 | 5271973 |
| `SNXXUSDT` | `LONG` | 13.641 | 0.23079673 | 4524210 |
| `TURBOUSDT` | `LONG` | 0.000577 | 3.827e-05 | 3893913 |
| `MINAUSDT` | `LONG` | 0.04284 | 0.00161979 | 3824470 |
