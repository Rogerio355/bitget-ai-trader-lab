# Paper Trading Scanner — `COMBINED_1C_1O_SHORT_2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2027-01-01T07:17:02Z`
- **Último candle 2H fechado avaliado (UTC):** `2027-01-01T06:00:00Z`
- **Ciclos concluídos:** `16`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Regra de alocação:** máx. `2` posições globais — máx. `1` `CANDLES` (`C43_SHORT_2R` > `C09_SHORT_2R`) + máx. `1` `OSCILLATOR` (`S43_SHORT_ATR2R`)
- **Filtro / Desempate:** `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h` (`prio_C43`)
- **Universo dinâmico:** `117` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `58d3c396aba0a4a4...`

## Evolução das 3 Bancas Virtuais (1C + 1O = Máx. 2 Posições)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades (`C43/C09/S43`) | Win Rate | Max DD | Slots (`C / O`) | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 (`0/0/0`) | 0.0% | 0.00% | 1/1 + 1/1 | +0.0077 | 0.0079 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0 (`0/0/0`) | 0.0% | 0.00% | 1/1 + 1/1 | +0.0030 | 0.0039 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 (`0/0/0`) | 0.0% | 0.00% | 1/1 + 1/1 | +0.0037 | 0.0049 | 0 |

## Posições Abertas Atualmente

- **`reference_50_5x`** | `SOXLUSDT` **SHORT** (`C09_SHORT_2R` / `CANDLES`) | entrada `34.2497` em `2026-12-31T08:00:00Z` | qty `0.48` | stop `36.23` | alvo `30.28` | liq `40.8711`
- **`reference_50_5x`** | `BLESSUSDT` **SHORT** (`S43_SHORT_ATR2R` / `OSCILLATOR`) | entrada `0.0111067` em `2026-12-31T08:00:00Z` | qty `899.0` | stop `0.012198` | alvo `0.008924` | liq `0.0132542`
- **`reference_20_5x`** | `SOXLUSDT` **SHORT** (`C09_SHORT_2R` / `CANDLES`) | entrada `34.2497` em `2026-12-31T08:00:00Z` | qty `0.19` | stop `36.23` | alvo `30.28` | liq `40.8711`
- **`reference_20_5x`** | `PONSUSDT` **SHORT** (`S43_SHORT_ATR2R` / `OSCILLATOR`) | entrada `0.118414` em `2026-12-31T08:00:00Z` | qty `55.0` | stop `0.12536` | alvo `0.10452` | liq `0.141301`
- **`reference_50_5x_1pct`** | `SOXLUSDT` **SHORT** (`C09_SHORT_2R` / `CANDLES`) | entrada `34.2497` em `2026-12-31T08:00:00Z` | qty `0.24` | stop `36.23` | alvo `30.28` | liq `40.8711`
- **`reference_50_5x_1pct`** | `PONSUSDT` **SHORT** (`S43_SHORT_ATR2R` / `OSCILLATOR`) | entrada `0.118414` em `2026-12-31T08:00:00Z` | qty `69.0` | stop `0.12536` | alvo `0.10452` | liq `0.141301`

## Sinais Detectados Neste Candle 2H (Top 15 por `volume_24h`, `prio_C43`)

| Rank | Braço | Família | Símbolo | Volume 24h (US\$) | Close 2H | ATR(14) |
|---:|---|---|---|---:|---:|---:|
| 1 | `C43_SHORT_2R` | `CANDLES` | `BTCUSDT` | 1,815,878,062 | 49144 | 566.236 |
| 2 | `C43_SHORT_2R` | `CANDLES` | `XRPUSDT` | 63,414,420 | 0.7399 | 0.00818942 |
| 3 | `C09_SHORT_2R` | `CANDLES` | `SOXSUSDT` | 53,718,750 | 41.275 | 0.869846 |
| 4 | `C43_SHORT_2R` | `CANDLES` | `CLUSDT` | 27,190,002 | 80.852 | 0.66019 |
| 5 | `C43_SHORT_2R` | `CANDLES` | `TAOUSDT` | 17,608,287 | 153.2 | 4.06308 |
| 6 | `C43_SHORT_2R` | `CANDLES` | `SUIUSDT` | 11,687,220 | 0.5491 | 0.0101532 |
| 7 | `C43_SHORT_2R` | `CANDLES` | `DOGEUSDT` | 9,732,289 | 0.04599 | 0.00059922 |
| 8 | `C43_SHORT_2R` | `CANDLES` | `ADAUSDT` | 9,383,236 | 0.124 | 0.00188342 |
| 9 | `C43_SHORT_2R` | `CANDLES` | `MSTUUSDT` | 5,167,331 | 5.2823 | 0.176042 |
| 10 | `C09_SHORT_2R` | `CANDLES` | `BNBUSDT` | 4,732,291 | 461.75 | 4.38395 |
| 11 | `C09_SHORT_2R` | `CANDLES` | `ARBUSDT` | 4,485,153 | 0.09327 | 0.00173721 |
| 12 | `C43_SHORT_2R` | `CANDLES` | `APTUSDT` | 4,478,470 | 0.3195 | 0.00541334 |
| 13 | `C43_SHORT_2R` | `CANDLES` | `XLMUSDT` | 4,319,875 | 0.10571 | 0.00143352 |
| 14 | `C09_SHORT_2R` | `CANDLES` | `XLMUSDT` | 4,319,875 | 0.10571 | 0.00143352 |
| 15 | `C09_SHORT_2R` | `CANDLES` | `POWERUSDT` | 3,360,385 | 0.09155 | 0.00567041 |
