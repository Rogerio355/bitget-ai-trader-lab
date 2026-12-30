# Paper Trading Scanner — `S14_LS_2R` `6H` (Read-Only)

- **Atualizado em (UTC):** `2026-12-30T07:25:44Z`
- **Último candle `6H` fechado (UTC):** `2026-12-30T06:00:00Z`
- **Estratégia / Lado:** `S14` (`LONG_AND_SHORT`)
- **Saída:** `fixed_2_0r` (Fixo 2.0R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=6)` (lookback `1800h`, incompletas desc.: `124`, 1H desalinhadas: `0`)
- **Cron UTC:** `55 */6 * * *` | **Branch:** `paper-state/s14-ls-6h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `3`
- **SHA-256 estado:** `1c0c81633b15347b7076169d4c7efa2b39ee578303bf14e92598918e84e4c3cc`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `130`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `123`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0/2 | 0 | — | +0.0000 | 0.00% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0/2 | 0 | — | +0.0000 | 0.00% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0/2 | 0 | — | +0.0000 | 0.00% | 0 |

## Sinais no último candle `6H` (0)

_Nenhum sinal acionado neste candle._
