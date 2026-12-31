# Paper Trading Scanner — `S14_LS_2R` `6H` (Read-Only)

- **Atualizado em (UTC):** `2026-12-31T07:29:06Z`
- **Último candle `6H` fechado (UTC):** `2026-12-31T06:00:00Z`
- **Estratégia / Lado:** `S14` (`LONG_AND_SHORT`)
- **Saída:** `fixed_2_0r` (Fixo 2.0R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=6)` (lookback `1800h`, incompletas desc.: `2`, 1H desalinhadas: `0`)
- **Cron UTC:** `55 */6 * * *` | **Branch:** `paper-state/s14-ls-6h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `5`
- **SHA-256 estado:** `025fc2c45e6327c02a493db584f69f211bf38d64e83d438df64b49ceb78145e0`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `156`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `147`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.99 | -0.02% | 2/2 | 0 | — | +0.0000 | 0.02% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.99 | -0.03% | 1/2 | 0 | — | +0.0000 | 0.03% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.99 | -0.02% | 1/2 | 0 | — | +0.0000 | 0.02% | 0 |

## Sinais no último candle `6H` (4)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `ENJUSDT` | `LONG` | 0.02352 | 0.00140251 | 19052920 |
| `ICNTUSDT` | `SHORT` | 0.2772 | 0.04438405 | 5898550 |
| `KGENUSDT` | `LONG` | 0.07688 | 0.00486209 | 2502361 |
| `XPTUSDT` | `LONG` | 1427.18 | 24.27518594 | 1473931 |
