# Paper Trading Scanner — `C05_LONG_HYBRID` `4H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-02T01:22:18Z`
- **Último candle `4H` fechado (UTC):** `2027-01-02T00:00:00Z`
- **Estratégia / Lado:** `C05` (`LONG`)
- **Saída:** `hybrid_p50_2_0r_be_trail` (Híbrido 50% 2.0R + BE + Trail 2.0x)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=4)` (lookback `1200h`, incompletas desc.: `3`, 1H desalinhadas: `0`)
- **Cron UTC:** `22 */4 * * *` | **Branch:** `paper-state/c05-long-4h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `8`
- **SHA-256 estado:** `c0c784f30fd658e302be78f717e493469f73496c1390ac2e5e2542dfc0f52ae9`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `113`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `106`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.05 | -1.89% | 0/2 | 1 | — | +0.0000 | 1.89% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.64 | -1.82% | 0/2 | 1 | — | +0.0000 | 1.82% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.53 | -0.95% | 0/2 | 1 | — | +0.0000 | 0.95% | 0 |

## Sinais no último candle `4H` (0)

_Nenhum sinal acionado neste candle._
