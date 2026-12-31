# Paper Trading Scanner — `COMBINED_1C_1O_SHORT_2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2026-12-31T09:37:26Z`
- **Último candle 2H fechado avaliado (UTC):** `2026-12-31T08:00:00Z`
- **Ciclos concluídos:** `13`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Regra de alocação:** máx. `2` posições globais — máx. `1` `CANDLES` (`C43_SHORT_2R` > `C09_SHORT_2R`) + máx. `1` `OSCILLATOR` (`S43_SHORT_ATR2R`)
- **Filtro / Desempate:** `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h` (`prio_C43`)
- **Universo dinâmico:** `143` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `cbf3b7f6a8271297...`

## Evolução das 3 Bancas Virtuais (1C + 1O = Máx. 2 Posições)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades (`C43/C09/S43`) | Win Rate | Max DD | Slots (`C / O`) | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 (`0/0/0`) | 0.0% | 0.00% | 1/1 + 1/1 | +0.0000 | 0.0079 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0 (`0/0/0`) | 0.0% | 0.00% | 1/1 + 1/1 | +0.0000 | 0.0039 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 (`0/0/0`) | 0.0% | 0.00% | 1/1 + 1/1 | +0.0000 | 0.0049 | 0 |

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
| 1 | `C09_SHORT_2R` | `CANDLES` | `SOXLUSDT` | 405,204,660 | 34.26 | 0.990018 |
| 2 | `C09_SHORT_2R` | `CANDLES` | `SNDKUSDT` | 39,777,553 | 85.27 | 1.0576 |
| 3 | `C43_SHORT_2R` | `CANDLES` | `TAOUSDT` | 30,801,397 | 155.28 | 5.16707 |
| 4 | `C09_SHORT_2R` | `CANDLES` | `SKHYUSDT` | 18,239,796 | 115.93 | 1.20178 |
| 5 | `C43_SHORT_2R` | `CANDLES` | `SUIUSDT` | 13,102,834 | 0.571 | 0.0104257 |
| 6 | `C09_SHORT_2R` | `CANDLES` | `DRAMUSDT` | 7,118,115 | 37.63 | 0.385672 |
| 7 | `C09_SHORT_2R` | `CANDLES` | `BTWUSDT` | 6,594,801 | 0.33313 | 0.0358284 |
| 8 | `C43_SHORT_2R` | `CANDLES` | `FIGHTUSDT` | 6,064,762 | 0.016647 | 0.00175028 |
| 9 | `C09_SHORT_2R` | `CANDLES` | `ICNTUSDT` | 5,836,652 | 0.2611 | 0.025165 |
| 10 | `C43_SHORT_2R` | `CANDLES` | `ONDOUSDT` | 5,307,662 | 0.1449 | 0.00354933 |
| 11 | `C09_SHORT_2R` | `CANDLES` | `NBISUSDT` | 5,066,350 | 87.85 | 1.19875 |
| 12 | `C09_SHORT_2R` | `CANDLES` | `MUUUSDT` | 3,257,700 | 10.925 | 0.238652 |
| 13 | `C09_SHORT_2R` | `CANDLES` | `EWYUSDT` | 3,025,192 | 124.13 | 0.78313 |
| 14 | `C09_SHORT_2R` | `CANDLES` | `SAMSUNGUSDT` | 2,747,497 | 130.01 | 1.19023 |
| 15 | `C09_SHORT_2R` | `CANDLES` | `IRENUSDT` | 2,414,627 | 13.073 | 0.261459 |
