# Paper Trading Scanner — `COMBINED_1C_1O_SHORT_2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2026-12-31T23:44:42Z`
- **Último candle 2H fechado avaliado (UTC):** `2026-12-31T22:00:00Z`
- **Ciclos concluídos:** `15`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Regra de alocação:** máx. `2` posições globais — máx. `1` `CANDLES` (`C43_SHORT_2R` > `C09_SHORT_2R`) + máx. `1` `OSCILLATOR` (`S43_SHORT_ATR2R`)
- **Filtro / Desempate:** `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h` (`prio_C43`)
- **Universo dinâmico:** `129` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `d0f7b21be6989656...`

## Evolução das 3 Bancas Virtuais (1C + 1O = Máx. 2 Posições)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades (`C43/C09/S43`) | Win Rate | Max DD | Slots (`C / O`) | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 (`0/0/0`) | 0.0% | 0.00% | 1/1 + 1/1 | +0.0029 | 0.0079 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0 (`0/0/0`) | 0.0% | 0.00% | 1/1 + 1/1 | +0.0015 | 0.0039 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 (`0/0/0`) | 0.0% | 0.00% | 1/1 + 1/1 | +0.0018 | 0.0049 | 0 |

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
| 1 | `C43_SHORT_2R` | `CANDLES` | `XRPUSDT` | 87,454,210 | 0.7414 | 0.00929124 |
| 2 | `C43_SHORT_2R` | `CANDLES` | `CLUSDT` | 22,203,082 | 80.787 | 0.775151 |
| 3 | `C43_SHORT_2R` | `CANDLES` | `NATGASUSDT` | 5,956,002 | 2.703 | 0.0361574 |
| 4 | `C43_SHORT_2R` | `CANDLES` | `ATOMUSDT` | 2,860,625 | 0.9561 | 0.0192028 |
| 5 | `C43_SHORT_2R` | `CANDLES` | `FARTCOINUSDT` | 2,716,252 | 0.06018 | 0.00202312 |
| 6 | `C43_SHORT_2R` | `CANDLES` | `ZAMAUSDT` | 2,689,693 | 0.03848 | 0.00175681 |
| 7 | `C43_SHORT_2R` | `CANDLES` | `USELESSUSDT` | 1,945,808 | 0.09827 | 0.00458333 |
| 8 | `C43_SHORT_2R` | `CANDLES` | `FETUSDT` | 1,929,537 | 0.0707 | 0.00150702 |
| 9 | `C43_SHORT_2R` | `CANDLES` | `BEATUSDT` | 1,750,170 | 0.04812 | 0.00214923 |
| 10 | `C43_SHORT_2R` | `CANDLES` | `TRUSTUSDT` | 1,659,612 | 0.06963 | 0.00530647 |
| 11 | `C43_SHORT_2R` | `CANDLES` | `MMTUSDT` | 1,232,358 | 0.1437 | 0.00443665 |
