# Paper Trading Scanner — `C05_LONG_HYBRID` `4H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-02T11:39:11Z`
- **Último candle `4H` fechado (UTC):** `2027-01-02T08:00:00Z`
- **Estratégia / Lado:** `C05` (`LONG`)
- **Saída:** `hybrid_p50_2_0r_be_trail` (Híbrido 50% 2.0R + BE + Trail 2.0x)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=4)` (lookback `1200h`, incompletas desc.: `3`, 1H desalinhadas: `0`)
- **Cron UTC:** `22 */4 * * *` | **Branch:** `paper-state/c05-long-4h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `9`
- **SHA-256 estado:** `4c1e7f77b172b1500952894b3a353aa2404281e0b2ba994a31c8e7d35363e0e1`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `127`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `120`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.05 | -1.89% | 0/2 | 1 | — | +0.0000 | 1.89% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.64 | -1.82% | 0/2 | 1 | — | +0.0000 | 1.82% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.53 | -0.95% | 0/2 | 1 | — | +0.0000 | 0.95% | 0 |

## Sinais no último candle `4H` (0)

_Nenhum sinal acionado neste candle._
