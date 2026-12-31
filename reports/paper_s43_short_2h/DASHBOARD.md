# Paper Trading Scanner — `S43_SHORT_ATR2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2026-12-31T09:30:18Z`
- **Último candle 2H fechado avaliado (UTC):** `2026-12-31T08:00:00Z`
- **Ciclos concluídos:** `15`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Estratégia congelada:** `S43_SHORT_ATR2R | 2H` + `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h`
- **Universo dinâmico:** `143` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `2d6b2cc2ec6615d2...`

## Evolução das 3 Bancas Virtuais (Máx. 2 Posições Simultâneas)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades | Win Rate | Max DD | Posições Abertas | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0000 | 0.0079 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0 | 0.0% | 0.00% | 1/2 | +0.0000 | 0.0020 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 1/2 | +0.0000 | 0.0025 | 0 |

## Posições Abertas Atualmente

- **`reference_50_5x`** | `BLESSUSDT` **SHORT** | entrada `0.0111067` em `2026-12-31T08:00:00Z` | qty `899.0` | stop `0.012198` | alvo `0.008924` | liq `0.0132542`
- **`reference_50_5x`** | `PONSUSDT` **SHORT** | entrada `0.118414` em `2026-12-31T08:00:00Z` | qty `139.0` | stop `0.12536` | alvo `0.10452` | liq `0.141301`
- **`reference_20_5x`** | `PONSUSDT` **SHORT** | entrada `0.118414` em `2026-12-31T08:00:00Z` | qty `55.0` | stop `0.12536` | alvo `0.10452` | liq `0.141301`
- **`reference_50_5x_1pct`** | `PONSUSDT` **SHORT** | entrada `0.118414` em `2026-12-31T08:00:00Z` | qty `69.0` | stop `0.12536` | alvo `0.10452` | liq `0.141301`

## Sinais `S43_SHORT_ATR2R` Detectados Neste Candle 2H (Top 10 por `volume_24h`)

| Rank | Símbolo | Volume 24h (US\$) | Close 2H | ATR(14) | Last Pr | Mark Pr |
|---:|---|---:|---:|---:|---:|---:|
| 1 | `BLESSUSDT` | 2,148,546 | 0.01111 | 0.00054558 | 0.011085 | 0.011109 |
| 2 | `PONSUSDT` | 1,528,476 | 0.11845 | 0.00347035 | 0.11725 | 0.11731 |
