# Paper Trading Shadow Scanner — `C43_LS_2R_CAP50` `2H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-02T02:57:30Z`
- **Último candle `2H` fechado (UTC):** `2027-01-02T02:00:00Z`
- **Estratégia / Lado:** `C43` (`LONG_AND_SHORT`)
- **Blindagem de margem:** `CAP_MARGIN_50PCT` (máx. `50%` do caixa livre por slot, sem alterar stop; aplicada no ciclo: `0`)
- **Saída:** `fixed_2_0r` (Fixo 2.0R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Cron UTC:** `49 */2 * * *` | **Branch:** `paper-state/c43-ls-cap50-2h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `3`
- **SHA-256 estado:** `93214f0e94ceca2c80ff556f2b2349ed04f321708ebd2e49244cb82c937ecd8d`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `116`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `109`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 51.25 | +2.50% | 2/2 | 4 | -0.0878 | 3.93% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.50 | +2.48% | 2/2 | 4 | -0.0351 | 3.94% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.65 | +1.29% | 2/2 | 4 | -0.0439 | 1.97% | 0 |

## Sinais no último candle `2H` (6)

| Moeda | Lado | Close | Stop Mode | ATR14 | Volume 24h (USDT) |
|---|---|---:|---|---:|---:|
| `MAGMAUSDT` | `LONG` | 3.55368 | `explicit` | 0.6864062 | 137049847 |
| `STRKUSDT` | `LONG` | 0.07197 | `explicit` | 0.00389373 | 11574896 |
| `USUSDT` | `LONG` | 0.00265 | `explicit` | 0.00020105 | 10859090 |
| `FARTCOINUSDT` | `SHORT` | 0.06662 | `explicit` | 0.0027897 | 6368123 |
| `PIEVERSEUSDT` | `LONG` | 4.26743 | `explicit` | 0.15135257 | 2157221 |
| `USELESSUSDT` | `SHORT` | 0.09432 | `explicit` | 0.00468724 | 1259075 |
