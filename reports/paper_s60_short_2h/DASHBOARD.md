# Paper Trading Scanner — `S60_SHORT_ATR2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2027-01-01T23:55:13Z`
- **Último candle 2H fechado avaliado (UTC):** `2027-01-01T22:00:00Z`
- **Ciclos concluídos:** `16`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Estratégia congelada:** `S60_SHORT_ATR2R | 2H` + `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h`
- **Universo dinâmico:** `101` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `0c6dfd7b8b4f0326...`

## Evolução das 3 Bancas Virtuais (Máx. 2 Posições Simultâneas)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades | Win Rate | Max DD | Posições Abertas | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0000 | 0.0297 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0000 | 0.0116 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0000 | 0.0147 | 0 |

## Posições Abertas Atualmente

- **`reference_50_5x`** | `KORUUSDT` **SHORT** | entrada `5.69529` em `2027-01-01T22:00:00Z` | qty `5.86` | stop `5.855` | alvo `5.375` | liq `6.79594`
- **`reference_50_5x`** | `SKHYUSDT` **SHORT** | entrada `115.145` em `2027-01-01T22:00:00Z` | qty `0.57` | stop `116.69` | alvo `112.05` | liq `137.411`
- **`reference_20_5x`** | `KORUUSDT` **SHORT** | entrada `5.69529` em `2027-01-01T22:00:00Z` | qty `2.34` | stop `5.855` | alvo `5.375` | liq `6.79594`
- **`reference_20_5x`** | `SKHYUSDT` **SHORT** | entrada `115.145` em `2027-01-01T22:00:00Z` | qty `0.22` | stop `116.69` | alvo `112.05` | liq `137.411`
- **`reference_50_5x_1pct`** | `KORUUSDT` **SHORT** | entrada `5.69529` em `2027-01-01T22:00:00Z` | qty `2.93` | stop `5.855` | alvo `5.375` | liq `6.79594`
- **`reference_50_5x_1pct`** | `SKHYUSDT` **SHORT** | entrada `115.145` em `2027-01-01T22:00:00Z` | qty `0.28` | stop `116.69` | alvo `112.05` | liq `137.411`

## Sinais `S60_SHORT_ATR2R` Detectados Neste Candle 2H (Top 10 por `volume_24h`)

| Rank | Símbolo | Volume 24h (US\$) | Close 2H | ATR(14) | Last Pr | Mark Pr |
|---:|---|---:|---:|---:|---:|---:|
| 1 | `KORUUSDT` | 10,848,101 | 5.697 | 0.0797581 | 5.625 | 5.625 |
| 2 | `SKHYUSDT` | 4,581,742 | 115.18 | 0.771457 | 114.51 | 114.51 |
