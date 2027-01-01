# Paper Trading Scanner — `C43_SHORT_2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2027-01-01T12:36:22Z`
- **Último candle 2H fechado avaliado (UTC):** `2027-01-01T12:00:00Z`
- **Ciclos concluídos:** `21`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Estratégia congelada:** `C43_SHORT_2R | 2H` + `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h`
- **Universo dinâmico:** `113` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `bbc3160283647655...`

## Evolução das 3 Bancas Virtuais (Máx. 2 Posições Simultâneas)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades | Win Rate | Max DD | Posições Abertas | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0103 | 0.0087 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0059 | 0.0057 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0074 | 0.0071 | 0 |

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
| 1 | `SOXSUSDT` | 44,316,330 | 41.781 | 0.768953 | 41.765 | 41.767 |
| 2 | `SNDKUSDT` | 26,192,067 | 84.5 | 0.822696 | 84.51 | 84.51 |
| 3 | `ONDOUSDT` | 6,282,803 | 0.139 | 0.00301812 | 0.1386 | 0.1386 |
| 4 | `NATGASUSDT` | 4,825,272 | 2.678 | 0.026507 | 2.677 | 2.677 |
| 5 | `BNBUSDT` | 4,435,557 | 462.86 | 3.90439 | 462.73 | 462.73 |
| 6 | `MUUUSDT` | 2,542,141 | 10.693 | 0.178523 | 10.717 | 10.713 |
| 7 | `PROVEUSDT` | 2,171,985 | 0.1034 | 0.00535521 | 0.1025 | 0.1028 |
| 8 | `LTCUSDT` | 1,876,978 | 39.86 | 0.469386 | 39.94 | 39.94 |
| 9 | `CBRSUSDT` | 1,317,997 | 111.26 | 1.1697 | 111.15 | 111.15 |
| 10 | `SOXXUSDT` | 1,214,745 | 136.09 | 0.849607 | 136.09 | 136.08 |
