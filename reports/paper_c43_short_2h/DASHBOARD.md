# Paper Trading Scanner — `C43_SHORT_2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2027-01-01T21:15:40Z`
- **Último candle 2H fechado avaliado (UTC):** `2027-01-01T20:00:00Z`
- **Ciclos concluídos:** `22`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Estratégia congelada:** `C43_SHORT_2R | 2H` + `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h`
- **Universo dinâmico:** `86` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `564ca70799dda0f4...`

## Evolução das 3 Bancas Virtuais (Máx. 2 Posições Simultâneas)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades | Win Rate | Max DD | Posições Abertas | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0103 | 0.0087 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0063 | 0.0057 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0079 | 0.0071 | 0 |

## Posições Abertas Atualmente

- **`reference_50_5x`** | `MUUUSDT` **SHORT** | entrada `11.1846` em `2026-12-31T02:00:00Z` | qty `1.96` | stop `11.674` | alvo `10.205` | liq `13.3473`
- **`reference_50_5x`** | `CETUSUSDT` **SHORT** | entrada `0.0138158` em `2026-12-31T02:00:00Z` | qty `503.0` | stop `0.01578` | alvo `0.00988` | liq `0.0164917`
- **`reference_20_5x`** | `MUUUSDT` **SHORT** | entrada `11.1846` em `2026-12-31T02:00:00Z` | qty `0.78` | stop `11.674` | alvo `10.205` | liq `13.3473`
- **`reference_20_5x`** | `SUIUSDT` **SHORT** | entrada `0.56763` em `2026-12-31T12:00:00Z` | qty `18.1` | stop `0.5886` | alvo `0.5256` | liq `0.677327`
- **`reference_50_5x_1pct`** | `MUUUSDT` **SHORT** | entrada `11.1846` em `2026-12-31T02:00:00Z` | qty `0.98` | stop `11.674` | alvo `10.205` | liq `13.3473`
- **`reference_50_5x_1pct`** | `SUIUSDT` **SHORT** | entrada `0.56763` em `2026-12-31T12:00:00Z` | qty `22.6` | stop `0.5886` | alvo `0.5256` | liq `0.677327`

## Sinais `C43_SHORT_2R` Detectados Neste Candle 2H (Top 10 por `volume_24h`)

| Rank | Símbolo | Volume 24h (US\$) | Close 2H | ATR(14) | Last Pr | Mark Pr |
|---:|---|---:|---:|---:|---:|---:|
| 1 | `SOXLUSDT` | 107,868,647 | 33.63 | 0.613138 | 33.44 | 33.44 |
| 2 | `XRPUSDT` | 37,769,587 | 0.7509 | 0.0075149 | 0.743 | 0.743 |
| 3 | `SOXSUSDT` | 23,493,580 | 42.037 | 0.639252 | 42.263 | 42.262 |
| 4 | `KORUUSDT` | 12,348,529 | 5.81 | 0.0761252 | 5.759 | 5.761 |
| 5 | `SNDKUSDT` | 10,468,915 | 83.95 | 0.68965 | 83.46 | 83.46 |
| 6 | `WLDUSDT` | 8,342,502 | 0.2295 | 0.00595505 | 0.2258 | 0.2258 |
| 7 | `SKHYUSDT` | 4,228,494 | 116.11 | 0.72273 | 115.71 | 115.71 |
| 8 | `MUSDT` | 3,265,237 | 0.3638 | 0.0383858 | 0.3678 | 0.3678 |
| 9 | `INJUSDT` | 1,798,751 | 5.082 | 0.0914554 | 4.966 | 4.966 |
| 10 | `AVAXUSDT` | 1,671,388 | 5.646 | 0.0693266 | 5.563 | 5.563 |
