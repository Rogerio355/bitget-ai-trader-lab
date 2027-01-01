# Paper Trading Scanner — `C43_LS_2R` `2H` (Read-Only)

- **Atualizado em (UTC):** `2027-01-01T03:01:52Z`
- **Último candle `2H` fechado (UTC):** `2027-01-01T02:00:00Z`
- **Estratégia / Lado:** `C43` (`LONG_AND_SHORT`)
- **Saída:** `fixed_2_0r` (Fixo 2.0R)
- **Filtro causal:** `4H_EMA200_CAUSAL` | **Desempate:** `volume_24h`
- **Cron UTC:** `35 */2 * * *` | **Branch:** `paper-state/c43-ls-2h`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `11`
- **SHA-256 estado:** `0b921f1eba27ecb170afefb13ba5f6d7a16c81ae7b5b0f487b8215924ccad406`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES: `0`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `0`

## Perfis de Observação (máx. 2 posições simultâneas)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 38.15 | -23.70% | 2/2 | 5 | — | +0.0082 | 23.70% | 1 |
| `reference_20_5x` | US\$ 20.00 | US\$ 16.18 | -19.09% | 2/2 | 5 | — | +0.1346 | 19.09% | 1 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 43.89 | -12.21% | 2/2 | 5 | — | +0.0045 | 12.21% | 1 |

## Sinais no último candle `2H` (33)

| Moeda | Lado | Close | ATR14 | Volume 24h (USDT) |
|---|---|---:|---:|---:|
| `ANTUSDT` | `LONG` | 142.98 | 2.41780321 | 190706020 |
| `MAGMAUSDT` | `LONG` | 2.60689 | 1.00130907 | 169804845 |
| `XRPUSDT` | `SHORT` | 0.739 | 0.00886643 | 66460539 |
| `HYPEUSDT` | `LONG` | 69.617 | 1.17321835 | 44199426 |
| `HOMEUSDT` | `LONG` | 0.00964 | 0.00115842 | 33196240 |
| `CLUSDT` | `SHORT` | 80.876 | 0.74582941 | 28391401 |
| `SPCXUSDT` | `LONG` | 153.12 | 1.35568784 | 16120087 |
| `PEPEUSDT` | `LONG` | 3.7171e-06 | 6e-08 | 14507734 |
| `OPENAIUSDT` | `LONG` | 1392.9 | 11.53195931 | 9465547 |
| `RIVERUSDT` | `LONG` | 1.1968 | 0.08429361 | 8865669 |
| `MSTUUSDT` | `SHORT` | 5.2792 | 0.19489393 | 5456100 |
| `APTUSDT` | `SHORT` | 0.3196 | 0.0057847 | 5187428 |
| `XLMUSDT` | `SHORT` | 0.10603 | 0.001559 | 4604889 |
| `NBISUSDT` | `SHORT` | 85.67 | 1.16255697 | 4042961 |
| `UNIUSDT` | `LONG` | 4.764 | 0.08701139 | 3278935 |
