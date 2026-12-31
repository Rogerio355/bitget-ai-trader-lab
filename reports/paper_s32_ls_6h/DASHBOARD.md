# Paper Trading Scanner — `S32_LS_HYBRID` `6H` (Read-Only)

- **Atualizado em (UTC):** `2026-12-31T07:28:30Z`
- **Último candle `6H` fechado (UTC):** `2026-12-31T06:00:00Z`
- **Estratégia / Lado:** `S32` (`LONG_AND_SHORT`)
- **Saída:** `hybrid_p50_2_0r_be_trail` (Híbrido 50% 2.0R + BE + Trail 2.0x)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=6)` (lookback `1440h`, incompletas desc.: `2`, 1H desalinhadas: `0`)
- **Cron UTC:** `50 */6 * * *` | **Branch:** `paper-state/s32-ls-6h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `5`
- **SHA-256 estado:** `fe4e0e6314c0d1b0aa8a99774c69d4179fdf016b7ab6e585766d31d6a84f818f`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `155`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `146`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.97 | -0.05% | 2/2 | 0 | — | +0.0000 | 0.05% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.99 | -0.05% | 2/2 | 0 | — | +0.0000 | 0.05% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.99 | -0.03% | 2/2 | 0 | — | +0.0000 | 0.03% | 0 |

## Sinais no último candle `6H` (2)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `HYPEUSDT` | `LONG` | 70.01 | 1.95371775 | 39514793 |
| `XPTUSDT` | `LONG` | 1427.18 | 24.27518603 | 1474669 |
