# Paper Trading Scanner — `S32_SHORT_ATR2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2027-01-01T21:25:55Z`
- **Último candle 2H fechado avaliado (UTC):** `2027-01-01T20:00:00Z`
- **Ciclos concluídos:** `14`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Estratégia congelada:** `S32_SHORT_ATR2R | 2H` + `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h`
- **Universo dinâmico:** `88` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `0d8bb1be6a4721ae...`

## Evolução das 3 Bancas Virtuais (Máx. 2 Posições Simultâneas)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades | Win Rate | Max DD | Posições Abertas | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.99 | -0.03% | 0 | 0.0% | 0.03% | 2/2 | -0.0126 | 0.0124 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | -0.00% | 0 | 0.0% | 0.00% | 2/2 | -0.0009 | 0.0123 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | -0.00% | 0 | 0.0% | 0.00% | 2/2 | -0.0012 | 0.0153 | 0 |

## Posições Abertas Atualmente

- **`reference_50_5x`** | `ZHONGJIUSDT` **SHORT** | entrada `54.0238` em `2026-12-31T02:00:00Z` | qty `0.66` | stop `55.42` | alvo `51.23` | liq `64.463`
- **`reference_50_5x`** | `ICNTUSDT` **SHORT** | entrada `0.262421` em `2026-12-31T20:00:00Z` | qty `22.0` | stop `0.3055` | alvo `0.1762` | liq `0.313126`
- **`reference_20_5x`** | `ZHONGJIUSDT` **SHORT** | entrada `54.0238` em `2026-12-31T02:00:00Z` | qty `0.26` | stop `55.42` | alvo `51.23` | liq `64.463`
- **`reference_20_5x`** | `EWYUSDT` **SHORT** | entrada `123.103` em `2026-12-31T20:00:00Z` | qty `0.22` | stop `124.68` | alvo `119.94` | liq `146.897`
- **`reference_50_5x_1pct`** | `ZHONGJIUSDT` **SHORT** | entrada `54.0238` em `2026-12-31T02:00:00Z` | qty `0.33` | stop `55.42` | alvo `51.23` | liq `64.463`
- **`reference_50_5x_1pct`** | `EWYUSDT` **SHORT** | entrada `123.103` em `2026-12-31T20:00:00Z` | qty `0.27` | stop `124.68` | alvo `119.94` | liq `146.897`

## Sinais `S32_SHORT_ATR2R` Detectados Neste Candle 2H (Top 10 por `volume_24h`)

| Rank | Símbolo | Volume 24h (US\$) | Close 2H | ATR(14) | Last Pr | Mark Pr |
|---:|---|---:|---:|---:|---:|---:|
| 1 | `APTUSDT` | 2,458,530 | 0.3242 | 0.00545604 | 0.3122 | 0.3122 |
| 2 | `FRAXUSDT` | 1,185,100 | 0.2562 | 0.012893 | 0.25547 | 0.25547 |
