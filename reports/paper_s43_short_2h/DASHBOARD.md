# Paper Trading Scanner — `S43_SHORT_ATR2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2026-12-31T17:56:10Z`
- **Último candle 2H fechado avaliado (UTC):** `2026-12-31T16:00:00Z`
- **Ciclos concluídos:** `16`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Estratégia congelada:** `S43_SHORT_ATR2R | 2H` + `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h`
- **Universo dinâmico:** `129` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `2a8de25bf556e21b...`

## Evolução das 3 Bancas Virtuais (Máx. 2 Posições Simultâneas)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades | Win Rate | Max DD | Posições Abertas | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0025 | 0.0079 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0006 | 0.0046 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0008 | 0.0058 | 0 |

## Posições Abertas Atualmente

- **`reference_50_5x`** | `BLESSUSDT` **SHORT** | entrada `0.0111067` em `2026-12-31T08:00:00Z` | qty `899.0` | stop `0.012198` | alvo `0.008924` | liq `0.0132542`
- **`reference_50_5x`** | `PONSUSDT` **SHORT** | entrada `0.118414` em `2026-12-31T08:00:00Z` | qty `139.0` | stop `0.12536` | alvo `0.10452` | liq `0.141301`
- **`reference_20_5x`** | `PONSUSDT` **SHORT** | entrada `0.118414` em `2026-12-31T08:00:00Z` | qty `55.0` | stop `0.12536` | alvo `0.10452` | liq `0.141301`
- **`reference_20_5x`** | `SUIUSDT` **SHORT** | entrada `0.545836` em `2026-12-31T16:00:00Z` | qty `16.4` | stop `0.5691` | alvo `0.4993` | liq `0.651313`
- **`reference_50_5x_1pct`** | `PONSUSDT` **SHORT** | entrada `0.118414` em `2026-12-31T08:00:00Z` | qty `69.0` | stop `0.12536` | alvo `0.10452` | liq `0.141301`
- **`reference_50_5x_1pct`** | `SUIUSDT` **SHORT** | entrada `0.545836` em `2026-12-31T16:00:00Z` | qty `20.5` | stop `0.5691` | alvo `0.4993` | liq `0.651313`

## Sinais `S43_SHORT_ATR2R` Detectados Neste Candle 2H (Top 10 por `volume_24h`)

| Rank | Símbolo | Volume 24h (US\$) | Close 2H | ATR(14) | Last Pr | Mark Pr |
|---:|---|---:|---:|---:|---:|---:|
| 1 | `SUIUSDT` | 15,977,568 | 0.546 | 0.0116296 | 0.5417 | 0.5418 |
| 2 | `DOGEUSDT` | 15,583,380 | 0.04649 | 0.00070288 | 0.04589 | 0.04589 |
| 3 | `ADAUSDT` | 12,996,517 | 0.126 | 0.00207087 | 0.1232 | 0.1232 |
| 4 | `APTUSDT` | 6,453,171 | 0.322 | 0.00646623 | 0.3176 | 0.3177 |
| 5 | `LTCUSDT` | 4,274,536 | 40.42 | 0.591406 | 39.95 | 39.95 |
| 6 | `DOTUSDT` | 3,400,484 | 0.525 | 0.00953937 | 0.519 | 0.519 |
| 7 | `AVAXUSDT` | 3,160,287 | 5.505 | 0.0852687 | 5.461 | 5.461 |
| 8 | `BCHUSDT` | 2,382,884 | 183.72 | 2.97661 | 181.76 | 181.76 |
| 9 | `OPUSDT` | 1,901,295 | 0.06271 | 0.00136088 | 0.06166 | 0.06166 |
| 10 | `SEIUSDT` | 1,699,470 | 0.02948 | 0.00055608 | 0.0292 | 0.0292 |
