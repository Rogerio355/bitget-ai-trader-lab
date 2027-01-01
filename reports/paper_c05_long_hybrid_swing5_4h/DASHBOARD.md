# Paper Trading Shadow Scanner — `C05_LONG_HYBRID_SWING5` `4H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-01T22:27:34Z`
- **Último candle `4H` fechado (UTC):** `2027-01-01T20:00:00Z`
- **Estratégia / Lado:** `C05` (`LONG`)
- **Stop estrutural:** `swing5_cap_3atr` (janela `5` barras fechadas, teto `3.0x ATR14`)
- **Saída:** `hybrid_p50_2_0r_be_trail` (Híbrido 50% 2.0R + BE + Trail 2.0x)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=4)` (lookback `1200h`, incompletas desc.: `1`, 1H desalinhadas: `0`, stop inválido desc.: `0`)
- **Cron UTC:** `41 */4 * * *` | **Branch:** `paper-state/c05-long-hybrid-swing5-4h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `4`
- **SHA-256 estado:** `f45cc1a39a0335e046da77191a8030609f818ef6f466081b7dc44e20022511a0`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `98`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `91`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.90 | -0.19% | 2/2 | 1 | — | -0.0096 | 1.95% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.98 | -0.08% | 2/2 | 1 | — | -0.0038 | 1.86% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.97 | -0.07% | 2/2 | 1 | — | -0.0048 | 0.95% | 0 |

## Sinais no último candle `4H` (0)

_Nenhum sinal acionado neste candle._
