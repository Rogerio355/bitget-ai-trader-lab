# Paper Trading Scanner — `C09_SHORT_2R | 2H` (Read-Only)

- **Última atualização (UTC):** `2026-12-31T09:17:52Z`
- **Último candle 2H fechado avaliado (UTC):** `2026-12-31T08:00:00Z`
- **Ciclos concluídos:** `15`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens reais)
- **Estratégia congelada:** `C09_SHORT_2R | 2H` + `4H_EMA200_CAUSAL` + `tie_breaker = volume_24h`
- **Universo dinâmico:** `144` moedas elegíveis (de `927` contratos ativos; `vol24h >= US$ 1M`, `min_notional <= US$ 5,00`)
- **State SHA-256:** `bda1b59479c352a2...`

## Evolução das 3 Bancas Virtuais (Máx. 2 Posições Simultâneas)

| Perfil | Capital Inicial | Equity Atual | Ret. Líq. | Trades | Win Rate | Max DD | Posições Abertas | Funding Real | Taxas + Slip | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0000 | 0.0161 | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0000 | 0.0064 | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0 | 0.0% | 0.00% | 2/2 | +0.0000 | 0.0080 | 0 |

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
| 1 | `SOXLUSDT` | 405,204,660 | 34.26 | 0.999791 | 34.37 | 34.37 |
| 2 | `SNDKUSDT` | 39,777,553 | 85.27 | 1.06729 | 85.21 | 85.19 |
| 3 | `SKHYUSDT` | 18,239,796 | 115.93 | 1.21569 | 115.81 | 115.81 |
| 4 | `DRAMUSDT` | 7,118,115 | 37.63 | 0.390021 | 37.6 | 37.59 |
| 5 | `BTWUSDT` | 6,594,801 | 0.33313 | 0.0349798 | 0.28688 | 0.28688 |
| 6 | `ICNTUSDT` | 5,836,652 | 0.2611 | 0.0251993 | 0.2557 | 0.2559 |
| 7 | `NBISUSDT` | 5,066,350 | 87.85 | 1.20847 | 87.75 | 87.76 |
| 8 | `MUUUSDT` | 3,257,700 | 10.925 | 0.241395 | 10.859 | 10.859 |
| 9 | `EWYUSDT` | 3,025,192 | 124.13 | 0.79257 | 123.98 | 123.95 |
| 10 | `SAMSUNGUSDT` | 2,747,497 | 130.01 | 1.20432 | 129.84 | 129.84 |
