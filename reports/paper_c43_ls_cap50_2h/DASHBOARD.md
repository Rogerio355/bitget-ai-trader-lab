# Paper Trading Shadow Scanner — `C43_LS_2R_CAP50` `2H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-01T16:46:19Z`
- **Último candle `2H` fechado (UTC):** `2027-01-01T16:00:00Z`
- **Estratégia / Lado:** `C43` (`LONG_AND_SHORT`)
- **Blindagem de margem:** `CAP_MARGIN_50PCT` (máx. `50%` do caixa livre por slot, sem alterar stop; aplicada no ciclo: `0`)
- **Saída:** `fixed_2_0r` (Fixo 2.0R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Cron UTC:** `49 */2 * * *` | **Branch:** `paper-state/c43-ls-cap50-2h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `1`
- **SHA-256 estado:** `e7e3186c9ef6789dca66a903b25489d205e6fddef21d32108f3973eddcac6932`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `102`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `95`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.94 | -0.12% | 2/2 | 0 | +0.0000 | 0.12% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.98 | -0.12% | 2/2 | 0 | +0.0000 | 0.12% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.97 | -0.06% | 2/2 | 0 | +0.0000 | 0.06% | 0 |

## Sinais no último candle `2H` (2)

| Moeda | Lado | Close | Stop Mode | ATR14 | Volume 24h (USDT) |
|---|---|---:|---|---:|---:|
| `BANUSDT` | `LONG` | 0.1158 | `explicit` | 0.00999208 | 7459018 |
| `ICNTUSDT` | `SHORT` | 0.2508 | `explicit` | 0.01516553 | 1658679 |
