# Paper Trading Portfolio Shadow Scanner — `PORT_ALL_6_NOTIONAL_1_5X` (Read-Only)

- **Atualizado em (UTC):** `2027-01-02T12:07:30Z`
- **Último candle `2H` (clock mestre) fechado (UTC):** `2027-01-02T12:00:00Z`
- **Componentes (2 slots globais, `FREE_SIDE`, máx. 1/símbolo):** `C43_LS_2R (2H)`, `C05_LONG_HYBRID_SWING5 (4H)`, `S32_LS_HYBRID (6H)`, `S14_LS_2R (6H)`, `C01_LONG_8H (8H)`, `S54_LONG_8H (8H)`
- **Blindagem:** `CAP_MARGIN_50PCT` (50%) + `MAX_NOTIONAL_1_5X_EQUITY` (1.5x eq) (cap margem apl.: `2`, cap notional apl.: `3`)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `VOLUME_24H` | **Execução:** `taker_taker`
- **Lookback 1H:** `1800h` (macro 4H: `450` barras, puladas NaN: `0`)
- **Incompletas desc.:** `{'2H': 3, '4H': 3, '6H': 121, '8H': 242}` | **1H desalinhadas:** `0`
- **Cron UTC:** `53 */2 * * *` | **Branch:** `paper-state/port-all-6-notional-1-5x`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `1`
- **SHA-256 estado:** `028abb2d4848ab1b4e454313301808f0ed6d380de0d787af3ceeea51523d809c`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `128`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `121`

## Perfis de Observação (máx. 2 posições simultâneas, `5x`, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.92 | -0.16% | 2/2 | 0 | +0.0000 | 0.16% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.97 | -0.16% | 2/2 | 0 | +0.0000 | 0.16% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.94 | -0.12% | 2/2 | 0 | +0.0000 | 0.12% | 0 |

## Sinais no último candle (57)

| Componente | TF | Moeda | Lado | Close | Stop Mode | Volume 24h (USDT) |
|---|---|---|---|---:|---|---:|
| `C43_LS_2R` | `2H` | `ZECUSDT` | `LONG` | 912.14 | `explicit` | 211846772 |
| `C43_LS_2R` | `2H` | `SOXLUSDT` | `SHORT` | 31.21 | `explicit` | 139372836 |
| `S14_LS_2R` | `6H` | `CLUSDT` | `LONG` | 90.666 | `atr` | 122233698 |
| `C05_LONG_HYBRID_SWING5` | `4H` | `MAGMAUSDT` | `LONG` | 3.3818 | `swing5_cap_3atr` | 107979661 |
| `S32_LS_HYBRID` | `6H` | `HYPEUSDT` | `LONG` | 68.368 | `atr` | 58183447 |
| `C43_LS_2R` | `2H` | `ANTUSDT` | `SHORT` | 140.16 | `explicit` | 52020653 |
| `C43_LS_2R` | `2H` | `SOXSUSDT` | `LONG` | 45.111 | `explicit` | 25616627 |
| `C43_LS_2R` | `2H` | `BANANAUSDT` | `LONG` | 4.839 | `explicit` | 20279851 |
| `C43_LS_2R` | `2H` | `TAOUSDT` | `SHORT` | 146.16 | `explicit` | 18301608 |
| `C43_LS_2R` | `2H` | `SKYAIUSDT` | `SHORT` | 0.0172 | `explicit` | 15323837 |
| `C43_LS_2R` | `2H` | `KORUUSDT` | `SHORT` | 5.344 | `explicit` | 13646295 |
| `C43_LS_2R` | `2H` | `SNDKUSDT` | `SHORT` | 81.22 | `explicit` | 13243707 |
| `C43_LS_2R` | `2H` | `SUIUSDT` | `SHORT` | 0.5217 | `explicit` | 11972254 |
| `C43_LS_2R` | `2H` | `TQQQUSDT` | `SHORT` | 47.57 | `explicit` | 11668239 |
| `C43_LS_2R` | `2H` | `SPCXUSDT` | `LONG` | 150.28 | `explicit` | 11335280 |
| `C43_LS_2R` | `2H` | `USUSDT` | `SHORT` | 0.002463 | `explicit` | 10847848 |
| `C43_LS_2R` | `2H` | `STRKUSDT` | `LONG` | 0.074467 | `explicit` | 10691134 |
| `C43_LS_2R` | `2H` | `PUMPUSDT` | `LONG` | 0.003542 | `explicit` | 9618627 |
| `C43_LS_2R` | `2H` | `BTWUSDT` | `SHORT` | 0.24742 | `explicit` | 7667914 |
| `C43_LS_2R` | `2H` | `SNXXUSDT` | `LONG` | 12.751 | `explicit` | 7318602 |
