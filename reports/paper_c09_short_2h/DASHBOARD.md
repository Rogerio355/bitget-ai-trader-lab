# Paper Trading Scanner — `C09_SHORT_2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2027-01-01T06:36:31Z`
- **Último candle 2H fechado avaliado (UTC):** `2027-01-01T06:00:00Z`
- **Ciclos concluídos:** `18`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Estratégia congelada:** `C09_SHORT_2R | 2H` + `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h`
- **Universo dinâmico:** `119` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `b8e6ca7b66eebd80...`

## Evolução das 3 Bancas Virtuais (Máx. 2 Posições Simultâneas)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades | Win Rate | Max DD | Posições Abertas | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0099 | 0.0161 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0039 | 0.0064 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0049 | 0.0080 | 0 |

## Posições Abertas Atualmente

- **`reference_50_5x`** | `SOXLUSDT` **SHORT** | entrada `34.2497` em `2026-12-31T08:00:00Z` | qty `0.48` | stop `36.25` | alvo `30.24` | liq `40.8711`
- **`reference_50_5x`** | `SNDKUSDT` **SHORT** | entrada `85.2444` em `2026-12-31T08:00:00Z` | qty `0.435` | stop `87.38` | alvo `80.97` | liq `101.718`
- **`reference_20_5x`** | `SOXLUSDT` **SHORT** | entrada `34.2497` em `2026-12-31T08:00:00Z` | qty `0.19` | stop `36.25` | alvo `30.24` | liq `40.8711`
- **`reference_20_5x`** | `SNDKUSDT` **SHORT** | entrada `85.2444` em `2026-12-31T08:00:00Z` | qty `0.174` | stop `87.38` | alvo `80.97` | liq `101.718`
- **`reference_50_5x_1pct`** | `SOXLUSDT` **SHORT** | entrada `34.2497` em `2026-12-31T08:00:00Z` | qty `0.24` | stop `36.25` | alvo `30.24` | liq `40.8711`
- **`reference_50_5x_1pct`** | `SNDKUSDT` **SHORT** | entrada `85.2444` em `2026-12-31T08:00:00Z` | qty `0.217` | stop `87.38` | alvo `80.97` | liq `101.718`

## Sinais `C09_SHORT_2R` Detectados Neste Candle 2H (Top 10 por `volume_24h`)

| Rank | Símbolo | Volume 24h (US\$) | Close 2H | ATR(14) | Last Pr | Mark Pr |
|---:|---|---:|---:|---:|---:|---:|
| 1 | `SOXSUSDT` | 53,718,750 | 41.275 | 0.888613 | 41.43 | 41.43 |
| 2 | `BNBUSDT` | 4,732,291 | 461.75 | 4.39359 | 463.1 | 463.1 |
| 3 | `ARBUSDT` | 4,485,153 | 0.09327 | 0.0017372 | 0.09423 | 0.09425 |
| 4 | `XLMUSDT` | 4,319,875 | 0.10571 | 0.00143275 | 0.1064 | 0.1064 |
| 5 | `POWERUSDT` | 3,360,385 | 0.09155 | 0.00567493 | 0.08742 | 0.08735 |
| 6 | `ICNTUSDT` | 2,537,739 | 0.2517 | 0.0188659 | 0.2499 | 0.2499 |
| 7 | `FILUSDT` | 1,262,899 | 0.453 | 0.0071486 | 0.4551 | 0.455 |
| 8 | `UVXYUSDT` | 1,045,750 | 16.811 | 0.256105 | 16.823 | 16.823 |
