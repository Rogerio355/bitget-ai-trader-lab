# Paper Trading Scanner — `COMBINED_1C_1O_SHORT_2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2027-01-02T06:48:47Z`
- **Último candle 2H fechado avaliado (UTC):** `2027-01-02T06:00:00Z`
- **Ciclos concluídos:** `19`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Regra de alocação:** máx. `2` posições globais — máx. `1` `CANDLES` (`C43_SHORT_2R` > `C09_SHORT_2R`) + máx. `1` `OSCILLATOR` (`S43_SHORT_ATR2R`)
- **Filtro / Desempate:** `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h` (`prio_C43`)
- **Universo dinâmico:** `114` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `cf47642fcf320329...`

## Evolução das 3 Bancas Virtuais (1C + 1O = Máx. 2 Posições)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades (`C43/C09/S43`) | Win Rate | Max DD | Slots (`C / O`) | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 51.95 | +3.91% | 1 (`0/0/1`) | 100.0% | 0.00% | 1/1 + 0/1 | +0.0013 | 0.0211 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0 (`0/0/0`) | 0.0% | 0.00% | 1/1 + 1/1 | +0.0014 | 0.0039 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 (`0/0/0`) | 0.0% | 0.00% | 1/1 + 1/1 | +0.0017 | 0.0049 | 0 |

## Posições Abertas Atualmente

- **`reference_50_5x`** | `SOXLUSDT` **SHORT** (`C09_SHORT_2R` / `CANDLES`) | entrada `34.2497` em `2026-12-31T08:00:00Z` | qty `0.48` | stop `36.23` | alvo `30.28` | liq `40.8711`
- **`reference_20_5x`** | `SOXLUSDT` **SHORT** (`C09_SHORT_2R` / `CANDLES`) | entrada `34.2497` em `2026-12-31T08:00:00Z` | qty `0.19` | stop `36.23` | alvo `30.28` | liq `40.8711`
- **`reference_20_5x`** | `PONSUSDT` **SHORT** (`S43_SHORT_ATR2R` / `OSCILLATOR`) | entrada `0.118414` em `2026-12-31T08:00:00Z` | qty `55.0` | stop `0.12536` | alvo `0.10452` | liq `0.141301`
- **`reference_50_5x_1pct`** | `SOXLUSDT` **SHORT** (`C09_SHORT_2R` / `CANDLES`) | entrada `34.2497` em `2026-12-31T08:00:00Z` | qty `0.24` | stop `36.23` | alvo `30.28` | liq `40.8711`
- **`reference_50_5x_1pct`** | `PONSUSDT` **SHORT** (`S43_SHORT_ATR2R` / `OSCILLATOR`) | entrada `0.118414` em `2026-12-31T08:00:00Z` | qty `69.0` | stop `0.12536` | alvo `0.10452` | liq `0.141301`

## Sinais Detectados Neste Candle 2H (Top 15 por `volume_24h`, `prio_C43`)

| Rank | Braço | Família | Símbolo | Volume 24h (US\$) | Close 2H | ATR(14) |
|---:|---|---|---|---:|---:|---:|
| 1 | `C43_SHORT_2R` | `CANDLES` | `MINAUSDT` | 2,740,651 | 0.03735 | 0.00163416 |
| 2 | `C43_SHORT_2R` | `CANDLES` | `QNTUSDT` | 2,566,623 | 116.2 | 3.36089 |
| 3 | `C09_SHORT_2R` | `CANDLES` | `QNTUSDT` | 2,566,623 | 116.2 | 3.36089 |
| 4 | `C43_SHORT_2R` | `CANDLES` | `ICNTUSDT` | 1,993,483 | 0.2335 | 0.0134477 |
| 5 | `C09_SHORT_2R` | `CANDLES` | `LDOUSDT` | 1,408,057 | 0.2047 | 0.00439266 |
| 6 | `C09_SHORT_2R` | `CANDLES` | `ZAMAUSDT` | 1,173,903 | 0.03305 | 0.00154414 |
| 7 | `C09_SHORT_2R` | `CANDLES` | `TLMUSDT` | 1,123,264 | 0.000729 | 2.66e-05 |
