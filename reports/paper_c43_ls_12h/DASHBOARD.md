# Paper Trading Scanner — `C43_LS_3_5R` `12H` (Read-Only)

- **Atualizado em (UTC):** `2026-12-30T19:51:46Z`
- **Último candle `12H` fechado (UTC):** `2026-12-30T12:00:00Z`
- **Estratégia / Lado:** `C43` (`LONG_AND_SHORT`)
- **Saída:** `fixed_3_5r` (Fixo 3.5R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=12)` (lookback `720h`, incompletas desc.: `136`, 1H desalinhadas: `0`)
- **Cron UTC:** `40 */12 * * *` | **Branch:** `paper-state/c43-ls-12h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `4`
- **SHA-256 estado:** `2ca92977498ef95a684408bd2405f5921d23bab13705c84f5cdc9f5243cea561`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `143`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `135`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0/2 | 0 | — | +0.0000 | 0.00% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0/2 | 0 | — | +0.0000 | 0.00% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0/2 | 0 | — | +0.0000 | 0.00% | 0 |

## Sinais no último candle `12H` (0)

_Nenhum sinal acionado neste candle._
