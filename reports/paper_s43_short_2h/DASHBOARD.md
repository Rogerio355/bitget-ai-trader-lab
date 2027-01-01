# Paper Trading Scanner — `S43_SHORT_ATR2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2027-01-01T16:45:47Z`
- **Último candle 2H fechado avaliado (UTC):** `2027-01-01T16:00:00Z`
- **Ciclos concluídos:** `19`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Estratégia congelada:** `S43_SHORT_ATR2R | 2H` + `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h`
- **Universo dinâmico:** `95` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `8ea710f19f6f6f06...`

## Evolução das 3 Bancas Virtuais (Máx. 2 Posições Simultâneas)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades | Win Rate | Max DD | Posições Abertas | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0063 | 0.0079 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0022 | 0.0046 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0027 | 0.0058 | 0 |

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
| 1 | `FETUSDT` | 1,187,384 | 0.0725 | 0.00137469 | 0.0728 | 0.0728 |
