# Arquitetura e Regras Inegociáveis — BITGET AI TRADER LAB

## 1. Fronteira de Isolamento
- Repositório exclusivo: `Rogerio355/bitget-ai-trader-lab`.
- Nenhum código, configuração, workflow, branch, submódulo ou credencial é compartilhado com outros projetos.
- Operação restrita a **pesquisa, simulação histórica e paper trading read-only** (`LIVE_TRADING_ENABLED = False`).

## 2. Regras Causais do Motor Quantitativo
1. **Zero Look-Ahead:** sinais são avaliados estritamente após o fechamento do candle (`t`). Entradas a mercado ocorrem apenas na abertura de `t+1` (ou via ordem pendente armada após o fechamento de `t` e avaliada a partir de `t+1`).
2. **Multi-Timeframe (MTF) Causal:** barras de timeframe superior (`HTF`) só ficam visíveis para o timeframe inferior (`LTF`) após o timestamp real de fechamento da barra `HTF`.
3. **Agregação 2H:** construída exclusivamente a partir de pares consecutivos de candles `1H` fechados e alinhados ao UTC, com validação de continuidade.
4. **Conflito Intrabar (Stop + Alvo no mesmo candle):** na ausência de dados intrabar/tick que resolvam a ordem cronológica, aplica-se por padrão a regra conservadora (**stop acionado primeiro**) e registra-se a ocorrência de barra ambígua.
5. **Máquina de Estados para Ordens Pendentes (ex.: C24 / C25):**
   - Armamento somente após fechamento do candle de confirmação (`B`).
   - Cancelamento automático caso o nível de invalidação (ex.: mínima do padrão em `C24`) seja rompido antes do gatilho, ou após expiração de `N` barras.
   - Tratamento explícito de *gaps* de abertura e *slippage* adverso.
6. **Custos e Risco Reais:**
   - Dimensionamento de posição baseado no risco monetário máximo permitido e na distância até o *stop* (incluindo taxas *maker/taker*, *slippage* e *funding* nos timestamps reais de liquidação).
   - Verificação prévia de `tick_size`, `lot_size`, ordem mínima, alavancagem máxima e preço estimado de liquidação (*mark price* ou proxy conservador documentado).
