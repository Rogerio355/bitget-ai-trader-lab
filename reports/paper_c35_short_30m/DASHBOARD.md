# Paper Trading Scanner — `C35_SHORT_HYBRID` `30m` (Read-Only)

- **Atualizado em (UTC):** `2026-12-31T19:00:00Z`
- **Último candle `30m` fechado (UTC):** `2026-12-31T19:00:00Z`
- **Estratégia / Lado:** `C35` (`SHORT`)
- **Saída:** `hybrid_p50_2_0r_be_trail` (Híbrido 50% 2.0R + BE + Trail 2.0x)
- **Filtro causal:** `LOCAL_EMA100_CAUSAL` | **Desempate:** `volume_24h`
- **Cron UTC:** `12,42 * * * *` | **Branch:** `paper-state/c35-short-30m`
- **Trava de segurança:** `LIVE_TRADING_ENABLED = False` (somente leitura, zero ordens)
- **Ciclos concluídos:** `11`
- **SHA-256 estado:** `55b876f494cf8f2e9c932ed0bee7102e666d7f7f87e5c9968ad51a7506980568`

## Funil de Universo Dinâmico
- Contratos USDT-FUTURES: `0`
- Elegíveis (vol 24h >= US\$ 1M e min_notional <= US\$ 5,00): `0`

## Perfis de Observação (máx. 2 posições simultâneas)

| Perfil | Capital | Equity | Ret. Líq. | Abertas | Fechados | PF | Funding | Max DD | Liq. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `reference_50_5x` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0/2 | 0 | — | +0.0000 | 0.00% | 0 |
| `reference_20_5x` | US\$ 20.00 | US\$ 20.00 | +0.00% | 0/2 | 0 | — | +0.0000 | 0.00% | 0 |
| `reference_50_5x_1pct` | US\$ 50.00 | US\$ 50.00 | +0.00% | 0/2 | 0 | — | +0.0000 | 0.00% | 0 |

## Sinais no último candle `30m` (0)

_Nenhum sinal acionado neste candle._
