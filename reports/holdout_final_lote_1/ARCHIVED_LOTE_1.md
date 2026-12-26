# Arquivo Formal — Lote Empírico 1 (ENCERRADO)

- **Status:** ENCERRADO E ARQUIVADO (PR #10, PR #11 e PR #12 mesclados na `main`).
- **Janela avaliada:** `2025-01-01T00:00:00Z` a `2026-01-01T00:00:00Z` (exclusivo).
- **Holdout final de 20% (`2025-10-19` a `2025-12-31` UTC):** CONSUMIDO em avaliação única (`holdout_unlock_count = 1`, Run `51866021354`).
- **Veredito real:** **0 de 5** candidatos aprovados no holdout de Q4/2025:
  1. `BTCUSDT | 4H | S59 | LONG_AND_SHORT` — REPROVADA (`-2,59%` em `reference_baseline`)
  2. `BTCUSDT | 4H | S04 | LONG_AND_SHORT` — REPROVADA (`-7,56%` em `reference_baseline`)
  3. `BTCUSDT | 4H | C44 | LONG` — REPROVADA (`-1,71%` em `reference_baseline`)
  4. `SOLUSDT | 1H | C24 | LONG | volume_confirm` — REPROVADA (`-5,29%` em `reference_baseline`)
  5. `SOLUSDT | 1H | C24 | LONG | atr_activity` — REPROVADA (`-8,34%` em `reference_baseline`)

## Regra de Integridade Científica
O holdout de Q4/2025 **NÃO pode ser reutilizado** para recalibrar estas 5 estratégias. Qualquer nova pesquisa deve ocorrer em novo ciclo experimental (**Lote Empírico 2**) com janela histórica multi-regime ampliada e **novo holdout selado em 2026**.
