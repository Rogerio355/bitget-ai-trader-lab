# Paper Trading Scanner — `C43_SHORT_2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2026-12-31T12:08:45Z`
- **Último candle 2H fechado avaliado (UTC):** `2026-12-31T12:00:00Z`
- **Ciclos concluídos:** `18`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Estratégia congelada:** `C43_SHORT_2R | 2H` + `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h`
- **Universo dinâmico:** `135` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `f95c6bc3a0616e05...`

## Evolução das 3 Bancas Virtuais (Máx. 2 Posições Simultâneas)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades | Win Rate | Max DD | Posições Abertas | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0042 | 0.0087 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0017 | 0.0057 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0021 | 0.0071 | 0 |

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
| 1 | `SUIUSDT` | 14,301,468 | 0.5678 | 0.0104538 | 0.5672 | 0.5672 |
| 2 | `BNBUSDT` | 5,727,793 | 473.87 | 4.65829 | 473.89 | 473.99 |
| 3 | `ARBUSDT` | 5,695,940 | 0.0991 | 0.00191895 | 0.09872 | 0.09872 |
| 4 | `APTUSDT` | 5,451,944 | 0.3351 | 0.00579591 | 0.3348 | 0.3348 |
| 5 | `XLMUSDT` | 5,320,942 | 0.10895 | 0.00156633 | 0.10869 | 0.10869 |
| 6 | `ONDOUSDT` | 5,138,336 | 0.1438 | 0.00331539 | 0.1434 | 0.1434 |
| 7 | `BLESSUSDT` | 2,293,091 | 0.011133 | 0.00053565 | 0.011009 | 0.011008 |
| 8 | `FARTCOINUSDT` | 2,008,434 | 0.06387 | 0.00176149 | 0.06352 | 0.06352 |
| 9 | `HBARUSDT` | 1,864,942 | 0.04514 | 0.00074772 | 0.04495 | 0.04495 |
| 10 | `TRUMPUSDT` | 1,659,540 | 0.7658 | 0.0113092 | 0.765 | 0.765 |
