# Paper Trading Scanner — `C05_LONG_HYBRID` `4H` (Read-Only)

- **Atualizado em (UTC):** `2026-12-31T21:59:37Z`
- **Último candle `4H` fechado (UTC):** `2026-12-31T20:00:00Z`
- **Estratégia / Lado:** `C05` (`LONG`)
- **Saída:** `hybrid_p50_2_0r_be_trail` (Híbrido 50% 2.0R + BE + Trail 2.0x)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=4)` (lookback `1200h`, incompletas desc.: `0`, 1H desalinhadas: `0`)
- **Cron UTC:** `22 */4 * * *` | **Branch:** `paper-state/c05-long-4h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `5`
- **SHA-256 estado:** `88f317b5e476c53d8595310b1d7a4707dff305c0bf7991078ef061ebaede3d7e`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `139`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `131`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.94 | -0.12% | 1/2 | 0 | — | +0.0000 | 0.12% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.98 | -0.12% | 1/2 | 0 | — | +0.0000 | 0.12% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.97 | -0.06% | 1/2 | 0 | — | +0.0000 | 0.06% | 0 |

## Sinais no último candle `4H` (1)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `AVGOUSDT` | `LONG` | 388.47 | 4.16960806 | 1854322 |
