# Paper Trading Scanner — `C51_SHORT_3_5R` `30m` (Read-Only)

- **Atualizado em (UTC):** `2027-01-02T00:05:49Z`
- **Último candle `30m` fechado (UTC):** `2027-01-02T00:00:00Z`
- **Estratégia / Lado:** `C51` (`SHORT`)
- **Saída:** `fixed_3_5r` (Fixo 3.5R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Cron UTC:** `07,37 * * * *` | **Branch:** `paper-state/c51-short-30m`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `15`
- **SHA-256 estado:** `f9f9fc8811b07f5b232b20462c0d13a1eed8e43a3f4887170a4d7b1e10e71d2d`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES: `0`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `0`

## Perfis de Observação (máx. 2 posições simultâneas)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 48.34 | -3.33% | 0/2 | 1 | — | -0.0024 | 3.33% | 1 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0/2 | 0 | — | +0.0000 | 0.00% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0/2 | 0 | — | +0.0000 | 0.00% | 0 |

## Sinais no último candle `30m` (0)

_Nenhum sinal acionado neste candle._
