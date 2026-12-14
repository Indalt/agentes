@SPEC.md
@perguntas.respostas.md
@RETOMAR.md
@bots/google/plugin/skills/teoria-sistemas-desenvolvimento/SKILL.md

Regras operacionais obrigatórias para o agente desta pasta:
- Consultar `RETOMAR.md` para estado corrente e `MANUTENCAO.md` para fila técnica da central.
- Aplicar e exigir em todo chamado o protocolo `bots/google/plugin/skills/teoria-sistemas-desenvolvimento/SKILL.md` (D-025).
- Escrever e executar testes em estado vermelho antes de criar ou alterar qualquer peça (D-007): `python -m unittest discover -s testes -v`.
- Nunca invocar `colab` ou contêineres de bots diretamente: operar exclusivamente pelos portões `cli/conteiner/conteiner.py`, `cli/colab/colab.py` e `cli/colab/hermes_colab.py`.
- Antes de disparar chamado pago, estimar em 0 s com `cli/conteiner/conteiner.py estimar` (ou deixar `hermes_colab.py` validar viabilidade antes de alocar GPU); se um chamado bater em teto, seguir o diagnóstico medido de `cli/medicao.py` (ajustar turnos ou teto com margem) sem reduzir nem cortar o conteúdo do trabalho (D-026).
- Reservar a sessão principal para arquitetura, testes, portões e verificação; delegar o desenvolvimento pesado dos sistemas-alvo aos bots executores (D-012 a D-014).
- Interagir com o operador humano apenas em linguagem natural concisa; jamais solicitar execução manual de comandos de terminal (D-022).
- Em sessão com modelo leve de operação: apenas traduzir o pedido, acionar portão existente, validar o JSON de saída e relatar; criação ou edição de portões, fichas e testes exige sessão de desenvolvimento com modelo de alta capacidade (D-023).
