# Lote Empírico 14 — Estudo Controlado de `tie_breaker` Causal

- **Fonte de dados:** cache local do Lote 13 (`batch13-shard-0..4`, Run `52400568469`) — **zero chamadas à API Bitget**.
- **Travas:** `LIVE_TRADING_ENABLED = False`, zero API keys, nenhum holdout novo desbloqueado.
- **Escopo:** `220` simulações (`8` estratégias × `11` pares estratégia/exec × `2` janelas × `2` perfis × `5` tie_breakers).
- **Liquidations:** `0` em todas as `220` simulações.
- **Paridade vs Lote 13 (`C43_LS_2R | volume_24h`):** idêntica até a segunda casa decimal (`1776 / +2501.38% / DD 66.73%`, `1776 / +2452.26% / DD 66.56%`, `1055 / +508.04% / DD 53.43%`, `1055 / +491.57% / DD 53.44%`).

## 1. Ranking Médio Consolidado (44 fatias = W1 + W2 × 11 braços × 2 perfis)

| Critério | Rank Médio | Vitórias (#1) | Bate `vol_24h` | Ret. Médio (Δ) | Ret. Mediano (Δ) | PF Médio (Δ) | PF Mediano | E[R] Médio | DD Médio | St01 Médio | St03 Médio | Liq. | rej_maxP | rej_minQ | rej_minN | rej_liqS |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `adx_14_desc` | 2.909 | 7 | 24/44 | 349.42% (+154.12pp) | 55.00% (+1.25pp) | 1.1684 (+0.0142) | 1.1643 | 0.1134 | 36.54% | 332.61% | 298.99% | 0 | 43516 | 33 | 248 | 60 |
| `signal_body_atr_desc` | 2.909 | 11 | 24/44 | 200.15% (+4.84pp) | 48.35% (+1.21pp) | 1.1766 (+0.0224) | 1.1555 | 0.1146 | 36.61% | 187.67% | 162.71% | 0 | 43558 | 35 | 352 | 64 |
| `distance_ema200_4h_desc` | 2.932 | 1 | 28/44 | 324.63% (+129.33pp) | 49.73% (+1.80pp) | 1.1729 (+0.0187) | 1.1412 | 0.1128 | 35.77% | 310.85% | 283.3% | 0 | 43303 | 33 | 251 | 64 |
| `atr_pct_desc` | 2.955 | 14 | 25/44 | 358.27% (+162.96pp) | 50.75% (+1.08pp) | 1.1613 (+0.0071) | 1.1170 | 0.1119 | 35.24% | 342.31% | 310.39% | 0 | 43372 | 38 | 268 | 69 |
| `volume_24h` | 3.295 | 11 | 0/44 | 195.3% (+0.00pp) | 48.88% (+0.00pp) | 1.1542 (+0.0000) | 1.1406 | 0.1081 | 35.86% | 183.46% | 159.77% | 0 | 43549 | 30 | 247 | 64 |

> **Aviso de outlier:** a média aritmética de retorno (`avg_net_return_pct`) é fortemente distorcida por `C43_LS_2R` em `W1_2025_2026` (`+1675%` a `+5822%`). Avalie principalmente **Rank Médio**, **Retorno Mediano** e **estabilidade entre regimes**.

## 2. Comparativo por Janela (`W1_2025_2026_BEAR_MIX` vs `W2_2024_BULL_MIX`)

| Janela | Critério | Rank Médio | Vitórias (#1) | Bate `vol_24h` | Ret. Médio (Δ) | PF Médio | E[R] Médio | DD Médio | St03 Médio | Liq. |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `W1_2025_2026_BEAR_MIX` | `adx_14_desc` | 2.227 | 7 | 16/22 | 627.61% (+321.53pp) | 1.1869 | 0.1151 | 40.62% | 545.8% | 0 |
| `W1_2025_2026_BEAR_MIX` | `distance_ema200_4h_desc` | 2.773 | 1 | 16/22 | 571.6% (+265.53pp) | 1.2004 | 0.1187 | 39.47% | 508.02% | 0 |
| `W1_2025_2026_BEAR_MIX` | `signal_body_atr_desc` | 3.0 | 6 | 13/22 | 315.62% (+9.54pp) | 1.1911 | 0.1107 | 41.18% | 260.81% | 0 |
| `W1_2025_2026_BEAR_MIX` | `atr_pct_desc` | 3.455 | 3 | 11/22 | 638.88% (+332.80pp) | 1.1675 | 0.1082 | 38.53% | 562.62% | 0 |
| `W1_2025_2026_BEAR_MIX` | `volume_24h` | 3.545 | 5 | 0/22 | 306.08% (+0.00pp) | 1.1534 | 0.1019 | 40.84% | 255.13% | 0 |
| `W2_2024_BULL_MIX` | `atr_pct_desc` | 2.455 | 11 | 14/22 | 77.65% (-6.88pp) | 1.1551 | 0.1156 | 31.95% | 58.17% | 0 |
| `W2_2024_BULL_MIX` | `signal_body_atr_desc` | 2.818 | 5 | 11/22 | 84.67% (+0.15pp) | 1.1621 | 0.1185 | 32.05% | 64.61% | 0 |
| `W2_2024_BULL_MIX` | `volume_24h` | 3.045 | 6 | 0/22 | 84.53% (+0.00pp) | 1.1551 | 0.1144 | 30.87% | 64.41% | 0 |
| `W2_2024_BULL_MIX` | `distance_ema200_4h_desc` | 3.091 | 0 | 12/22 | 77.66% (-6.87pp) | 1.1455 | 0.1068 | 32.08% | 58.57% | 0 |
| `W2_2024_BULL_MIX` | `adx_14_desc` | 3.591 | 0 | 8/22 | 71.23% (-13.30pp) | 1.1498 | 0.1117 | 32.46% | 52.18% | 0 |

## 3. Veredito Honesto

- Todos os 4 critérios alternativos superaram ligeiramente o baseline `volume_24h` em **rank médio** (`2.909–2.955` vs `3.295`) e **retorno mediano** (`+1.08pp` a `+1.80pp`), sem nenhuma liquidação.
- Porém **nenhum critério dominou os dois regimes simultaneamente**:
  - `adx_14_desc` liderou em `W1_2025_2026` (`rank 2.227`, `16/22`), mas ficou em **último** em `W2_2024` (`rank 3.591`, `Δ -13.30pp`).
  - `atr_pct_desc` liderou em `W2_2024` (`rank 2.455`, `11/22` vitórias), mas caiu para **4º** em `W1_2025_2026` (`rank 3.455`).
  - `signal_body_atr_desc` foi o mais equilibrado entre regimes (`3.000` em W1, `2.818` em W2), porém aumentou `rej_minN` (`352` vs `247–268`) por stops ATR mais largos.
  - `distance_ema200_4h_desc` teve a maior taxa de vitória contra o baseline (`28/44`, mediano `+1.80pp`), mas apenas `1` vitória #1 e ligeira perda média em `W2_2024` (`-6.87pp`).
- **Recomendação:** manter os 10 scanners ativos intactos em `volume_24h` (sem trocar parâmetros em voo). Se desejar testar em shadow A/B futuro, `adx_14_desc` e `distance_ema200_4h_desc` são os melhores candidatos.

## 4. Ressalvas

- `maker_taker` em barras OHLCV não modela fila de livro, execução parcial nem não-preenchimento (non-fill); stops/trailing/BE são sempre taker.
- `W2_2024_BULL_MIX` exclui `INITUSDT`, `HOMEUSDT` e `SKYAIUSDT` (inexistentes em 2024, zero imputação).
