# Paper Trading Shadow Scanner — `C43_LS_2R_CAP50` `2H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-02T11:49:12Z`
- **Último candle `2H` fechado (UTC):** `2027-01-02T10:00:00Z`
- **Estratégia / Lado:** `C43` (`LONG_AND_SHORT`)
- **Blindagem de margem:** `CAP_MARGIN_50PCT` (máx. `50%` do caixa livre por slot, sem alterar stop; aplicada no ciclo: `2`)
- **Saída:** `fixed_2_0r` (Fixo 2.0R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Cron UTC:** `49 */2 * * *` | **Branch:** `paper-state/c43-ls-cap50-2h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `4`
- **SHA-256 estado:** `2be6232fdbacbe7f194c6399593b19a6708ef69edaa611fefb45752536e16336`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `129`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `122`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 52.12 | +4.25% | 2/2 | 6 | -0.0735 | 3.93% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.81 | +4.03% | 2/2 | 6 | -0.0356 | 3.94% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 51.02 | +2.03% | 2/2 | 6 | -0.0446 | 1.97% | 0 |

## Sinais no último candle `2H` (34)

| Moeda | Lado | Close | Stop Mode | ATR14 | Volume 24h (USDT) |
|---|---|---:|---|---:|---:|
| `SOXLUSDT` | `SHORT` | 30.98 | `explicit` | 0.61726996 | 138965328 |
| `HYPEUSDT` | `LONG` | 67.341 | `explicit` | 1.21106698 | 58453624 |
| `SOXSUSDT` | `SHORT` | 45.402 | `explicit` | 0.70348164 | 25223550 |
| `TAOUSDT` | `SHORT` | 145.28 | `explicit` | 3.78146264 | 18330438 |
| `KORUUSDT` | `SHORT` | 5.287 | `explicit` | 0.09503116 | 13621758 |
| `SNXXUSDT` | `LONG` | 12.631 | `explicit` | 0.26105503 | 7329332 |
| `SKHYUSDT` | `SHORT` | 111.6 | `explicit` | 0.89869123 | 6460276 |
| `ARBUSDT` | `SHORT` | 0.0872 | `explicit` | 0.00190581 | 6269707 |
| `UNIUSDT` | `LONG` | 4.447 | `explicit` | 0.08693784 | 5718611 |
| `ALGOUSDT` | `LONG` | 0.10398 | `explicit` | 0.00246298 | 5626102 |
| `INJUSDT` | `SHORT` | 4.565 | `explicit` | 0.11118256 | 4155950 |
| `NBISUSDT` | `SHORT` | 81.76 | `explicit` | 0.85491546 | 3657250 |
| `BMNRUSDT` | `SHORT` | 12.025 | `explicit` | 0.19148268 | 3649440 |
| `DRAMUSDT` | `SHORT` | 36.13 | `explicit` | 0.27706912 | 3139965 |
| `C98USDT` | `SHORT` | 0.0073 | `explicit` | 0.00049779 | 3088530 |
