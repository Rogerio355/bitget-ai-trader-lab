# Paper Trading Scanner — `COMBINED_1C_1O_SHORT_2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2026-12-31T17:58:28Z`
- **Último candle 2H fechado avaliado (UTC):** `2026-12-31T16:00:00Z`
- **Ciclos concluídos:** `14`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Regra de alocação:** máx. `2` posições globais — máx. `1` `CANDLES` (`C43_SHORT_2R` > `C09_SHORT_2R`) + máx. `1` `OSCILLATOR` (`S43_SHORT_ATR2R`)
- **Filtro / Desempate:** `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h` (`prio_C43`)
- **Universo dinâmico:** `129` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `d75e089db97ffa11...`

## Evolução das 3 Bancas Virtuais (1C + 1O = Máx. 2 Posições)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades (`C43/C09/S43`) | Win Rate | Max DD | Slots (`C / O`) | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 (`0/0/0`) | 0.0% | 0.00% | 1/1 + 1/1 | +0.0024 | 0.0079 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0 (`0/0/0`) | 0.0% | 0.00% | 1/1 + 1/1 | +0.0011 | 0.0039 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 (`0/0/0`) | 0.0% | 0.00% | 1/1 + 1/1 | +0.0014 | 0.0049 | 0 |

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
| 1 | `C09_SHORT_2R` | `CANDLES` | `BTCUSDT` | 3,005,586,594 | 49621.9 | 673.569 |
| 2 | `C09_SHORT_2R` | `CANDLES` | `XRPUSDT` | 80,817,412 | 0.7438 | 0.00952429 |
| 3 | `C09_SHORT_2R` | `CANDLES` | `SUIUSDT` | 15,977,568 | 0.546 | 0.0116296 |
| 4 | `S43_SHORT_ATR2R` | `OSCILLATOR` | `SUIUSDT` | 15,977,568 | 0.546 | 0.0116296 |
| 5 | `C09_SHORT_2R` | `CANDLES` | `DOGEUSDT` | 15,583,380 | 0.04649 | 0.00070288 |
| 6 | `S43_SHORT_ATR2R` | `OSCILLATOR` | `DOGEUSDT` | 15,583,380 | 0.04649 | 0.00070288 |
| 7 | `C09_SHORT_2R` | `CANDLES` | `ADAUSDT` | 12,996,517 | 0.126 | 0.00207087 |
| 8 | `S43_SHORT_ATR2R` | `OSCILLATOR` | `ADAUSDT` | 12,996,517 | 0.126 | 0.00207087 |
| 9 | `C09_SHORT_2R` | `CANDLES` | `WLDUSDT` | 8,986,443 | 0.229 | 0.00694867 |
| 10 | `C09_SHORT_2R` | `CANDLES` | `APTUSDT` | 6,453,171 | 0.322 | 0.00646623 |
| 11 | `S43_SHORT_ATR2R` | `OSCILLATOR` | `APTUSDT` | 6,453,171 | 0.322 | 0.00646623 |
| 12 | `C09_SHORT_2R` | `CANDLES` | `ONDOUSDT` | 6,425,861 | 0.1348 | 0.00366299 |
| 13 | `C09_SHORT_2R` | `CANDLES` | `BNBUSDT` | 6,257,457 | 464.69 | 4.88896 |
| 14 | `C09_SHORT_2R` | `CANDLES` | `ARBUSDT` | 6,201,150 | 0.09424 | 0.00211624 |
| 15 | `C09_SHORT_2R` | `CANDLES` | `XLMUSDT` | 5,482,884 | 0.10634 | 0.00168829 |
