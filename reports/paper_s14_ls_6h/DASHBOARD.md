# Paper Trading Scanner — `S14_LS_2R` `6H` (Read-Only)

- **Atualizado em (UTC):** `2026-12-31T20:17:16Z`
- **Último candle `6H` fechado (UTC):** `2026-12-31T18:00:00Z`
- **Estratégia / Lado:** `S14` (`LONG_AND_SHORT`)
- **Saída:** `fixed_2_0r` (Fixo 2.0R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=6)` (lookback `1800h`, incompletas desc.: `0`, 1H desalinhadas: `0`)
- **Cron UTC:** `55 */6 * * *` | **Branch:** `paper-state/s14-ls-6h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `6`
- **SHA-256 estado:** `9c883ccb479fa4a1f795061e0c508f88bcca32ec116ed748ff30a6c51b73b12c`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `136`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `128`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.06 | -1.88% | 2/2 | 1 | — | +0.0703 | 1.88% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.99 | -0.04% | 2/2 | 0 | — | +0.0016 | 0.04% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.99 | -0.02% | 2/2 | 0 | — | +0.0020 | 0.02% | 0 |

## Sinais no último candle `6H` (2)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `HYPEUSDT` | `LONG` | 69.624 | 2.03675154 | 51349157 |
| `CBRSUSDT` | `SHORT` | 109.92 | 2.9368221 | 1348310 |
