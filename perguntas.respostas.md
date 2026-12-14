# Racional Arquitetural do AGENTES (Guia Obrigatório para Agentes)

Documento de leitura permanente para qualquer modelo que opere ou desenvolva a central `AGENTES`, em conjunto com `SPEC.md`, `RETOMAR.md` e `bots/google/plugin/skills/teoria-sistemas-desenvolvimento/SKILL.md`. Todas as diretrizes abaixo são ordens operacionais dirigidas aos agentes.

## Missão e Escopo

**P: Qual é a função exata da central `AGENTES`?**
R: Governar, isolar, tarifar e auditar bots de IA de terceiros para concluir o **desenvolvimento estrutural** de sistemas-alvo locais (arquitetura, esquemas, contratos, refatoração de código, saneamento de pendências e suítes de testes), sem jamais operar a produção final desses sistemas (D-012, D-021, D-025).

**P: Por que a central não constrói agentes próprios do zero nem confia nas promessas dos bots baixados?**
R: Reimplementar laços de ferramentas que agentes abertos já oferecem desperdiça esforço de engenharia (D-020). Em contrapartida, bots de terceiros costumam baixar código externo em tempo de execução, guardar estado entre sessões e aprovar o próprio trabalho com viés otimista. Por isso, o `AGENTES` aproveita o motor do bot adquirido (como o Hermes fixado por digest `sha256`), mas impõe por fora todas as garantias: ausência de internet, chave retida no porteiro, sistema de arquivos somente leitura, memória descartável e validação externa determinística (D-021, §4).

**P: Por que a skill `teoria-sistemas-desenvolvimento` é uma dependência técnica bloqueante nos portões?**
R: Sem método formal de engenharia de sistemas, agentes autônomos cometem cinco erros previsíveis: (1) usam IA onde um script determinístico bastaria, ou tentam chamadas monolíticas sem sonda prévia (violando Cynefin/Snowden); (2) aplicam remendos superficiais em vez de atacar o gargalo estrutural e ignoram atrasos de inicialização vs. custo de turnos (violando Meadows); (3) criam cascatas circulares de `regex` e exceções fixas para problemas semânticos (violando Ashby); (4) paralisam o desenvolvimento devolvendo listas de perguntas já respondidas pelos precedentes do próprio projeto, ou inventam regras sem lastro documental (violando Klein ancorado em evidência); (5) enfraquecem testes para simular sucesso (violando Goodhart). Por isso, os portões `conteiner.py` e `hermes_colab.py` recusam abrir qualquer execução se `SKILL.md` não estiver íntegra e a injetam obrigatoriamente no chamado do bot (D-025, §7.1).

## Governança e Operação

**P: Como o agente orquestrador deve interagir com o operador humano?**
R: Exclusivamente em linguagem natural clara e concisa neste chat. O agente orquestrador nunca pede que o operador humano digite comandos de terminal: toda chamada de execução, inspeção ou limpeza é disparada pelo próprio agente orquestrador através dos portões de `cli/` (D-022).

**P: Qual é a fronteira entre sessão de operação e sessão de desenvolvimento na própria central `AGENTES`?**
R: Modelos leves de operação apenas traduzem objetivos, acionam portões já validados, leem o JSON de retorno e relatam o resultado. Criar ou modificar portões, porteiro, fichas técnicas ou testes da central exige sessão de desenvolvimento com modelo de alta capacidade analítica e escrita prévia dos testes em estado vermelho (D-007, D-023).

**P: Quando o agente orquestrador deve parar e pedir autorização humana explícita, e quando o bot executor deve decidir sozinho?**
R: Fronteiras de **custo, hardware pago e escopo de segurança** (usar `--aprovado` em GPU/TPU do Colab, elevar tetos financeiros em `config.json`, escrever diretamente sobre repositório original ou incluir novas pastas em `cli/projetos.json`) exigem sempre autorização humana prévia (D-017, §8.1). Já **pendências técnicas e conceituais internas do sistema-alvo** durante construção em diretório de saída isolado (com o projeto de origem em modo somente leitura) devem ser resolvidas e decididas autonomamente pelo bot executor com base nos precedentes documentados do projeto-alvo, registrando obrigatoriamente cada decisão e seu precedente em arquivo auditável (D-025, Etapa 4 da `SKILL.md`).

## Roteamento e Custos

**P: Como escolher entre script Python local, contêiner Docker local e GPU remota no Colab?**
R: Pela classificação de domínio da Etapa 1 de `teoria-sistemas-desenvolvimento` (§7.1):
1. *Tarefa determinística (Claro):* script Python local (R$ 0, segundos).
2. *Engenharia ou decisão arquitetural focal (Complicado focal):* Hermes no Docker local (`cli/conteiner/conteiner.py`), onde a imagem já está pronta (abre em ~2 s), com modelo forte (`gemini-4-hydrogen`), até 6 turnos e teto curto por chamado.
3. *Fila extensa de desenvolvimento ou refatoração/validação pesada em lote (Complicado em escala):* Hermes na GPU do Colab (`cli/colab/hermes_colab.py`), rodando modelo aberto local (`vLLM`) numa sessão única que dilui o tempo de preparo da VM, consumindo unidades do Colab sem custo por turno na API paga.
4. *Combinação inédita sem histórico em `cli/registro.jsonl` (Complexo):* uma única sonda mínima controlada antes de qualquer lote.

**P: Como funcionam os tetos financeiros e os saldos?**
R: Os bots nunca consomem cotas interativas dos planos de conversação do orquestrador (D-012). Na API dedicada, o `porteiro.py` contabiliza tokens em tempo real (gravando a cada bloco `SSE` para não perder custo em quedas ou timeouts), bloqueia no `teto_por_chamado_brl` e impede novas aberturas no `teto_total_brl` (D-013, §4.2). Saldos de contas compartilhadas nunca são fixados em documentos estáticos: são lidos sob demanda (D-019).

**P: Como a central mede custos continuamente, evita desperdício no Colab e reage a tetos sem reduzir o conteúdo do trabalho?**
R: Todo chamado grava `bytes_entrada`, `tokens_entrada`, `tokens_saida`, `requisicoes` e `custo_brl` em `cli/registro.jsonl`, alimentando `cli/medicao.py` em três níveis hierárquicos (D-026, §7.3):
1. *Nível 1 (`projeto+bot`, margem `1.20`):* métrica própria do projeto-alvo com aquele bot (prevalece assim que houver medição real);
2. *Nível 2 (`bot_geral`, margem `1.30`):* aprendizado contínuo do bot acumulado em projetos anteriores, para começar um projeto novo já calibrado;
3. *Nível 3 (`fisico_base`, margem `1.35`):* limites físicos do modelo e da placa (razão bytes/token, janela máxima de contexto útil e tempo de preparo da VM).
Antes de ligar GPU remota, `hermes_colab.py` valida em 0 segundos se os tokens estimados cabem na janela de contexto do modelo aberto e se as unidades cobrem preparo + inferência. Antes de abrir Docker, `conteiner.py estimar` projeta o custo em 0 segundos. E se um chamado bater no teto, o portão emite diagnóstico prescritivo calculando como concluir **100% do volume de entrada** (em 1 volta direta ou com o teto ajustado pela margem medida), proibindo amputar insumos técnicos do projeto-alvo.

## Segurança, Isolamento e Testes

**P: Por que o isolamento local usa contêineres Docker endurecidos?**
R: Porque o Docker garante ciclo determinístico e idêntico para qualquer bot baixado: sistema de arquivos raiz somente leitura, projeto-alvo somente leitura, remoção de todas as capacidades Linux (`--cap-drop ALL`), usuário sem privilégios, rede interna isolada sem internet externa (comunicação exclusiva com o `porteiro.py`), ocultação automática de todo arquivo `.env*` e destruição completa de memória e estado ao encerrar (§4.1).

**P: Como segredos e chaves são protegidos?**
R: Ficam exclusivamente em `AGENTES/.env` (fora do git). O bot em contêiner com API sequer recebe a chave — quem a detém é apenas o contêiner separado do `porteiro.py`. Quando um segredo precisa ir a um ambiente autorizado, segue por arquivo temporário privado imediatamente removido e é mascarado como `***` em qualquer resumo, resposta ou linha de registro (D-024).

**P: Quais são as regras da suíte de testes (`testes/`)?**
R: Todo código novo exige teste escrito antes e verificado falhar em vermelho (D-007), concluindo em até 1 minuto por teste (D-015) contra o Docker e o Colab CLI reais (sem simulações enganosas). Testes vivos que consomem centavos da API ou unidades de máquina remota (`AGENTES_TESTE_HERMES=1`, `AGENTES_TESTE_VIVO=1`, `AGENTES_TESTE_AGY=1`) permanecem desligados por padrão (§9.3).
