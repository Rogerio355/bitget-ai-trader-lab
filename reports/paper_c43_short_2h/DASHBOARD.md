# Paper Trading Scanner — `C43_SHORT_2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2026-12-31T02:28:29Z`
- **Último candle 2H fechado avaliado (UTC):** `2026-12-31T02:00:00Z`
- **Ciclos concluídos:** `17`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Estratégia congelada:** `C43_SHORT_2R | 2H` + `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h`
- **Universo dinâmico:** `148` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `65448a1d2b36925c...`

## Evolução das 3 Bancas Virtuais (Máx. 2 Posições Simultâneas)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades | Win Rate | Max DD | Posições Abertas | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0000 | 0.0087 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0 | 0.0% | 0.00% | 1/2 | +0.0000 | 0.0026 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 1/2 | +0.0000 | 0.0033 | 0 |

## Posições Abertas Atualmente

- **`reference_50_5x`** | `MUUUSDT` **SHORT** | entrada `11.1846` em `2026-12-31T02:00:00Z` | qty `1.96` | stop `11.674` | alvo `10.205` | liq `13.3473`
- **`reference_50_5x`** | `CETUSUSDT` **SHORT** | entrada `0.0138158` em `2026-12-31T02:00:00Z` | qty `503.0` | stop `0.01578` | alvo `0.00988` | liq `0.0164917`
- **`reference_20_5x`** | `MUUUSDT` **SHORT** | entrada `11.1846` em `2026-12-31T02:00:00Z` | qty `0.78` | stop `11.674` | alvo `10.205` | liq `13.3473`
- **`reference_50_5x_1pct`** | `MUUUSDT` **SHORT** | entrada `11.1846` em `2026-12-31T02:00:00Z` | qty `0.98` | stop `11.674` | alvo `10.205` | liq `13.3473`

## Sinais `C43_SHORT_2R` Detectados Neste Candle 2H (Top 10 por `volume_24h`)

| Rank | Símbolo | Volume 24h (US\$) | Close 2H | ATR(14) | Last Pr | Mark Pr |
|---:|---|---:|---:|---:|---:|---:|
| 1 | `FIGHTUSDT` | 8,402,383 | 0.016206 | 0.00194138 | 0.017431 | 0.017329 |
| 2 | `MUUUSDT` | 3,066,998 | 11.188 | 0.244536 | 11.213 | 11.212 |
| 3 | `CETUSUSDT` | 2,438,053 | 0.01382 | 0.00098011 | 0.01395 | 0.01395 |
