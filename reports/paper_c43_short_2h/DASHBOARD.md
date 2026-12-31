# Paper Trading Scanner — `C43_SHORT_2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2026-12-31T20:52:38Z`
- **Último candle 2H fechado avaliado (UTC):** `2026-12-31T20:00:00Z`
- **Ciclos concluídos:** `19`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Estratégia congelada:** `C43_SHORT_2R | 2H` + `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h`
- **Universo dinâmico:** `130` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `3f8fac963a876fdb...`

## Evolução das 3 Bancas Virtuais (Máx. 2 Posições Simultâneas)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades | Win Rate | Max DD | Posições Abertas | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0044 | 0.0087 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0027 | 0.0057 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0034 | 0.0071 | 0 |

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
| 1 | `SOXLUSDT` | 390,949,709 | 33.26 | 1.0174 | 32.94 | 32.94 |
| 2 | `XRPUSDT` | 88,162,256 | 0.7405 | 0.00960532 | 0.7386 | 0.7386 |
| 3 | `SOXSUSDT` | 65,311,805 | 42.438 | 1.03919 | 42.808 | 42.814 |
| 4 | `SUIUSDT` | 15,780,972 | 0.5476 | 0.0111296 | 0.5461 | 0.5461 |
| 5 | `ADAUSDT` | 13,594,062 | 0.124 | 0.00207699 | 0.1232 | 0.1232 |
| 6 | `BNBUSDT` | 6,716,396 | 461.69 | 4.81262 | 458.71 | 458.83 |
| 7 | `APTUSDT` | 6,436,454 | 0.3198 | 0.00624127 | 0.3191 | 0.3191 |
| 8 | `ARBUSDT` | 6,386,057 | 0.09455 | 0.00204737 | 0.09409 | 0.0941 |
| 9 | `HBARUSDT` | 5,462,989 | 0.04311 | 0.0007842 | 0.04314 | 0.04314 |
| 10 | `LTCUSDT` | 4,199,590 | 39.84 | 0.580642 | 39.69 | 39.69 |
