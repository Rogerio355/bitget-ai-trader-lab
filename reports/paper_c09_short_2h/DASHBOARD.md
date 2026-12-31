# Paper Trading Scanner — `C09_SHORT_2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2026-12-31T17:50:40Z`
- **Último candle 2H fechado avaliado (UTC):** `2026-12-31T16:00:00Z`
- **Ciclos concluídos:** `16`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Estratégia congelada:** `C09_SHORT_2R | 2H` + `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h`
- **Universo dinâmico:** `129` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `03d86115a975e25b...`

## Evolução das 3 Bancas Virtuais (Máx. 2 Posições Simultâneas)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades | Win Rate | Max DD | Posições Abertas | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0037 | 0.0161 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0015 | 0.0064 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0018 | 0.0080 | 0 |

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
| 1 | `BTCUSDT` | 3,005,586,594 | 49621.9 | 676.403 | 49089.3 | 49089.3 |
| 2 | `XRPUSDT` | 80,817,412 | 0.7438 | 0.00956358 | 0.7342 | 0.7342 |
| 3 | `SUIUSDT` | 15,977,568 | 0.546 | 0.0116696 | 0.5409 | 0.5409 |
| 4 | `DOGEUSDT` | 15,583,380 | 0.04649 | 0.00070628 | 0.04594 | 0.04594 |
| 5 | `ADAUSDT` | 12,996,517 | 0.126 | 0.00207542 | 0.1235 | 0.1235 |
| 6 | `WLDUSDT` | 8,986,443 | 0.229 | 0.00695701 | 0.2231 | 0.2231 |
| 7 | `APTUSDT` | 6,453,171 | 0.322 | 0.0064857 | 0.3179 | 0.318 |
| 8 | `ONDOUSDT` | 6,425,861 | 0.1348 | 0.00367666 | 0.1322 | 0.1322 |
| 9 | `BNBUSDT` | 6,257,457 | 464.69 | 4.91216 | 460.69 | 460.72 |
| 10 | `ARBUSDT` | 6,201,150 | 0.09424 | 0.00212194 | 0.09343 | 0.09343 |
