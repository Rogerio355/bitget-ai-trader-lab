# BITGET AI TRADER LAB (`bitget-ai-trader-lab`)

Laboratório **novo, autônomo e totalmente isolado** de pesquisa quantitativa, catalogação declarativa e backtests reproduzíveis para **contratos futuros USDT da Bitget**.

> **Aviso de Escopo e Segurança (Somente Pesquisa/Simulação)**
> - Este repositório opera **exclusivamente** para pesquisa, backtesting histórico e validação *paper trading* (somente leitura de dados públicos).
> - **Nenhuma ordem real é enviada.** Este projeto não solicita, não armazena e não aceita chaves de API de negociação (*live trading*).
> - **Isolamento absoluto:** projeto 100% independente em `Rogerio355/bitget-ai-trader-lab`, sem qualquer vínculo de código, histórico, submódulo, pipeline ou credencial com outros repositórios.

---

## Status Atual de Implementação (Honestidade de Pesquisa)

- **Etapa atual:** **Etapa 9 (Concluída — Arquitetura Base Completa) — Camada de validação *paper trading* somente leitura (`bitget_lab.paper`), persistência de *snapshots* SHA-256, relatório de divergência/reconciliação e workflow manual sob demanda (`research_manual.yml`).**
- **Estratégias declarativamente registradas e validadas (`bitget_lab.catalog.StrategyRegistry`):** **122 de 122 templates** (`1.562` configurações-base = `117 × 11` *single-TF* + `5 × 55` pares ordenados `HTF > LTF`)
  - `S01`–`S66`: 66 templates *single-timeframe* (médias EMA/SMA/HMA, osciladores, bandas, canais, volatilidade, volume e tendência).
  - `S67`–`S71`: 5 templates *multi-timeframe* (`HTF > LTF`, usando apenas barras HTF efetivamente fechadas).
  - `C01`–`C51`: 51 templates de *candles / price action* quantificados por OHLC (incluindo `C24` e `C25` com defesa de extremo e ordem stop pendente sem preenchimento retroativo, preservando `C24` sem classificá-lo como engolfo).
- **Estratégias já programadas em motor de backtest e validadas com dados históricos:** **0 de 122** (nenhum resultado de backtest ou métrica foi executado ainda).

---

## Perfis de Conta Configuráveis (Sem Hardcode)

Definidos em `configs/reference_baseline.json` e validados por `bitget_lab.catalog.LabConfig`:

| Perfil | Finalidade | Capital | Alavancagem | Margem Ref./Posição | Máx. Posições Simultâneas |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `reference_baseline` *(padrão)* | Validação realista (`realistic_validation`) | `20.0 USDT` | `10x` | `~2.0 USDT` *(não é o risco)* | `2` |
| `research_unconstrained` | Amostragem estatística fictícia (`research_sampling`) | `10.000.0 USDT` | `10x` | `~200.0 USDT` *(não é o risco)* | `20` |

- **Regra de validação:** o perfil `research_unconstrained` serve exclusivamente para ampliar a amostragem estatística nas fases de triagem e pesquisa, e **nunca** substitui a validação posterior no perfil realista `reference_baseline` (com verificação de *lot size*, *tick size*, mínimo do contrato, taxas, *slippage*, *funding* e liquidação).
- **Timeframes alvo (11 períodos):** `1m`, `3m`, `5m`, `15m`, `30m`, `1H`, `2H` (agregado de `1H` fechado em UTC), `4H`, `6H`, `12H`, `1D`.

---

## Estrutura de Pastas do Repositório

```text
bitget-ai-trader-lab/
├── .github/
│   └── workflows/
│       └── ci.yml                  # CI leve (lint com ruff + testes unitários com pytest)
├── catalog/
│   └── bitget_ai_trader_strategy_catalog_v2.json  # Catálogo canônico V2 (122 templates)
├── configs/
│   └── reference_baseline.json     # Configuração base de referência (sem valores hardcoded)
├── docs/
│   └── ARCHITECTURE.md             # Princípios causais, fronteira de isolamento e plano das 9 etapas
├── reports/
│   └── .gitkeep                    # Artefatos reproduzíveis de execução (CSV/JSON + metadados + SHA)
├── src/
│   └── bitget_lab/
│       ├── __init__.py             # Metadados do pacote e trava explícita live_trading=False
│       ├── catalog/                # [Etapa 2] Modelos declarativos Pydantic e registry dos 122 IDs
│       ├── indicators/             # [Etapa 3] Indicadores técnicos puros e testados
│       ├── candles/                # [Etapa 4] Padrões OHLC C01–C51 (incluindo C24/C25) sem look-ahead
│       ├── engine/                 # [Etapa 5] Execução simulada, ordens pendentes, taxas, funding e conflitos OHLC
│       ├── data/                   # [Etapa 6] Dados públicos Bitget, agregação 2H UTC, cache e qualidade
│       ├── strategies/             # Avaliação causal single-TF e multi-timeframe
│       ├── risk/                   # Sizing pela distância do stop + custos e guardrails de liquidação
│       ├── metrics/                # [Etapas 7–8] Métricas líquidas LONG/SHORT, walk-forward e ranking
│       └── paper/                  # [Etapa 9] Validação paper trading sem envio de ordens reais
├── tests/
│   └── test_smoke.py               # Smoke tests iniciais da Etapa 1
├── .gitignore
├── pyproject.toml
└── README.md
```

---

## Roteiro de Implementação em Etapas Pequenas e Verificáveis

1. **Etapa 1 (Concluída):** Repositório limpo `bitget-ai-trader-lab`, `README.md`, estrutura modular, dependências e CI básico.
2. **Etapa 2 (Concluída):** Modelos declarativos, `StrategyRegistry` validado dos 122 IDs (`S01`–`S71`, `C01`–`C51`), regra `2H` a partir de `1H`, contagem das `1.562` configurações-base e múltiplos perfis de conta (`reference_baseline` e `research_unconstrained`).
3. **Etapa 3 (Concluída):** 22 indicadores técnicos puros e causais (`EMA`, `SMA`, `WMA`, `HMA`, `MACD`, `RSI`, `Estocástico`, `Stoch RSI`, `CCI`, `Williams %R`, `ROC`, `Bollinger`, `Keltner`, `Donchian`, `ATR`, `ADX/DI`, `Supertrend`, `Ichimoku` causal, `Parabolic SAR`, `OBV`, `MFI`, `VWAP móvel` e `volume spike`) com testes sintéticos e prova de causalidade.
4. **Etapa 4 (Concluída):** Padrões quantitativos de candles `C01`–`C51` (incluindo `C24` e `C25` sem renomear `C24` como engolfo, variantes *gap-agnostic*/*strict_gap*, proxies OHLC causais para SFP/Wyckoff e prova de causalidade sem *look-ahead*).
5. **Etapa 5 (Concluída):** Motor de execução simulada, máquina de estados de ordens pendentes, política conservadora (*stop-first* + flag de ambiguidade), custos/*funding*/liquidação por *mark price* (ou proxy OHLC documentado) e camada de risco/sizing nos perfis `reference_baseline` e `research_unconstrained`.
6. **Etapa 6 (Concluída):** Cliente público *read-only* da Bitget (candles, *mark price*, *funding*, specs de contratos, paginação e *backoff*), agregação `2H` UTC, alinhador causal MTF, cache local SHA-256 e relatório de qualidade.
7. **Etapa 7 (Concluída):** Geradores causais para os 122 templates (`S01`–`S71` e `C01`–`C51`), orquestrador de *backtests baseline* em lote com contagem explícita (`planned/executed/failed/discarded`), métricas líquidas (LONG/SHORT/COMBINED) e exportação reproduzível CSV/JSON.
8. **Etapa 8 (Concluída):** Divisão cronológica treino/validação/teste final intocado, *walk-forward* com janelas móveis sem vazamento temporal, otimização controlada em estágios (filtros isolados vs baseline), análise de sensibilidade, *bootstrap*/Monte Carlo de *drawdown* e ranking multi-critério robusto.
9. **Etapa 9 (Concluída):** Modo *paper trading* incremental somente leitura (descarte de candles em formação relativo ao relógio UTC, persistência/retomada de *snapshots* SHA-256, reconciliação *last/mark/funding* e workflow manual `workflow_dispatch` sem envio de ordens reais).

---

## Execução Local dos Testes e Lint

```bash
python3 -m pip install -e ".[dev]"
ruff check src tests
pytest
```
