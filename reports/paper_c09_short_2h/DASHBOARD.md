# Paper Trading Scanner — `C09_SHORT_2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2026-12-31T23:27:35Z`
- **Último candle 2H fechado avaliado (UTC):** `2026-12-31T22:00:00Z`
- **Ciclos concluídos:** `17`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Estratégia congelada:** `C09_SHORT_2R | 2H` + `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h`
- **Universo dinâmico:** `129` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `2152e5d2be1cd3c2...`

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

- Nenhum sinal `C09_SHORT_2R` (com `4H_EMA200_CAUSAL`) neste candle 2H fechado.
