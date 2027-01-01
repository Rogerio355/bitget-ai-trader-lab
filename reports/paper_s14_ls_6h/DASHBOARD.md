# Paper Trading Scanner — `S14_LS_2R` `6H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-01T07:43:24Z`
- **Último candle `6H` fechado (UTC):** `2027-01-01T06:00:00Z`
- **Estratégia / Lado:** `S14` (`LONG_AND_SHORT`)
- **Saída:** `fixed_2_0r` (Fixo 2.0R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=6)` (lookback `1800h`, incompletas desc.: `1`, 1H desalinhadas: `0`)
- **Cron UTC:** `55 */6 * * *` | **Branch:** `paper-state/s14-ls-6h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `7`
- **SHA-256 estado:** `c1c26025acd6661ecda8885de3452fc66307d1105e2191bcbb5616a0192fad8a`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `125`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `117`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.06 | -1.89% | 2/2 | 1 | — | +0.0679 | 1.89% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.99 | -0.03% | 2/2 | 0 | — | +0.0029 | 0.04% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.99 | -0.02% | 2/2 | 0 | — | +0.0038 | 0.02% | 0 |

## Sinais no último candle `6H` (0)

_Nenhum sinal acionado neste candle._
