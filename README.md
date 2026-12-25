# BITGET AI TRADER LAB (`bitget-ai-trader-lab`)

Laboratório **novo, autônomo e totalmente isolado** de pesquisa quantitativa, catalogação declarativa e backtests reproduzíveis para **contratos futuros USDT da Bitget**.

> **Aviso de Escopo e Segurança (Somente Pesquisa/Simulação)**
> - Este repositório opera **exclusivamente** para pesquisa, backtesting histórico e validação *paper trading* (somente leitura de dados públicos).
> - **Nenhuma ordem real é enviada.** Este projeto não solicita, não armazena e não aceita chaves de API de negociação (*live trading*).
> - **Isolamento absoluto:** projeto 100% independente em `Rogerio355/bitget-ai-trader-lab`, sem qualquer vínculo de código, histórico, submódulo, pipeline ou credencial com outros repositórios.

---

## Status Atual de Implementação (Honestidade de Pesquisa)

- **Etapa atual:** **Etapa 1 — Estrutura inicial, especificação canônica, dependências e CI leve.**
- **Estratégias catalogadas na especificação (`catalog/bitget_ai_trader_strategy_catalog_v2.json`):** **122 templates**
  - `S01`–`S66`: 66 templates *single-timeframe* (médias EMA/SMA/HMA, osciladores, bandas, canais, volatilidade, volume e tendência).
  - `S67`–`S71`: 5 templates *multi-timeframe* (`HTF > LTF`, usando apenas barras HTF efetivamente fechadas).
  - `C01`–`C51`: 51 templates de *candles / price action* quantificados por OHLC (incluindo `C24` e `C25` com defesa de extremo e ordem stop pendente sem preenchimento retroativo).
- **Estratégias já programadas e validadas em backtest neste momento:** **0 de 122** (nenhum resultado de backtest ou métrica foi executado ainda).

---

## Parâmetros Iniciais de Referência (100% Configuráveis)

Definidos em `configs/reference_baseline.json` apenas como referência inicial configurável (nunca fixados no código):

| Parâmetro | Valor de Referência | Observação Obrigatória |
| :--- | :--- | :--- |
| Capital total | `20.0 USDT` | Configurável |
| Alavancagem inicial | `10x` | Configurável e limitada pelas specs do contrato |
| Margem indicativa por posição | `~2.0 USDT` | **Margem não é risco por operação** |
| Exposição nominal indicativa | `~20.0 USDT` | Verificar *lot size*, *tick size* e mínimo do contrato |
| Posições simultâneas máximas | `2` | Configurável com limite de risco agregado |
| Timeframes alvo | `1m`, `3m`, `5m`, `15m`, `30m`, `1H`, `2H`, `4H`, `6H`, `12H`, `1D` | `2H` agregado a partir de candles `1H` fechados (UTC) |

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
2. **Etapa 2 (Próxima):** Modelos declarativos e *registry* dos 122 IDs (`S01`–`S71`, `C01`–`C51`), validando unicidade, integridade e contagens do catálogo JSON.
3. **Etapa 3:** Indicadores técnicos puros + suíte de testes unitários com séries sintéticas.
4. **Etapa 4:** Padrões de candles `C01`–`C51` (incluindo `C24` e `C25` sem renomear `C24` como engolfo) com testes estritos de causalidade.
5. **Etapa 5:** Motor de execução simulada e máquina de estados de ordens *stop* pendentes (política conservadora quando *stop* e alvo tocam na mesma barra).
6. **Etapa 6:** Coleta de dados históricos públicos da Bitget (candles, *mark price*, *funding*, especificações de contratos), agregação `2H` UTC e cache local.
7. **Etapa 7:** Execução em lotes dos *backtests baseline* com geração de relatórios CSV/JSON reproduzíveis.
8. **Etapa 8:** Divisão cronológica treino/validação/teste, *walk-forward*, otimização em estágios e ranking robusto.
9. **Etapa 9:** Modo *paper trading* (somente leitura) sem envio de ordens reais.

---

## Execução Local dos Testes e Lint

```bash
python3 -m pip install -e ".[dev]"
ruff check src tests
pytest
```
