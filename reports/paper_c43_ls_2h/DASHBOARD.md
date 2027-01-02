# Paper Trading Scanner — `C43_LS_2R` `2H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-02T11:41:34Z`
- **Último candle `2H` fechado (UTC):** `2027-01-02T10:00:00Z`
- **Estratégia / Lado:** `C43` (`LONG_AND_SHORT`)
- **Saída:** `fixed_2_0r` (Fixo 2.0R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Cron UTC:** `35 */2 * * *` | **Branch:** `paper-state/c43-ls-2h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `15`
- **SHA-256 estado:** `f144ed952695a5feebcb897c3b612e057047bd7ab5dd1010593ad83f77aac52d`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES: `0`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `0`

## Perfis de Observação (máx. 2 posições simultâneas)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 42.18 | -15.65% | 2/2 | 11 | — | +0.0151 | 23.70% | 1 |
| `reference_20_5x` | US\$ 20.00 | US\$ 16.05 | -19.75% | 2/2 | 11 | — | +0.1176 | 21.44% | 1 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 44.78 | -10.44% | 2/2 | 11 | — | -0.0102 | 12.99% | 1 |

## Sinais no último candle `2H` (33)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `SOXLUSDT` | `SHORT` | 30.98 | 0.61726996 | 138405412 |
| `HYPEUSDT` | `LONG` | 67.341 | 1.21106698 | 58375792 |
| `SOXSUSDT` | `SHORT` | 45.402 | 0.70348164 | 25096212 |
| `TAOUSDT` | `SHORT` | 145.28 | 3.78146264 | 18342550 |
| `KORUUSDT` | `SHORT` | 5.287 | 0.09503116 | 13581996 |
| `SNXXUSDT` | `LONG` | 12.631 | 0.26105503 | 7283711 |
| `SKHYUSDT` | `SHORT` | 111.6 | 0.89869123 | 6438923 |
| `ARBUSDT` | `SHORT` | 0.0872 | 0.00190581 | 6269510 |
| `UNIUSDT` | `LONG` | 4.447 | 0.08693784 | 5713823 |
| `ALGOUSDT` | `LONG` | 0.10398 | 0.00246298 | 5490440 |
| `INJUSDT` | `SHORT` | 4.565 | 0.11118256 | 4154933 |
| `BMNRUSDT` | `SHORT` | 12.025 | 0.19148268 | 3638357 |
| `NBISUSDT` | `SHORT` | 81.76 | 0.85491546 | 3621311 |
| `C98USDT` | `SHORT` | 0.0073 | 0.00049779 | 3136987 |
| `DRAMUSDT` | `SHORT` | 36.13 | 0.27706912 | 3132197 |
