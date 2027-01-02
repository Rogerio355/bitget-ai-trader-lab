# Paper Trading Scanner — `C09_SHORT_2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2027-01-02T05:54:14Z`
- **Último candle 2H fechado avaliado (UTC):** `2027-01-02T04:00:00Z`
- **Ciclos concluídos:** `21`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Estratégia congelada:** `C09_SHORT_2R | 2H` + `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h`
- **Universo dinâmico:** `113` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `b85961e5360700b0...`

## Evolução das 3 Bancas Virtuais (Máx. 2 Posições Simultâneas)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades | Win Rate | Max DD | Posições Abertas | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | -0.0009 | 0.0161 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | -0.0003 | 0.0064 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | -0.0005 | 0.0080 | 0 |

## Posições Abertas Atualmente

- **`reference_50_5x`** | `SOXLUSDT` **SHORT** | entrada `34.2497` em `2026-12-31T08:00:00Z` | qty `0.48` | stop `36.25` | alvo `30.24` | liq `40.8711`
- **`reference_50_5x`** | `SNDKUSDT` **SHORT** | entrada `85.2444` em `2026-12-31T08:00:00Z` | qty `0.435` | stop `87.38` | alvo `80.97` | liq `101.718`
- **`reference_20_5x`** | `SOXLUSDT` **SHORT** | entrada `34.2497` em `2026-12-31T08:00:00Z` | qty `0.19` | stop `36.25` | alvo `30.24` | liq `40.8711`
- **`reference_20_5x`** | `SNDKUSDT` **SHORT** | entrada `85.2444` em `2026-12-31T08:00:00Z` | qty `0.174` | stop `87.38` | alvo `80.97` | liq `101.718`
- **`reference_50_5x_1pct`** | `SOXLUSDT` **SHORT** | entrada `34.2497` em `2026-12-31T08:00:00Z` | qty `0.24` | stop `36.25` | alvo `30.24` | liq `40.8711`
- **`reference_50_5x_1pct`** | `SNDKUSDT` **SHORT** | entrada `85.2444` em `2026-12-31T08:00:00Z` | qty `0.217` | stop `87.38` | alvo `80.97` | liq `101.718`

## Sinais `C09_SHORT_2R` Detectados Neste Candle 2H (Top 10 por `volume_24h`)

| Rank | Símbolo | Volume 24h (US\$) | Close 2H | ATR(14) | Last Pr | Mark Pr |
|---:|---|---:|---:|---:|---:|---:|
| 1 | `GENIUSUSDT` | 4,372,649 | 0.19816 | 0.00532319 | 0.19585 | 0.19568 |
| 2 | `DRAMUSDT` | 2,837,773 | 36.7 | 0.275423 | 36.6 | 36.6 |
| 3 | `MUUUSDT` | 1,344,263 | 10.122 | 0.177875 | 10.081 | 10.079 |
| 4 | `SAMSUNGUSDT` | 1,183,908 | 127.03 | 0.904219 | 126.73 | 126.7 |
