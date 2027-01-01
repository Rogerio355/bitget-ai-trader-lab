# Paper Trading Scanner — `COMBINED_1C_1O_SHORT_2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2027-01-01T23:52:32Z`
- **Último candle 2H fechado avaliado (UTC):** `2027-01-01T22:00:00Z`
- **Ciclos concluídos:** `18`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Regra de alocação:** máx. `2` posições globais — máx. `1` `CANDLES` (`C43_SHORT_2R` > `C09_SHORT_2R`) + máx. `1` `OSCILLATOR` (`S43_SHORT_ATR2R`)
- **Filtro / Desempate:** `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h` (`prio_C43`)
- **Universo dinâmico:** `100` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `16b7f0db8e2d2350...`

## Evolução das 3 Bancas Virtuais (1C + 1O = Máx. 2 Posições)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades (`C43/C09/S43`) | Win Rate | Max DD | Slots (`C / O`) | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 (`0/0/0`) | 0.0% | 0.00% | 1/1 + 1/1 | +0.0091 | 0.0079 | 0 |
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
| 1 | `C43_SHORT_2R` | `CANDLES` | `POWERUSDT` | 5,869,846 | 0.09528 | 0.00669779 |
| 2 | `C09_SHORT_2R` | `CANDLES` | `MSTUUSDT` | 4,007,570 | 4.977 | 0.165882 |
| 3 | `C09_SHORT_2R` | `CANDLES` | `BMNRUSDT` | 2,460,397 | 12.395 | 0.211752 |
| 4 | `S43_SHORT_ATR2R` | `OSCILLATOR` | `AVAXUSDT` | 2,130,304 | 5.524 | 0.0772186 |
| 5 | `C09_SHORT_2R` | `CANDLES` | `ICNTUSDT` | 1,471,853 | 0.2459 | 0.0135959 |
| 6 | `S43_SHORT_ATR2R` | `OSCILLATOR` | `ZROUSDT` | 1,444,331 | 0.5599 | 0.0175778 |
| 7 | `S43_SHORT_ATR2R` | `OSCILLATOR` | `FETUSDT` | 1,354,915 | 0.0713 | 0.00149851 |
| 8 | `S43_SHORT_ATR2R` | `OSCILLATOR` | `LTCUSDT` | 1,293,632 | 39.8 | 0.531645 |
| 9 | `C43_SHORT_2R` | `CANDLES` | `FRAXUSDT` | 1,174,471 | 0.2571 | 0.0122664 |
