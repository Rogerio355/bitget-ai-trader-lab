# Paper Trading Scanner — `C43_SHORT_2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2027-01-01T02:38:50Z`
- **Último candle 2H fechado avaliado (UTC):** `2027-01-01T02:00:00Z`
- **Ciclos concluídos:** `20`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Estratégia congelada:** `C43_SHORT_2R | 2H` + `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h`
- **Universo dinâmico:** `124` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `826ec6499848e7a0...`

## Evolução das 3 Bancas Virtuais (Máx. 2 Posições Simultâneas)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades | Win Rate | Max DD | Posições Abertas | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0103 | 0.0087 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0055 | 0.0057 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0069 | 0.0071 | 0 |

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
| 1 | `XRPUSDT` | 68,666,077 | 0.739 | 0.00883693 | 0.7407 | 0.7408 |
| 2 | `CLUSDT` | 28,713,834 | 80.876 | 0.758519 | 80.816 | 80.816 |
| 3 | `APTUSDT` | 5,434,182 | 0.3196 | 0.00579439 | 0.3214 | 0.3214 |
| 4 | `MSTUUSDT` | 5,389,483 | 5.2792 | 0.195768 | 5.3023 | 5.3021 |
| 5 | `XLMUSDT` | 4,597,043 | 0.10603 | 0.00155649 | 0.10634 | 0.10639 |
| 6 | `NBISUSDT` | 4,100,457 | 85.67 | 1.18618 | 85.79 | 85.78 |
| 7 | `DOTUSDT` | 2,895,469 | 0.52 | 0.00875705 | 0.523 | 0.5234 |
| 8 | `ZAMAUSDT` | 2,578,816 | 0.03888 | 0.00159774 | 0.03848 | 0.03852 |
| 9 | `ATOMUSDT` | 2,563,047 | 0.952 | 0.018236 | 0.9565 | 0.9566 |
| 10 | `SAMSUNGUSDT` | 2,202,910 | 129.58 | 1.08703 | 129.73 | 129.72 |
