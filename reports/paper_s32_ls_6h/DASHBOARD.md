# Paper Trading Scanner — `S32_LS_HYBRID` `6H` (Read-Only)

- **Atualizado em (UTC):** `2026-12-31T20:16:16Z`
- **Último candle `6H` fechado (UTC):** `2026-12-31T18:00:00Z`
- **Estratégia / Lado:** `S32` (`LONG_AND_SHORT`)
- **Saída:** `hybrid_p50_2_0r_be_trail` (Híbrido 50% 2.0R + BE + Trail 2.0x)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=6)` (lookback `1440h`, incompletas desc.: `0`, 1H desalinhadas: `0`)
- **Cron UTC:** `50 */6 * * *` | **Branch:** `paper-state/s32-ls-6h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `6`
- **SHA-256 estado:** `51d821a75d885ceb6d409781c3b1b572d38411bbfb424cba5eacd543ae5dbf58`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `136`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `128`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.98 | -0.05% | 2/2 | 0 | — | +0.0017 | 0.05% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.99 | -0.05% | 2/2 | 0 | — | +0.0006 | 0.05% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.99 | -0.02% | 2/2 | 0 | — | +0.0008 | 0.03% | 0 |

## Sinais no último candle `6H` (14)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `SUIUSDT` | `SHORT` | 0.5439 | 0.01747206 | 15730771 |
| `DOGEUSDT` | `SHORT` | 0.04603 | 0.00122636 | 15242355 |
| `TRIAUSDT` | `LONG` | 0.003867 | 0.00028349 | 14718515 |
| `ADAUSDT` | `SHORT` | 0.1236 | 0.00351968 | 13585350 |
| `APTUSDT` | `SHORT` | 0.3193 | 0.01064651 | 6463736 |
| `DOTUSDT` | `SHORT` | 0.522 | 0.01648274 | 3526676 |
| `AVAXUSDT` | `SHORT` | 5.484 | 0.14095558 | 3341090 |
| `FARTCOINUSDT` | `SHORT` | 0.05903 | 0.0030143 | 2747324 |
| `TRUMPUSDT` | `SHORT` | 0.7316 | 0.0231597 | 2226800 |
| `SEIUSDT` | `SHORT` | 0.02926 | 0.00090824 | 1550793 |
| `OPUSDT` | `SHORT` | 0.06175 | 0.0022651 | 1485095 |
| `ICPUSDT` | `SHORT` | 1.388 | 0.0434174 | 1145256 |
| `TIAUSDT` | `SHORT` | 0.2397 | 0.00879887 | 1071374 |
| `ETHFIUSDT` | `SHORT` | 0.3234 | 0.01165496 | 1027868 |
