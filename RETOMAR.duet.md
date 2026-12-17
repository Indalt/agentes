# RETOMAR.duet — AGENTES

Escrito em 17/12/2026 para você continuar o AGENTES no Antigravity sem precisar desta conversa. Horários em Brasília. Onde digo "inferido", é conclusão minha e não algo escrito nos arquivos. Este arquivo fica na raiz do main do repositório indalt/agentes, como você pediu ("Direto no principal de cada projeto").

## 0. Passo zero: fazer antes de qualquer outra tarefa deste arquivo

Este arquivo foi escrito sem acesso ao computador do Vicente. Pode haver no computador coisas que nunca foram para o GitHub, e o Vicente pediu que o Antigravity analise isso e continue integrando. Então, antes de qualquer tarefa das seções seguintes, faça estas três partes, nesta ordem. Não apague nada em nenhum momento, nem no computador nem no GitHub, e não use reset, force push nem nada que reescreva o histórico.

**0.1. Conferir que a cópia local está no main e sincronizada com o GitHub.** Abra a pasta do AGENTES no computador (a que tem SPEC.md, RETOMAR.md e a pasta cli/ na raiz). Rode `git status` e `git branch --show-current`. Se a pasta não for um repositório git, não rode `git init` nela: clone github.com/indalt/agentes numa pasta nova ao lado e use a pasta antiga só como origem da comparação da parte 0.2. Se for um repositório e não estiver no main, ou tiver alterações não salvas, não troque de ramo ainda: anote quais são e siga com cuidado para não perdê-las. Rode `git fetch origin` e compare `git rev-parse HEAD` com `git rev-parse origin/main`. Em 17/12 o main do GitHub estava no commit e0af1d1 (pode haver um commit mais novo só com este RETOMAR.duet.md). Se a cópia local estiver atrás e sem alterações, rode `git pull --ff-only`. Se estiver à frente ou divergente, não force nada: anote os commits que só existem localmente (`git log origin/main..HEAD`) e os que só existem no GitHub (`git log HEAD..origin/main`).

**0.2. Comparar a pasta do computador com o repositório e listar as diferenças.** Faça duas listas. A primeira é o que existe só no computador: arquivos não rastreados e modificados (`git status --porcelain`), arquivos ignorados pelo .gitignore (`git status --porcelain --ignored`) e commits locais não enviados. A segunda é o que existe só no GitHub: arquivos de `git ls-tree -r --name-only origin/main` que não estão na pasta. Procure também, no computador, as entregas que o livro-caixa cita e que nunca apareceram: entrega.tar.gz (Colab, 13/12), CONFRONTO_D029_D034.md, PLANO_UNICO_D029_D034.md e o zip que saiu do Colab com o T2 ao T6. Inclua o livro-caixa (registro.jsonl), as pastas de estado do contêiner e do Colab e as respostas guardadas do Hermes, porque elas costumam estar fora do git. Escreva as duas listas na seção "Resultado do passo zero", no fim deste arquivo, e não num arquivo solto.

**0.3. Integrar o que existe só no computador, com teste antes e sem apagar nada.** Separe cada item da primeira lista num destes grupos. Chaves de API, senhas, arquivos .env e credenciais nunca vão para o GitHub: deixe onde estão e apenas registre que existem, sem copiar o conteúdo. Código, testes e documentos do sistema podem ser integrados. Registros de execução, estados e entregas (livro-caixa, respostas do Hermes, saídas do Colab) só entram com a palavra do Vicente, porque o repositório é público. Antes de integrar, rode a suíte inteira (`python -m unittest discover` a partir da raiz, ou o comando que o CLAUDE.md do repositório indicar) e anote o resultado; no computador dele, em 13/12, eram 210 testes, 193 OK e 17 pulados. Para cada peça de código integrada, escreva ou confira o teste dela antes de incluí-la, e rode a suíte de novo depois; ela não pode piorar. Faça a integração num ramo de trabalho e leve ao main só com a palavra do Vicente. Não ponha no código comentários do tipo "Vicente disse X" nem arquivos soltos de lembrete: o que precisar ser lembrado entra neste arquivo. Ao terminar, acrescente ao "Resultado do passo zero" o que foi integrado, o que ficou de fora e por quê, e o resultado dos testes antes e depois.

## 1. Em uma frase

O AGENTES v1 está fechado e guardado no GitHub, a recomendação é congelá-lo, o trabalho que ele deveria fazer (T1 a T6 da Cultura Líquida) tem o T1 feito e guardado só no Drive, e o T2 a T6 está pausado até você mandar o zip que saiu do Colab.

## 2. O que aconteceu, em ordem

**11/12 a 13/12 — a central cresce.** O AGENTES v1 foi construído no seu computador: um contêiner Docker sem internet onde o bot Hermes trabalha, um "porteiro" que guarda a chave da API, um manifesto dos arquivos aceitos, um livro-caixa (registro.jsonl) que anota cada execução, um executor no Colab com placa de vídeo, um verificador formal em Lean 4, o medidor de custo e a radiografia de projetos. As regras ficaram na SPEC.md, com as decisões D-001 a D-034. Nesses dias o livro-caixa registrou 147 execuções de bots.

**13/12 — o RETOMAR do próprio repositório.** O RETOMAR.md que está no repositório tem essa data. Ele diz que a suíte tem 210 testes (193 OK, 17 pulados, 0 falhas), que não há máquina do Colab nem contêiner ligados, e que o próximo passo, à espera da sua autorização, é "Congelar a central AGENTES v1 ... e iniciar imediatamente a entrega dos produtos de T1–T6". No mesmo dia o T1 rodou no Colab com o modelo aberto Qwen 14B e devolveu um pacote entrega.tar.gz que nunca chegou a ser visto aqui.

**14/12, 15h47 — o AGENTES vai para o GitHub.** Você enviou o commit único e0af1d1 ("Central AGENTES: portoes de conteiner e Colab, medicao, radiografia e testes") para github.com/indalt/agentes, ramo main.

**14/12, perto das 15h40 — o diagnóstico único.** A partir da pasta "agentes" que você copiou para o Drive, juntei os quatro diagnósticos que existiam num documento só (detalhes na seção 4). A recomendação foi congelar o AGENTES e fazer o T1 da Cultura Líquida direto, com um modelo forte, uma parte de cada vez.

**14/12 — o AGENTES vira habilidade.** Você definiu o objetivo com estas palavras: "que o agentes te dê a habilidade que precisa para agir em cima de qualquer projeto que tá parado ou com dificuldades de ser finalizado". Daí nasceu a habilidade destravar-projeto, com testes antes da construção. Ela foi salva na sua conta em 14/12 ("Manter na conta") e de novo em 15/12, com o passo 3 "Reconstruir a história".

**14/12, 16h47 — você roda o T1 a T6 no Colab.** Você escreveu: "Eu fiz o t1 ao t6 direto no colab e coloquei na pasta clv01 os resultados". Abri a pasta CLV01 no Drive. O T1 está lá e está sólido (seção 5). O T2 a T6 não está.

**14/12, 16h53 — o zip.** Você perguntou se eu podia abrir o zip do T2 ao T6. Abri o pacote_colab_T2_T6.zip (1.297 arquivos) e comparei com o repositório cultura-liquida. Resultado: é o pacote de ENTRADA que foi mandado ao Colab, não a saída. 1.262 arquivos são idênticos ao GitHub, 1 difere (scripts/manutencao.py, 18 linhas a mais de 11/12 sobre o formato do RETOMAR, nunca enviadas), e 34 não têm par (as 3 saídas do T1, o ContratoPrincipio.lean de 13/12 e 30 PDFs e HTMLs de impressão). Nenhum produto de T2 a T6 aparece.

**14/12, 17h00 — a reorganização.** Você decidiu: "Tudo tem de estar no github. O drive deixa de ser repositório." E separou duas conversas sobre o AGENTES: esta, para trabalhar no próprio sistema, e outra para a habilidade.

**14/12, 17h02 — "Ainda não".** Perguntei se levava o T1 da pasta CLV01 para o repositório cultura-liquida. Você respondeu "Ainda não". Nada foi movido.

**14/12, 17h07 — pausa.** Você escreveu: "Ainda não sei. Estou abrindo o zip que peguei após o trabalho no colab. Me parece que ele mandou apenas um pedaço e repetindo a estrutura de arquivos do clv01. A situação poderia ser analisada por você em outro momento". A análise do T2 a T6 parou aí.

**17/12, 12h46 — pausar e delegar.** Você pediu para pausar cada projeto no estado em que está e continuar no Antigravity, com um RETOMAR.duet por projeto. Este arquivo é o do AGENTES.

## 3. Estado exato do repositório indalt/agentes

O repositório é público, tem só o ramo main e um único commit, e0af1d1, de 14/12/2026 15h47, autor Indalt. São 46 arquivos e 7.058 linhas de Python. Na raiz estão CLAUDE.md, MANUTENCAO.md, RELATORIO_COLAB_E_AGENTES.md, RETOMAR.md, SPEC.md e perguntas.respostas.md. As peças principais são cli/colab/colab.py (979 linhas) e cli/colab/hermes_colab.py (526), que formam o executor do Colab; cli/conteiner/conteiner.py (810) e cli/conteiner/porteiro.py (305), o portão do contêiner e o guardião da chave; cli/lean_verificador.py (240), cli/medicao.py (283) e cli/radiografia.py (379). As fichas dos bots estão em cli/conteiner/bots/ e o método de engenharia obrigatório em bots/google/plugin/skills/teoria-sistemas-desenvolvimento/SKILL.md.

Depois de 14/12, o único arquivo gravado nesse repositório foi este RETOMAR.duet.md, em 17/12. Quando a suíte de testes rodou aqui, num ambiente sem Docker, deu 210 testes com 24 falhas, 16 erros e 17 pulados. Inferido: as falhas vêm da falta do Docker e do Colab, já que no seu computador o RETOMAR registra 0 falhas. Vale rodar de novo no Antigravity para confirmar.

## 4. O que o diagnóstico único concluiu

O documento está no chat principal do Duet, em agentes/diagnostico-unico-agentes.md, e ainda não está no GitHub. Em resumo:

Os quatro diagnósticos existentes concordam nas três famílias de defeito (memória da GPU, status "ok" otimista, chamadas longas que caem), e todas viraram as decisões D-029 a D-034, implementadas em 14/12. Eles discordam em pontos que continuam abertos: onde rodar o T1 (API no contêiner ou Colab); a tubulação do Colab dita "homologada" contra um livro-caixa com 22 rodadas do hermes-colab, das quais 1 deu certo, 18 deram erro e 3 ficaram parciais; 210 contra 203 testes; teto de gasto de R$ 123,50 no relatório contra R$ 164,00 no config, com R$ 149,60 gastos. Em 14/12 a API do Gemini bateu no limite mensal de gasto do projeto.

Os números do livro-caixa: cerca de 64% do dinheiro foi para execuções que deram erro; as três execuções mais caras somaram R$ 49,70 e foram tentativas fracassadas do mesmo plano com o modelo mais caro, duas cortadas no limite de 65.535 tokens de saída; R$ 61 foram gastos com o AGENTES analisando a si mesmo; uma rodada do Colab ficou quase 10 horas ligada e consumiu 27 das cerca de 35 unidades; só 6 das 147 execuções entregaram arquivos; e o campo "aceito" nunca foi preenchido.

A leitura do gargalo: o próprio AGENTES virou um projeto preso nos 20%, acumulando travas enquanto o T1 não andava. A placa de vídeo não é necessária para T1 a T6. Três entregas citadas no livro-caixa nunca apareceram: entrega.tar.gz (Colab, 13/12), CONFRONTO_D029_D034.md e PLANO_UNICO_D029_D034.md. O segundo projeto listado em cli/projetos.json (arquitetura_egm_esteira_parte1_v2) só teve a radiografia feita.

## 5. O T1 e o que ainda não se sabe do T2 ao T6

Os "6 passos" são os Trabalhos T1 a T6 da versão nova da Cultura Líquida, não uma análise do AGENTES: T1 consolida o catálogo normativo, T2 fecha contratos e esquemas, T3 empacota a coleta sem IA, T4 a extração e o grafo, T5 os produtos públicos e T6 a integração final com a trava de testes.

O T1 está na pasta CLV01 do Drive (dentro da pasta "agentes"), em 04_produtos: plano_executavel-T1.md (14/12, 13h02, com o plano de T2 a T6 e o T1 marcado como concluído), catalogo_cl01.json, principio_lean.json e radiografia_CL01.json (3.148 arquivos). Conferi o principio_lean.json: o sha256 bate com o ContratoPrincipio.lean. Esses arquivos estão só no Drive, porque você disse "Ainda não" para levá-los ao GitHub.

Do T2 ao T6 não há saída em lugar nenhum que eu tenha visto. A pasta colab_t2_t6 do CLV01 está vazia, o zip é o pacote de entrada, e uma busca no Drive inteiro não achou produtos de T2 a T6. Você suspeita que o zip baixado depois do Colab trouxe só um pedaço repetindo a estrutura do CLV01. Isso continua sem análise até você mandar esse zip.

Observação: a Cultura Líquida seguiu depois por outro caminho, o CLV02 (github.com/Indalt/culturaliquidav02), que tem o seu próprio RETOMAR.duet. Inferido: antes de retomar o T2 a T6 pelo caminho do AGENTES, vale ver se o CLV02 já cobre o que esses passos deveriam entregar.

## 6. Suas decisões, nas suas palavras

- 14/12: "que o agentes te dê a habilidade que precisa para agir em cima de qualquer projeto que tá parado ou com dificuldades de ser finalizado".
- 14/12: "Tudo tem de estar no github. O drive deixa de ser repositório."
- 14/12, sobre levar o T1 ao GitHub: "Ainda não".
- 14/12, sobre o T2 a T6: "A situação poderia ser analisada por você em outro momento".
- 15/12: "Não pode usar os limites do meu plano claude. Apenas os do duet nesse momento." (vale para o trabalho feito pelo Duet; no Antigravity quem decide é você.)
- 17/12: nada de "pontos de memória" espalhados no código, como comentários "Vicente disse X", nem arquivos soltos de lembrete; memória organizada num lugar só por projeto; nada de fatos efêmeros, de mockup ou de teste virando regra. "Essa limpeza deve acontecer em outros projetos se bem sucedido sem quebrar o projeto", e o AGENTES foi um dos citados.
- Regra fixa: "Fazer algo que eu não autorizei" nunca.

## 7. Pendências não feitas

Nada desta lista foi feito até 17/12.

1. Decidir se a v1 do AGENTES fica congelada, como recomendam o diagnóstico único e o RETOMAR do repositório.
2. Mandar e analisar o zip que saiu do Colab, para saber o que o T2 ao T6 produziu.
3. Fazer a limpeza de "pontos de memória" no repositório do AGENTES (comentários do tipo "Vicente disse X" e arquivos soltos de lembrete), sem quebrar os testes. Ela ainda não foi feita, e o AGENTES foi citado entre os projetos que podem passar por ela.
4. Responder as outras três decisões do diagnóstico: fazer o T1 direto com um modelo forte; as cinco perguntas do plano (e-mail na Fase 1 ou 2, nome do kit de fonte primária, até onde a extração vai por script e se o Fable 5.2 entra, o que fazer com o "clb coleta", e se a Fase 2 participativa fica só registrada); e quanto mais gastar na API do Gemini.
5. Decidir se e quando o T1 do CLV01 vai para o GitHub.
6. Levar o diagnóstico único para o GitHub, já que o Drive deixou de ser repositório.
7. Decidir o que fazer com o segundo projeto da lista (só a radiografia foi feita).
8. Confirmar a suíte de testes num ambiente com Docker.

## 8. Como continuar no Antigravity

Depois do passo zero (seção 0):

1. Abra o repositório indalt/agentes no commit e0af1d1 (main). Leia, nesta ordem, este arquivo, o RETOMAR.md do repositório e o diagnóstico único (agentes/diagnostico-unico-agentes.md, no chat principal do Duet).
2. Decida primeiro se o AGENTES fica congelado. Se ficar, não acrescente portões, testes nem decisões novas a ele.
3. Para o T2 a T6, coloque o zip baixado depois do Colab numa pasta própria e compare com o repositório cultura-liquida. O método que usei: mapear os caminhos do zip (02_contratos/esquemas para esquemas, 03_fabrica/scripts para scripts, 03_fabrica/testes para testes, 01_catalogo/acervo para acervo, 04_produtos/campo_de_acao para campo_de_acao), normalizar as quebras de linha (CRLF para LF) antes de comparar, e separar o que é idêntico, o que difere e o que não tem par. O que for novo e estiver em 04_produtos, exportacoes, contratos externos ou testes novos é produto de T2 a T6.
4. Quando você decidir, leve as saídas do T1 (pasta CLV01, 04_produtos) para o GitHub.
5. Para destravar qualquer projeto parado, use a habilidade destravar-projeto, que tem o seu próprio RETOMAR no repositório Indalt/habilidades.duet (pasta destravar-projeto).

## Resultado do passo zero

Ainda não feito. Preencher aqui as duas listas da parte 0.2 e o resultado da integração da parte 0.3.
