# Paper Trading Scanner — `S32_LS_HYBRID` `6H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-01T20:33:56Z`
- **Último candle `6H` fechado (UTC):** `2027-01-01T18:00:00Z`
- **Estratégia / Lado:** `S32` (`LONG_AND_SHORT`)
- **Saída:** `hybrid_p50_2_0r_be_trail` (Híbrido 50% 2.0R + BE + Trail 2.0x)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Agregação:** `aggregate_1h_to_htf(hours=6)` (lookback `1440h`, incompletas desc.: `1`, 1H desalinhadas: `0`)
- **Cron UTC:** `50 */6 * * *` | **Branch:** `paper-state/s32-ls-6h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `8`
- **SHA-256 estado:** `cbc3c9828a792b31dd330e2b9a01cb10110845616f66063e70f2b976a7544a19`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES ativos: `927`
- Perpétuos cripto limpos: `904`
- Vol 24h >= US\$ 1M: `97`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `90`

## Perfis de Observação (máx. 2 posições simultâneas, `taker_taker`)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 49.98 | -0.04% | 2/2 | 0 | — | +0.0045 | 0.05% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 19.99 | -0.04% | 2/2 | 0 | — | +0.0016 | 0.05% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 49.99 | -0.02% | 2/2 | 0 | — | +0.0020 | 0.03% | 0 |

## Sinais no último candle `6H` (3)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `ANTUSDT` | `SHORT` | 142.71 | 3.38731511 | 46337825 |
| `VVVUSDT` | `LONG` | 39.153 | 1.75673024 | 5227270 |
| `APTUSDT` | `SHORT` | 0.3276 | 0.01011747 | 2105512 |
