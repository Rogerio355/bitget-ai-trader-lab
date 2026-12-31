# Paper Trading Scanner — `C05_LONG_HYBRID` `4H` (Read-Only)

- **Atualizado em (UTC):** `2026-12-31T01:09:57Z`
- **Último candle `4H` fechado (UTC):** `2026-12-31T00:00:00Z`
- **Estratégia / Lado:** `C05` (`LONG`)
- **Saída:** `hybrid_p50_2_0r_be_trail` (Híbrido 50% 2.0R + BE + Trail 2.0x)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=4)` (lookback `1200h`, incompletas desc.: `147`, 1H desalinhadas: `0`)
- **Cron UTC:** `22 */4 * * *` | **Branch:** `paper-state/c05-long-4h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `3`
- **SHA-256 estado:** `289afa12f3be8e99cd15942d41c0292270ba9bd887edc03cd71476f79678d9a7`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `155`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `145`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0/2 | 0 | — | +0.0000 | 0.00% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0/2 | 0 | — | +0.0000 | 0.00% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0/2 | 0 | — | +0.0000 | 0.00% | 0 |

## Sinais no último candle `4H` (0)

_Nenhum sinal acionado neste candle._
