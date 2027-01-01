# Paper Trading Scanner — `C05_LONG_HYBRID` `4H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-01T16:50:24Z`
- **Último candle `4H` fechado (UTC):** `2027-01-01T16:00:00Z`
- **Estratégia / Lado:** `C05` (`LONG`)
- **Saída:** `hybrid_p50_2_0r_be_trail` (Híbrido 50% 2.0R + BE + Trail 2.0x)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=4)` (lookback `1200h`, incompletas desc.: `1`, 1H desalinhadas: `0`)
- **Cron UTC:** `22 */4 * * *` | **Branch:** `paper-state/c05-long-4h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `7`
- **SHA-256 estado:** `85d9339b77ecc87e603b6ba72f3343417df7a48906febfd7d1efaef40c10bb6b`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `102`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `95`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.94 | -0.12% | 1/2 | 0 | — | +0.0000 | 0.12% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.98 | -0.12% | 1/2 | 0 | — | +0.0000 | 0.12% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.97 | -0.06% | 1/2 | 0 | — | +0.0000 | 0.06% | 0 |

## Sinais no último candle `4H` (0)

_Nenhum sinal acionado neste candle._
