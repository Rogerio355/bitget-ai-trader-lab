# Paper Trading Scanner — `C43_SHORT_2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2027-01-02T11:17:57Z`
- **Último candle 2H fechado avaliado (UTC):** `2027-01-02T10:00:00Z`
- **Ciclos concluídos:** `24`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Estratégia congelada:** `C43_SHORT_2R | 2H` + `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h`
- **Universo dinâmico:** `119` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `fca5233901253082...`

## Evolução das 3 Bancas Virtuais (Máx. 2 Posições Simultâneas)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades | Win Rate | Max DD | Posições Abertas | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 51.89 | +3.78% | 1 | 100.0% | 0.00% | 2/2 | +0.0022 | 0.0435 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 21.50 | +7.50% | 2 | 100.0% | 0.00% | 2/2 | +0.0025 | 0.0374 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 51.88 | +3.76% | 2 | 100.0% | 0.00% | 2/2 | +0.0036 | 0.0444 | 0 |

## Posições Abertas Atualmente

- **`reference_50_5x`** | `CETUSUSDT` **SHORT** | entrada `0.0138158` em `2026-12-31T02:00:00Z` | qty `503.0` | stop `0.01578` | alvo `0.00988` | liq `0.0164917`
- **`reference_50_5x`** | `FARTCOINUSDT` **SHORT** | entrada `0.0666` em `2027-01-02T02:00:00Z` | qty `181.5` | stop `0.07219` | alvo `0.05542` | liq `0.0794749`
- **`reference_20_5x`** | `FARTCOINUSDT` **SHORT** | entrada `0.0666` em `2027-01-02T02:00:00Z` | qty `75.2` | stop `0.07219` | alvo `0.05542` | liq `0.0794749`
- **`reference_20_5x`** | `SOXLUSDT` **SHORT** | entrada `30.9707` em `2027-01-02T10:00:00Z` | qty `0.33` | stop `32.18` | alvo `28.55` | liq `36.957`
- **`reference_50_5x_1pct`** | `FARTCOINUSDT` **SHORT** | entrada `0.0666` em `2027-01-02T02:00:00Z` | qty `90.7` | stop `0.07219` | alvo `0.05542` | liq `0.0794749`
- **`reference_50_5x_1pct`** | `USELESSUSDT` **SHORT** | entrada `0.0942917` em `2027-01-02T02:00:00Z` | qty `54.0` | stop `0.10362` | alvo `0.07563` | liq `0.112518`

## Sinais `C43_SHORT_2R` Detectados Neste Candle 2H (Top 10 por `volume_24h`)

| Rank | Símbolo | Volume 24h (US\$) | Close 2H | ATR(14) | Last Pr | Mark Pr |
|---:|---|---:|---:|---:|---:|---:|
| 1 | `SOXLUSDT` | 136,060,524 | 30.98 | 0.603781 | 31.13 | 31.12 |
| 2 | `SOXSUSDT` | 24,563,712 | 45.402 | 0.699484 | 45.196 | 45.214 |
| 3 | `TAOUSDT` | 18,967,645 | 145.28 | 3.81361 | 145.29 | 145.29 |
| 4 | `KORUUSDT` | 13,668,601 | 5.287 | 0.0934249 | 5.326 | 5.325 |
| 5 | `SKHYUSDT` | 6,394,030 | 111.6 | 0.896647 | 111.97 | 111.98 |
| 6 | `ARBUSDT` | 6,244,844 | 0.0872 | 0.0018994 | 0.0878 | 0.0878 |
| 7 | `UNIUSDT` | 4,678,784 | 4.447 | 0.0861023 | 4.478 | 4.478 |
| 8 | `INJUSDT` | 4,126,674 | 4.565 | 0.110996 | 4.558 | 4.558 |
| 9 | `BMNRUSDT` | 3,633,740 | 12.025 | 0.191839 | 12.111 | 12.111 |
| 10 | `NBISUSDT` | 3,533,486 | 81.76 | 0.863202 | 82.06 | 82.06 |
