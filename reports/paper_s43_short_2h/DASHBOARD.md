# Paper Trading Scanner — `S43_SHORT_ATR2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2026-12-31T23:40:27Z`
- **Último candle 2H fechado avaliado (UTC):** `2026-12-31T22:00:00Z`
- **Ciclos concluídos:** `17`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Estratégia congelada:** `S43_SHORT_ATR2R | 2H` + `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h`
- **Universo dinâmico:** `129` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `41817890c32384f8...`

## Evolução das 3 Bancas Virtuais (Máx. 2 Posições Simultâneas)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades | Win Rate | Max DD | Posições Abertas | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0038 | 0.0079 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0009 | 0.0046 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0011 | 0.0058 | 0 |

## Posições Abertas Atualmente

- **`reference_50_5x`** | `BLESSUSDT` **SHORT** | entrada `0.0111067` em `2026-12-31T08:00:00Z` | qty `899.0` | stop `0.012198` | alvo `0.008924` | liq `0.0132542`
- **`reference_50_5x`** | `PONSUSDT` **SHORT** | entrada `0.118414` em `2026-12-31T08:00:00Z` | qty `139.0` | stop `0.12536` | alvo `0.10452` | liq `0.141301`
- **`reference_20_5x`** | `PONSUSDT` **SHORT** | entrada `0.118414` em `2026-12-31T08:00:00Z` | qty `55.0` | stop `0.12536` | alvo `0.10452` | liq `0.141301`
- **`reference_20_5x`** | `SUIUSDT` **SHORT** | entrada `0.545836` em `2026-12-31T16:00:00Z` | qty `16.4` | stop `0.5691` | alvo `0.4993` | liq `0.651313`
- **`reference_50_5x_1pct`** | `PONSUSDT` **SHORT** | entrada `0.118414` em `2026-12-31T08:00:00Z` | qty `69.0` | stop `0.12536` | alvo `0.10452` | liq `0.141301`
- **`reference_50_5x_1pct`** | `SUIUSDT` **SHORT** | entrada `0.545836` em `2026-12-31T16:00:00Z` | qty `20.5` | stop `0.5691` | alvo `0.4993` | liq `0.651313`

## Sinais `S43_SHORT_ATR2R` Detectados Neste Candle 2H (Top 10 por `volume_24h`)

- Nenhum sinal `S43_SHORT_ATR2R` (com `4H_EMA200_CAUSAL`) neste candle 2H fechado.
