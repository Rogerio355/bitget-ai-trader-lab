# Paper Trading Scanner — `C43_LS_2R` `2H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-02T02:50:00Z`
- **Último candle `2H` fechado (UTC):** `2027-01-02T02:00:00Z`
- **Estratégia / Lado:** `C43` (`LONG_AND_SHORT`)
- **Saída:** `fixed_2_0r` (Fixo 2.0R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Cron UTC:** `35 */2 * * *` | **Branch:** `paper-state/c43-ls-2h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `14`
- **SHA-256 estado:** `1fbb14da11adde2b5dfeb48b2cd52fcba9054020c573b84252255770b073ad69`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES: `0`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `0`

## Perfis de Observação (máx. 2 posições simultâneas)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 41.36 | -17.27% | 2/2 | 9 | — | +0.0054 | 23.70% | 1 |
| `reference_20_5x` | US\$ 20.00 | US\$ 15.82 | -20.91% | 2/2 | 9 | — | +0.1180 | 21.44% | 1 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 44.45 | -11.09% | 2/2 | 9 | — | -0.0096 | 12.99% | 1 |

## Sinais no último candle `2H` (6)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `MAGMAUSDT` | `LONG` | 3.55368 | 0.6864062 | 137558694 |
| `STRKUSDT` | `LONG` | 0.07197 | 0.00389373 | 11599086 |
| `USUSDT` | `LONG` | 0.00265 | 0.00020105 | 10855153 |
| `FARTCOINUSDT` | `SHORT` | 0.06662 | 0.0027897 | 6362543 |
| `PIEVERSEUSDT` | `LONG` | 4.26743 | 0.15135257 | 2156756 |
| `USELESSUSDT` | `SHORT` | 0.09432 | 0.00468724 | 1259249 |
