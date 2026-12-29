# Paper Trading Scanner — `S32_LS_HYBRID` `6H` (Read-Only)

- **Atualizado em (UTC):** `2026-12-29T20:30:12Z`
- **Último candle `6H` fechado (UTC):** `2026-12-29T18:00:00Z`
- **Estratégia / Lado:** `S32` (`LONG_AND_SHORT`)
- **Saída:** `hybrid_p50_2_0r_be_trail` (Híbrido 50% 2.0R + BE + Trail 2.0x)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=6)` (lookback `1440h`, incompletas desc.: `136`, 1H desalinhadas: `0`)
- **Cron UTC:** `50 */6 * * *` | **Branch:** `paper-state/s32-ls-6h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `2`
- **SHA-256 estado:** `b07306830cb702253a857b8cc2d233de18e78d51172e4440e44e5f76193379d3`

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

## Sinais no último candle `6H` (0)

_Nenhum sinal acionado neste candle._
