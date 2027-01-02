# Paper Trading Scanner — `C43_SHORT_2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2027-01-02T02:37:55Z`
- **Último candle 2H fechado avaliado (UTC):** `2027-01-02T02:00:00Z`
- **Ciclos concluídos:** `23`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Estratégia congelada:** `C43_SHORT_2R | 2H` + `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h`
- **Universo dinâmico:** `109` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `20624937b8654a66...`

## Evolução das 3 Bancas Virtuais (Máx. 2 Posições Simultâneas)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades | Win Rate | Max DD | Posições Abertas | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 51.89 | +3.78% | 1 | 100.0% | 0.00% | 2/2 | +0.0010 | 0.0435 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 21.50 | +7.50% | 2 | 100.0% | 0.00% | 1/2 | +0.0020 | 0.0343 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 51.88 | +3.76% | 2 | 100.0% | 0.00% | 2/2 | +0.0025 | 0.0444 | 0 |

## Posições Abertas Atualmente

- **`reference_50_5x`** | `CETUSUSDT` **SHORT** | entrada `0.0138158` em `2026-12-31T02:00:00Z` | qty `503.0` | stop `0.01578` | alvo `0.00988` | liq `0.0164917`
- **`reference_50_5x`** | `FARTCOINUSDT` **SHORT** | entrada `0.0666` em `2027-01-02T02:00:00Z` | qty `181.5` | stop `0.07219` | alvo `0.05542` | liq `0.0794749`
- **`reference_20_5x`** | `FARTCOINUSDT` **SHORT** | entrada `0.0666` em `2027-01-02T02:00:00Z` | qty `75.2` | stop `0.07219` | alvo `0.05542` | liq `0.0794749`
- **`reference_50_5x_1pct`** | `FARTCOINUSDT` **SHORT** | entrada `0.0666` em `2027-01-02T02:00:00Z` | qty `90.7` | stop `0.07219` | alvo `0.05542` | liq `0.0794749`
- **`reference_50_5x_1pct`** | `USELESSUSDT` **SHORT** | entrada `0.0942917` em `2027-01-02T02:00:00Z` | qty `54.0` | stop `0.10362` | alvo `0.07563` | liq `0.112518`

## Sinais `C43_SHORT_2R` Detectados Neste Candle 2H (Top 10 por `volume_24h`)

| Rank | Símbolo | Volume 24h (US\$) | Close 2H | ATR(14) | Last Pr | Mark Pr |
|---:|---|---:|---:|---:|---:|---:|
| 1 | `FARTCOINUSDT` | 6,150,611 | 0.06662 | 0.00279025 | 0.06634 | 0.06639 |
| 2 | `USELESSUSDT` | 1,274,825 | 0.09432 | 0.00466313 | 0.09474 | 0.0946 |
