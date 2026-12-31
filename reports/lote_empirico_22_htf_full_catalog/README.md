# Lote Empírico 22 — Varredura Sistemática dos 122 Templates em `6H`, `12H` e `1D`

- **Fonte de dados:** `batch13-shard-0..4 (Run 52400568469)` — **zero chamadas à API Bitget**.
- **Travas:** `LIVE_TRADING_ENABLED = False`, zero API keys, nenhum holdout novo.
- **Cobertura (`117` não-MTF avaliados por lado em cada TF; puladas: `S67`, `S68`, `S69`, `S70`, `S71`):**
  - `6H`: 20 moedas (`W1`) / 17 (`W2`).
  - `12H`: 20 moedas (`W1`) / 16 (`W2`).
  - `1D`: 20 moedas (`W1`) / 14 (`W2`).
- **Agregação causal `1H -> HTF`:** `incomplete_windows=133`, `misaligned_1h=0`.
- **Fase 1:** `6678` configs (`199700` linhas por moeda/TF/lado).
- **Sobreviventes `taker_taker` (`net > 0`, `>= 55%` moedas pos. em W1 e W2):** `n>=30`: **220 LONG** · **235 SHORT** | `n>=20` (incl. `insufficient_evidence`): **228 LONG** · **235 SHORT**.
- **Referência `maker_taker` (apenas ref., ressalva OHLCV):** `n>=30`: `492` · `n>=20`: `500`.
- **Fase 2 (`taker_taker`, 2 slots, 5x, `volume_24h` exato):** `16` candidatos, `64` sims, `0` liquidações.

## 1. Moedas Curtas para Warmup de EMA100 / EMA200 4H (`W2_2024`)

- `6H` `LOCAL_EMA100_CAUSAL` (<100 barras): HOMEUSDT(0), HYPEUSDT(49), INITUSDT(0), MEUSDT(84), MOVEUSDT(89), SKYAIUSDT(0) · `4H_EMA200_CAUSAL` (<200 barras 4H): HOMEUSDT(0), HYPEUSDT(76), INITUSDT(0), MEUSDT(128), MOVEUSDT(134), SKYAIUSDT(0)
- `12H` `LOCAL_EMA100_CAUSAL` (<100 barras): HOMEUSDT(0), HYPEUSDT(24), INITUSDT(0), MEUSDT(41), MOVEUSDT(44), SKYAIUSDT(0) · `4H_EMA200_CAUSAL` (<200 barras 4H): HOMEUSDT(0), HYPEUSDT(76), INITUSDT(0), MEUSDT(128), MOVEUSDT(134), SKYAIUSDT(0)
- `1D` `LOCAL_EMA100_CAUSAL` (<100 barras): HOMEUSDT(0), HYPEUSDT(11), INITUSDT(0), MEUSDT(20), MOVEUSDT(21), SKYAIUSDT(0) · `4H_EMA200_CAUSAL` (<200 barras 4H): HOMEUSDT(0), HYPEUSDT(76), INITUSDT(0), MEUSDT(128), MOVEUSDT(134), SKYAIUSDT(0)

## 2. Fase 1 — Sobreviventes `taker_taker` | `LONG` (Top 15)

| TF | Estrat. | Saída | Filtro | Gate | W1 tr | W1 %pos | W1 PF | W1 E[R] | W1 St03 | W2 tr | W2 %pos | W2 PF | W2 E[R] | W2 St03 |
|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `1D` | `S65` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `n>=30` | 57 | 70.0% | 2.0068 | +0.6439 | +2774.4 | 39 | 64.29% | 2.1561 | +0.7184 | +2293.9 |
| `1D` | `S04` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `n>=30` | 53 | 75.0% | 1.9212 | +0.5986 | +2293.0 | 31 | 78.57% | 1.896 | +0.5838 | +1350.1 |
| `1D` | `S52` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `n>=30` | 51 | 55.0% | 1.8749 | +0.5739 | +2213.1 | 39 | 64.29% | 1.9316 | +0.6028 | +1852.5 |
| `12H` | `S05` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `n>=30` | 75 | 80.0% | 1.9229 | +0.6010 | +3603.1 | 39 | 81.25% | 1.7142 | +0.4835 | +1344.7 |
| `1D` | `S65` | `fixed_2_0r` | `LOCAL_EMA100_CAUSAL` | `n>=30` | 76 | 75.0% | 1.8598 | +0.4469 | +2763.8 | 52 | 64.29% | 2.2913 | +0.6028 | +2731.4 |
| `1D` | `S09` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `n>=30` | 55 | 75.0% | 1.9672 | +0.6229 | +2460.3 | 37 | 78.57% | 1.6538 | +0.4465 | +1122.2 |
| `12H` | `S05` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `n>=30` | 75 | 80.0% | 1.923 | +0.6010 | +3610.9 | 40 | 81.25% | 1.6504 | +0.4458 | +1215.8 |
| `12H` | `S14` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `n>=30` | 62 | 70.0% | 1.6297 | +0.4337 | +1839.9 | 41 | 81.25% | 1.5917 | +0.4099 | +1166.7 |
| `1D` | `C20` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `n>=30` | 189 | 55.0% | 1.5602 | +0.3952 | +5410.1 | 98 | 85.71% | 1.5645 | +0.3957 | +2801.4 |
| `12H` | `S14` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `n>=30` | 61 | 70.0% | 1.548 | +0.3836 | +1503.1 | 41 | 81.25% | 1.5917 | +0.4099 | +1166.7 |
| `1D` | `S04` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `n>=30` | 65 | 55.0% | 1.5289 | +0.3703 | +1421.3 | 34 | 71.43% | 1.6498 | +0.4433 | +1035.1 |
| `12H` | `C42` | `hybrid_p50_2_0r_be_trail` | `4H_EMA200_CAUSAL` | `n>=30` | 388 | 65.0% | 1.644 | +0.3701 | +10824.2 | 232 | 75.0% | 1.7696 | +0.4554 | +8591.9 |
| `12H` | `S59` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `n>=30` | 91 | 65.0% | 1.5154 | +0.3639 | +2164.4 | 36 | 68.75% | 2.1787 | +0.7320 | +2082.5 |
| `1D` | `C20` | `hybrid_p50_2_0r_be_trail` | `4H_EMA200_CAUSAL` | `n>=30` | 179 | 55.0% | 1.5631 | +0.3312 | +4007.4 | 99 | 85.71% | 2.3703 | +0.7635 | +6488.6 |
| `1D` | `S09` | `hybrid_p50_2_0r_be_trail` | `4H_EMA200_CAUSAL` | `n>=30` | 61 | 70.0% | 1.8186 | +0.3295 | +1463.0 | 42 | 57.14% | 2.4735 | +0.6358 | +2304.2 |

## 3. Fase 1 — Sobreviventes `taker_taker` | `SHORT` (Top 15)

| TF | Estrat. | Saída | Filtro | Gate | W1 tr | W1 %pos | W1 PF | W1 E[R] | W1 St03 | W2 tr | W2 %pos | W2 PF | W2 E[R] | W2 St03 |
|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `12H` | `C49` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `n>=30` | 165 | 75.0% | 1.7354 | +0.4999 | +5053.1 | 49 | 56.25% | 1.9643 | +0.6269 | +2432.7 |
| `12H` | `S53` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `n>=30` | 118 | 70.0% | 1.7563 | +0.5091 | +3883.8 | 39 | 62.5% | 1.716 | +0.4849 | +1260.9 |
| `12H` | `C02` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `n>=30` | 214 | 80.0% | 1.7073 | +0.4837 | +6918.3 | 48 | 62.5% | 2.0203 | +0.6566 | +2647.8 |
| `6H` | `S17` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `n>=30` | 124 | 75.0% | 1.7985 | +0.5358 | +4416.0 | 48 | 58.82% | 1.7006 | +0.4778 | +1770.1 |
| `12H` | `C02` | `hybrid_p50_2_0r_be_trail` | `LOCAL_EMA100_CAUSAL` | `n>=30` | 253 | 90.0% | 1.9675 | +0.4472 | +8403.8 | 50 | 62.5% | 1.9237 | +0.4655 | +1842.6 |
| `12H` | `C02` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `n>=30` | 220 | 85.0% | 1.635 | +0.4409 | +6502.0 | 52 | 68.75% | 1.9355 | +0.6121 | +2622.3 |
| `12H` | `C02` | `hybrid_p50_2_0r_be_trail` | `4H_EMA200_CAUSAL` | `n>=30` | 251 | 85.0% | 1.859 | +0.4225 | +7743.0 | 54 | 62.5% | 1.8665 | +0.4342 | +1802.4 |
| `6H` | `S17` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `n>=30` | 124 | 75.0% | 1.798 | +0.5356 | +4412.4 | 50 | 58.82% | 1.6012 | +0.4181 | +1559.1 |
| `12H` | `C49` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `n>=30` | 157 | 80.0% | 1.6251 | +0.4342 | +3964.7 | 50 | 56.25% | 1.5904 | +0.4129 | +1396.7 |
| `12H` | `S16` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | `n>=30` | 84 | 90.0% | 2.5676 | +0.9123 | +6026.4 | 38 | 56.25% | 1.5818 | +0.4053 | +865.5 |
| `12H` | `S16` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `n>=30` | 85 | 90.0% | 2.5153 | +0.8897 | +5917.4 | 38 | 56.25% | 1.5818 | +0.4053 | +865.5 |
| `12H` | `C43` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | `n>=30` | 537 | 90.0% | 1.5666 | +0.4028 | +15236.4 | 150 | 81.25% | 1.7083 | +0.4874 | +6101.6 |
| `12H` | `C02` | `fixed_2_0r` | `LOCAL_EMA100_CAUSAL` | `n>=30` | 258 | 80.0% | 1.6877 | +0.3763 | +7287.6 | 51 | 56.25% | 1.6949 | +0.3796 | +1584.3 |
| `12H` | `C11` | `hybrid_p50_2_0r_be_trail` | `LOCAL_EMA100_CAUSAL` | `n>=30` | 419 | 80.0% | 1.6994 | +0.3537 | +10248.9 | 110 | 56.25% | 1.6792 | +0.3460 | +2792.2 |
| `12H` | `C43` | `fixed_2_0r` | `4H_EMA200_CAUSAL` | `n>=30` | 664 | 90.0% | 1.6044 | +0.3405 | +18326.3 | 205 | 75.0% | 1.6157 | +0.3453 | +5963.9 |

## 4. Fase 2 — Carteira Multi-Ativo (`reference_50_5x`, `taker_taker`)

| TF | Lado | Estrat. | Saída | Filtro | W1 tr | W1 Ret% | W1 PF | W1 E[R] | W1 DD% | W1 St03% | W2 tr | W2 Ret% | W2 PF | W2 E[R] | W2 DD% | W2 St03% | Liq |
|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `1D` | `LONG` | `S65` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | 26* | 34.1% | 2.0008 | 0.7068 | 13.92% | 27.82% | 15* | 30.19% | 3.0318 | 1.072 | 13.4% | 26.38% | 0 |
| `12H` | `LONG` | `S05` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | 34 | 64.69% | 2.4631 | 0.8172 | 14.23% | 55.9% | 13* | 29.1% | 2.9775 | 1.0431 | 8.49% | 24.03% | 0 |
| `12H` | `LONG` | `S05` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 36 | 58.12% | 2.2002 | 0.7158 | 15.56% | 49.42% | 13* | 29.1% | 2.9775 | 1.0431 | 8.49% | 24.03% | 0 |
| `12H` | `SHORT` | `C02` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | 43 | 73.57% | 2.2452 | 0.7241 | 15.07% | 55.08% | 29* | 28.42% | 1.608 | 0.5065 | 12.47% | 21.78% | 0 |
| `6H` | `SHORT` | `C47` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 82 | 68.85% | 1.4728 | 0.3679 | 24.27% | 43.97% | 67 | 24.21% | 1.233 | 0.2343 | 18.99% | 13.26% | 0 |
| `6H` | `LONG` | `S14` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 85 | 47.26% | 1.3234 | 0.2858 | 24.7% | 31.39% | 27* | 21.26% | 1.6901 | 0.4667 | 20.65% | 13.62% | 0 |
| `1D` | `SHORT` | `C25` | `hybrid_p50_2_0r_be_trail` | `LOCAL_EMA100_CAUSAL` | 38 | 24.41% | 1.625 | 0.3079 | 12.73% | 9.73% | 15* | 18.88% | 2.8053 | 0.6328 | 7.72% | 13.91% | 0 |
| `6H` | `SHORT` | `S17` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 37 | 16.69% | 1.3133 | 0.3065 | 18.1% | 3.08% | 23* | 23.51% | 1.669 | 0.5322 | 16.08% | 16.09% | 0 |
| `6H` | `SHORT` | `S17` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | 37 | 16.69% | 1.3131 | 0.3066 | 18.11% | 3.04% | 24* | 21.1% | 1.5616 | 0.4685 | 17.67% | 13.58% | 0 |
| `1D` | `LONG` | `S52` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | 28* | 47.22% | 2.1353 | 0.7439 | 11.87% | 39.84% | 20* | 12.45% | 1.5149 | 0.3327 | 12.59% | 9.12% | 0 |
| `1D` | `SHORT` | `C09` | `hybrid_p50_2_0r_be_trail` | `4H_EMA200_CAUSAL` | 36 | 9.92% | 1.2722 | 0.1674 | 11.64% | -1.65% | 18* | 18.57% | 2.315 | 0.4971 | 9.64% | 15.61% | 0 |
| `6H` | `LONG` | `S14` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | 85 | 47.89% | 1.3332 | 0.2858 | 24.81% | 32.2% | 25* | 7.18% | 1.2304 | 0.2301 | 19.0% | -0.24% | 0 |
| `12H` | `SHORT` | `C49` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | 41 | 65.76% | 1.9379 | 0.692 | 21.0% | 44.07% | 28* | 3.05% | 1.0676 | 0.1016 | 18.92% | -3.99% | 0 |
| `12H` | `LONG` | `S14` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | 29* | 2.99% | 1.0671 | 0.0672 | 18.61% | -4.72% | 16* | 3.15% | 1.1512 | 0.0999 | 13.87% | -0.83% | 0 |
| `12H` | `SHORT` | `S53` | `fixed_3_5r` | `LOCAL_EMA100_CAUSAL` | 42 | 0.46% | 1.0066 | 0.0527 | 24.22% | -12.89% | 14* | 14.1% | 1.717 | 0.5772 | 11.17% | 10.02% | 0 |
| `1D` | `LONG` | `S04` | `fixed_3_5r` | `4H_EMA200_CAUSAL` | 19* | -10.49% | 0.6169 | -0.3004 | 13.59% | -15.89% | 12* | 21.86% | 2.8155 | 0.8495 | 10.19% | 18.66% | 0 |

## 5. Baselines Ativos HTF (`LONG_AND_SHORT`, `taker_taker`)

| Baseline | Janela | Perfil | Trades | WR% | Ret% | PF | E[R] | DD% | St03% | Liq |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `S32_LS_HYBRID` | `W1_2025_2026_BEAR_MIX` | `reference_50_5x` | 227 | 38.77% | 88.65% | 1.3703 | 0.169 | 23.38% | 59.32% | 0 |
| `S32_LS_HYBRID` | `W1_2025_2026_BEAR_MIX` | `reference_20_5x` | 219 | 40.18% | 81.75% | 1.3904 | 0.17 | 27.58% | 55.26% | 0 |
| `S14_LS_2R` | `W1_2025_2026_BEAR_MIX` | `reference_50_5x` | 118 | 42.37% | 63.33% | 1.4136 | 0.2402 | 15.39% | 43.14% | 0 |
| `S14_LS_2R` | `W1_2025_2026_BEAR_MIX` | `reference_20_5x` | 97 | 40.21% | 32.93% | 1.2708 | 0.1705 | 20.39% | 15.83% | 0 |
| `C43_LS_3_5R` | `W1_2025_2026_BEAR_MIX` | `reference_50_5x` | 202 | 31.19% | 203.61% | 1.4428 | 0.3224 | 29.12% | 144.38% | 0 |
| `C43_LS_3_5R` | `W1_2025_2026_BEAR_MIX` | `reference_20_5x` | 198 | 32.32% | 238.78% | 1.4665 | 0.3707 | 27.62% | 170.25% | 0 |
| `S32_LS_HYBRID` | `W2_2024_BULL_MIX` | `reference_50_5x` | 108 | 42.59% | 77.71% | 1.6904 | 0.3006 | 10.8% | 63.92% | 0 |
| `S32_LS_HYBRID` | `W2_2024_BULL_MIX` | `reference_20_5x` | 101 | 40.59% | 31.6% | 1.3627 | 0.1344 | 13.97% | 19.12% | 0 |
| `S14_LS_2R` | `W2_2024_BULL_MIX` | `reference_50_5x` | 61 | 52.46% | 73.39% | 1.9711 | 0.5359 | 13.46% | 64.03% | 0 |
| `S14_LS_2R` | `W2_2024_BULL_MIX` | `reference_20_5x` | 54 | 44.44% | 28.42% | 1.4034 | 0.2956 | 22.81% | 19.85% | 0 |
| `C43_LS_3_5R` | `W2_2024_BULL_MIX` | `reference_50_5x` | 121 | 33.88% | 156.06% | 1.7585 | 0.4625 | 24.6% | 132.7% | 0 |
| `C43_LS_3_5R` | `W2_2024_BULL_MIX` | `reference_20_5x` | 124 | 31.45% | 96.62% | 1.581 | 0.3525 | 33.76% | 77.69% | 0 |

_`*` indica `insufficient_evidence` (`< 30` trades fechados)._

## 6. Ressalvas

- offline_cache_only: zero chamadas à API pública da Bitget; dados carregados exclusivamente do cache local do Lote 13 (batch13-shard-0..4, Run 52400568469).
- no_new_holdout_unlocked: estudo multi-regime sobre W1_2025_2026_BEAR_MIX (20 moedas) e W2_2024_BULL_MIX (17 moedas reais) sem desbloquear nenhum holdout novo.
- mtf_htf_skipped: as 5 estratégias MTF (S67, S68, S69, S70, S71) foram explicitamente puladas em 6H, 12H e 1D por ausência de série HTF superior a 4H no cache (4H é menor que 6H/12H/1D e causaria MTF inválido ou look-ahead).
- ema_warmup_htf: em 1D (e parcialmente 12H), moedas listadas em 2024 (ex.: CATIUSDT, MEUSDT, MOVEUSDT, HYPEUSDT) não atingem 100 barras para `LOCAL_EMA100_CAUSAL` nem 200 barras 4H para `4H_EMA200_CAUSAL`; todas estão reportadas em `availability_and_warmup.csv` com zero imputação.
- insufficient_evidence_flag: configs com < 30 trades em W1 ou W2 são explicitamente marcadas com `insufficient_evidence=True`, mesmo quando passam o gate auxiliar `n >= 20`.
- taker_taker_primary: seleção e Fase 2 utilizam exclusivamente `taker_taker` (via `simulate_htf_bidirectional_portfolio`, lookback 24h exato: 6H=4, 12H=2, 1D=1).
- maker_taker_ohlcv_ref_only: números `maker_taker` na Fase 1 servem apenas como referência — barras OHLCV não modelam fila do livro de ofertas, execução parcial nem non-fill; stop-loss, trailing e breakeven são sempre taker (0,06% / 3 bps).
- availability_2024: INITUSDT, HOMEUSDT e SKYAIUSDT inexistem em W2_2024 (zero imputação).
