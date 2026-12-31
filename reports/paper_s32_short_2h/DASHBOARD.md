# Paper Trading Scanner — `S32_SHORT_ATR2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2026-12-31T02:56:35Z`
- **Último candle 2H fechado avaliado (UTC):** `2026-12-31T02:00:00Z`
- **Ciclos concluídos:** `9`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Estratégia congelada:** `S32_SHORT_ATR2R | 2H` + `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h`
- **Universo dinâmico:** `148` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `20430fa95af0839c...`

## Evolução das 3 Bancas Virtuais (Máx. 2 Posições Simultâneas)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades | Win Rate | Max DD | Posições Abertas | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 1/2 | +0.0000 | 0.0107 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0 | 0.0% | 0.00% | 1/2 | +0.0000 | 0.0042 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 1/2 | +0.0000 | 0.0053 | 0 |

## Posições Abertas Atualmente

- **`reference_50_5x`** | `ZHONGJIUSDT` **SHORT** | entrada `54.0238` em `2026-12-31T02:00:00Z` | qty `0.66` | stop `55.42` | alvo `51.23` | liq `64.463`
- **`reference_20_5x`** | `ZHONGJIUSDT` **SHORT** | entrada `54.0238` em `2026-12-31T02:00:00Z` | qty `0.26` | stop `55.42` | alvo `51.23` | liq `64.463`
- **`reference_50_5x_1pct`** | `ZHONGJIUSDT` **SHORT** | entrada `54.0238` em `2026-12-31T02:00:00Z` | qty `0.33` | stop `55.42` | alvo `51.23` | liq `64.463`

## Sinais `S32_SHORT_ATR2R` Detectados Neste Candle 2H (Top 10 por `volume_24h`)

| Rank | Símbolo | Volume 24h (US\$) | Close 2H | ATR(14) | Last Pr | Mark Pr |
|---:|---|---:|---:|---:|---:|---:|
| 1 | `ZHONGJIUSDT` | 1,420,230 | 54.04 | 0.698012 | 54.3 | 54.3 |
