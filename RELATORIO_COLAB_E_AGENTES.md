# Relatório Técnico Consolidado — Central `AGENTES` e Operação Remota no Colab

Data de referência: 14/12/2026 | Escopo: arquitetura implementada (`D-001`–`D-028`), projetos-alvo, auditoria formal Lean 4, telemetria de API/contêiner, histórico operacional do Colab (11/12–13/12) e cenários de integração com o Antigravity.

---

## 1. O que é o `AGENTES`, como funciona e o que foi construído (`D-001`–`D-028`)

O `AGENTES` é uma central determinística de orquestração, contenção, medição e verificação formal para execução de bots de engenharia sobre projetos-alvo isolados, operando sem mockups na suíte de homologação e com separação estrita entre código gerador e validação externa.

- **Portão Docker e `porteiro.py` (`cli/conteiner/`):** executa o Hermes (`v1.0.2` + plugin `google`) em imagem Docker fixada por `sha256` sobre o Docker `29.10.1`, com rede externa desabilitada (`rede: false`) e projeto de origem montado em modo somente leitura (`/projeto`). A chave da API nunca entra no contêiner: `porteiro.py` atua como proxy HTTP local exclusivo, filtra rotas e modelos permitidos, contabiliza tokens e custo em tempo real via stream `SSE` (gravando `uso.json` incrementalmente), sincroniza `PORTEIRO_TIMEOUT_S` ao limite do chamado e impõe `teto_por_chamado_brl = 5.0` e `teto_total_brl = 123.5`.
- **Fichas, cotas e integridade de entrega:** fichas declarativas (`hermes-carbon`, `hermes-carbon-alto`, `hermes-neon-alto`, etc.) fixam digest `sha256`, modelo, nível de esforço e `--max-turns ≤ 6`. A saída ocorre exclusivamente em `/saida` acompanhada de `MANIFESTO.json` (compatível com bots `-t file` sem terminal), validada contra cota de bytes (`64 MB`), proteção contra sobrescrita no destino e proteção de `PID` ativo em rotinas de `limpar` e `destravar`.
- **Motor de medição empírica (`cli/medicao.py`, `D-026`):** calibra custo, tokens e tempo a partir de `cli/registro.jsonl` em três níveis hierárquicos: Nível 1 (`projeto+bot`, margem `1.20`), Nível 2 (`bot_geral`, margem `1.30`) e Nível 3 (`fisico_base`, margem `1.35`). Executa pré-voo em `0 s` (`conteiner.py estimar` e `validar_viabilidade_colab`), ordena GPUs viáveis por VRAM/custo (`ordenar_gpus_viaveis`) e gera diagnóstico pós-limite para ajuste de turnos ou teto sem amputar escopo.
- **Radiografia pré-construção (`cli/radiografia.py`, `D-027`):** opera em `0 s` nos modos `mapear`, `conferir` e `lotes`, auditando 100% do disco real (código, testes, contratos e pastas paralelas) contra pacotes documentais reunidos para separar ativos preserváveis por script do delta real de construção.
- **Protocolo operacional silencioso (`D-025`):** `comum.exigir_skill_sistemas` bloqueia chamados sem o protocolo obrigatório de engenharia, injetado automaticamente em `conteiner.py` e `hermes_colab.py`, exigindo linguagem estrita do domínio-alvo e proibindo meta-jargão metodológico nos artefatos gravados em `/saida`.
- **Verificador formal Lean 4 (`cli/lean_verificador.py`, `D-028`):** contêiner offline `Lean 4 (v4.36.0) + Std` fixado por `sha256` (`cli/conteiner/lean.Dockerfile`), operando nas duas pontas (`L1–L4`): `validar-principio` (barra `sorry`, `axiom` e `native_decide`, exigindo testemunhas anti-vacuidade) e `verificar-conclusao` (avalia JSON real contra oráculo executável sob `sha256` congelado).
- **Portão Colab e executor remoto (`cli/colab/colab.py` e `hermes_colab.py`):** transporte HTTPS puro oficial (`https://colaboratory.googleapis.com/mcp` + download `/files/...` via stdlib Python, zero WebSocket), execução retomável por `executionId`, tetos de `40` unidades por execução e `60` por projeto, `timeout_alocacao_s: 300`, fallback finito pré-alocação, ambiente Python `3.14` isolado via `uv sync --frozen --no-dev` separado do `vLLM`, empacotamento seletivo (`incluir_caminhos`), pulso por minuto, resgate automático (`colab.py resgatar`) e validação obrigatória de `relatorio_rodada.json` (`avaliar_relatorio_rodada`, `HC5`).

---

## 2. Estado Real dos Projetos-Alvo Configurados em `cli/projetos.json`

### 2.1. Projeto principal: `Cultura Líquida - versão nova`
- **Etapa 0 determinística concluída:** migração idempotente a partir de `C:\Antigravity\Cultura Líquida` totalizando `3.148` arquivos copiados (`0` pulados, `0` achados estruturais e anexos base `100%` idênticos em `694` linhas), distribuídos em `01_catalogo` (`1` fundação, `35` decisões, `203` ambientes, `1.804` itens de acervo, `5` grafos), `02_contratos` (`83` esquemas, `8` agentes, `123` habilidades), `03_fabrica` (`58` scripts, `745` testes, `1` githook, `6` workflows github) e `04_produtos/campo_de_acao` (`76` arquivos).
- **Recorte de escopo e exclusões explícitas:** o manifesto da Etapa 0 exclui explicitamente `.git`, `.mypy_cache`, `.pytest_cache`, `__pycache__`, `trilhas/logs`, `Jogo` (mantido externo ao escopo) e `wiki-local`. O trabalho concentra-se no recorte `T1`–`T6` (Movimento 3).
- **Contrato formal congelado:** `02_contratos\ContratoPrincipio.lean` validado e congelado sob `sha256` `f8e042e499b40cfcef5d2ae1e7b7587e503476a8a3c011997a36c0998a6e586f` na imagem Lean `sha256:b84ed51a63dc2455b1cb3d0b502b27801c38495d04b9d445e357d4d98200936f`.
- **Fatiamento de `T1` (`sonda_t1_colab.py`):** após homologação da tubulação HTTPS e do verificador `HC5`, `T1` foi fatiado em `4` entregas atômicas por arquivo, prontas para disparo sequencial na mesma sessão remota ou via API dedicada.

### 2.2. Segundo projeto-alvo: `arquitetura_egm_esteira_parte1_v2`
- **Radiografia concluída:** comandos `radiografia.py mapear` e `conferir` executados sobre o disco real, totalizando `3.007` arquivos mapeados e `106` arquivos cobertos no pacote reunido, pronto para montagem da fila de lotes quando autorizado.

---

## 3. Auditoria Formal Lean sobre o `AGENTES`, Suíte de Testes e Conflitos na API/Contêiner

### 3.1. Contrato formal `ddf4eb1f2769` e diagnóstico arquitetural (`hermes-neon-alto`)
- **Suíte determinística:** a central conta com suíte completa em `testes/` (`203` testes reais sem mockups, cobrindo `V1–V16`, `T1–T4`, `H1–H3`, `C1–C21`, `R1–R7`, `HC5`, `M1–M4`, `RG1–RG4`, `E2`, `E6` e `L1–L4`).
- **Núcleo formal (`lean_agentes.lean`, hash `ddf4eb1f2769`):** define `EstadoExecucao` e o oráculo `verificarJson` combinando `hardwareCompativel` (`vramMinGb > 0 && vramPlacaGb >= vramMinGb`), `orcamentoValido` (`restanteUnidades > 0 && timeoutTotalS > 0 && cabeS >= timeoutTotalS`) e `saidaHonesta` (proíbe `status == "ok"` sem `manifestoOk`, com `erroFatal`, com `tarefasOk < tarefasEsperadas` ou com `vmAtiva`/`travaAtiva`). Prova formalmente `nunca_ok_com_erro_ou_vm_ativa` e `nunca_seleciona_vram_insuficiente`, além de `testemunha_positiva` e `testemunha_negativa`.
- **Diagnóstico estrutural dos 7 bugs recorrentes (`hermes-neon-alto`):** identificou que remendos condicionais isolados falhavam por ausência de máquina de estados tipada entre pré-voo, transporte e encerramento, agrupando os 7 incidentes em três causas:
  1. *Modelo físico incoerente:* trava arbitrária `cabe < 300` descolada de `timeoutTotalS` e seleção de GPU pelo peso nominal (`14 GB`) em vez da VRAM real de runtime (pesos + KV cache + overhead `vLLM` ~`22 GB`), gerando alocação de `T4` e OOM na `L4`.
  2. *Estado otimista sem contrato tipado:* inferência de `"ok"` sem inspecionar `relatorio_rodada.json`/`MANIFESTO.json`, `TypeError` ao desserializar `"desde": null` em `resgatar_uma`, e liberação de trava com `PULSO`/VM ainda ativos.
  3. *Execução longa presa a chamada HTTP síncrona:* manter `mcp_executar_codigo` bloqueado por `7m+` acopla processamento ao socket HTTP, perdendo logs e manifesto em `IncompleteRead` ou OOM de boot.
- **Fronteira do Lean e mudança mínima proposta:** `verificarJson` trava mecanicamente pré-voo, encerramento e fixtures de regressão em `0 s`, mas depende de entradas verídicas medidas no mundo físico. A correção estrutural mínima consiste em converter a rodada remota em job assíncrono em background gravando `boot.log` e `estado_rodada.json` continuamente em `/content/saida/` com polling curto, parser tipado único e chancela final por `verificarJson`.

### 3.2. Relação conflituosa real nas chamadas de API/Contêiner (`registro_recente.txt` + `conteiner.py:455-473`)
A telemetria real de 13/12–14/12 expõe quatro atritos operacionais severos quando bots `carbon`/`neon` operam sobre o próprio `AGENTES`:
1. **Teto rígido (`R$ 5,00`) vs. reenvio multivoltas:** em agentes por turnos, cada abertura extra de arquivo reenvia o histórico acumulado. Chamados em `hermes-neon-alto` e `hermes-carbon` com `2` a `6` requisições acumularam `44.609` a `203.342` tokens de entrada e `14.821` a `42.467` tokens de saída, atingindo `R$ 5,48`, `R$ 5,81`, `R$ 5,95` e `R$ 6,28` — sendo abortados pelo `porteiro.py` ou por timeout (`900 s` / `RemoteDisconnected`).
2. **Descarte integral de `/saida` quando `returncode != 0` (`conteiner.py:455-473`):** na linha `455`, qualquer `p.returncode != 0` desvia imediatamente para `comum.saida("erro", ...)` e pula o bloco `confirmar(saida, ...)` das linhas `459-472`. Quando o bot já gravou o artefato final e `MANIFESTO.json` em `/saida`, mas estoura o teto de `R$ 5,00` na requisição final de fechamento textual (saindo com código `1`), o portão descarta 100% do trabalho válido produzido e pago.
3. **Bloqueio de `estado_interno` em auto-auditoria:** quando o projeto-alvo montado em `/projeto` é o próprio `AGENTES`, o portão oculta `cli/conteiner/estado` e `cli/registro.jsonl` (`esconder`/`esconder_pastas`). Sem insumos extraídos previamente para diretório visível, o bot gasta turnos procurando telemetria inacessível.
4. **Ruído fixo de sondagem do cliente:** em todos os chamados registrados, o runtime tenta consultar `/v1beta/models` e `/v1beta/api/show`, barrados sistematicamente pelo `porteiro.py` e anexados às observações de auditoria.

---

## 4. Linha do Tempo Completa do Colab (11/12/2026 – 13/12/2026)

- **11/12 — Portão inicial e lote `cl-leitura`:** construção do portão `colab.py` (`C1–C19`) e correção da expansão espúria de caminhos POSIX (`/content/saida/`) pelo Git Bash no Windows. Execução bem-sucedida do lote determinístico/leitura `cl-leitura` com `288` entradas processadas consumindo `5,05` unidades de computação.
- **Madrugada 11/12–12/12 — Queda noturna e protocolo de resgate:** interrupção de conexão durante sessão longa drenou `27,17` unidades sem recolhimento automático. Em resposta (12/12), foram implementados o diretório `pendentes/`, gravação de `PULSO` por minuto, teto acumulado por projeto (`C20`) e o comando `colab.py resgatar` (`R1–R7`) antes de encerrar VMs órfãs.
- **12/12–13/12 — Bloqueios de versão, capacidade e WebSocket:** falhas em cascata na CLI externa: erro de checagem `versão None != 0.8.1`; indisponibilidade `HTTP 503` ao requisitar placas `G4` e `A100`; e bloqueio `HTTP 403` no canal WebSocket legado do runtime.
- **13/12 — Migração para HTTPS puro (`CV1`/`CV2`):** eliminação total de WebSocket e migração de `colab.py` para o endpoint oficial `https://colaboratory.googleapis.com/mcp` com download HTTPS `/files/...` e retomada via `executionId` (`C21`). Validado ao vivo dentro da IDE em `CV1` e `CV2`, corrigindo a recusa indevida `cabe < 300` para tarefas rápidas com orçamento `< 300 s`.
- **13/12 — Falso `"ok"`, OOM na `L4` e `T4` indevida:** uma rodada na `L4` retornou status `"ok"` apesar de falha interna do modelo, motivando a inspeção obrigatória `avaliar_relatorio_rodada` (`HC5`) sobre `relatorio_rodada.json`. Na sequência, o catálogo com peso nominal (`14 GB`) permitiu seleção indevida de `T4` (`15 GB`) e estouro de memória (OOM) na `L4` durante alocação do KV cache do `vLLM`.
- **13/12 (noite) — Endurecimento físico e encerramento limpo:** elevação do piso para `vram_min_gb = 22.0`, ativação de `--enforce-eager` com janela `16384`, gravação de `etapa.log` e captura de `stderr` + `/tmp/vllm.log` em falhas, registro de máquina expirada no provedor (`ag-hermes-colab-20261213-211738-9dce` às `21:24`, taxa `1.32/h`, status `parcial: sumiu`) e limpeza segura via `destravar --forcar` com validação de `PID` ativo (`0` runtimes ativos ao final).

---

## 5. Integração Colab ↔ Antigravity: Limites Observados e Questão Arquitetural

As tentativas de usar o Colab como extensão transparente do Antigravity esbarraram em três fricções concretas: (a) bloqueio `HTTP 403` em túneis/WebSockets não oficiais; (b) fragilidade de chamadas MCP/HTTPS síncronas longas (`7m+`), sujeitas a `IncompleteRead` e perda de contexto quando a VM sofre preempção ou OOM no boot; e (c) custo cognitivo e operacional de empacotar insumos seletivos (`incluir_caminhos`), aguardar boot frio do `vLLM` e reconciliar artefatos de volta ao workspace local sem violar o modo somente leitura da origem.

**Pergunta arquitetural em aberto:** qual é o desenho superior de integração entre o workspace local no Antigravity e o executor GPU no Colab — um protocolo de *job queue* assíncrono via HTTPS/MCP (disparo instantâneo + cursor de eventos + coleta incremental de artefatos) ou um serviço/worker efêmero orientado a manifesto com *checkpoint* externo — capaz de eliminar o acoplamento síncrono sem abrir mão dos tetos rígidos de unidades, da retenção local de segredos e da chancela determinística (`MANIFESTO.json` + `verificarJson`)?

---

## 6. Os Dois Melhores Cenários de Operação Fim a Fim a partir do Chat

### Cenário 1 — Orquestração Híbrida Assíncrona (Chat + API Paga Focal + Colab GPU em Lote)
Fluxo desenhado para **manutenção da central, diagnóstico estrutural, levantamento radiográfico e construção/evolução de *tools***:
1. **Levantamento em `0 s` no host:** o agente principal no chat executa apenas ferramentas determinísticas locais (`radiografia.py mapear/conferir`, `medicao.py` / `conteiner.py estimar` e suíte `unittest`), isolando exatamente os arquivos e invariantes afetados sem gastar tokens externos.
2. **Análise cirúrgica e *tooling* via API paga (`≤ 3` voltas):** para diagnósticos complexos, contratos Lean ou refatoração de ferramentas, o chat pré-empacota os trechos exatos em pasta temporária visível e aciona `hermes-carbon` ou `hermes-neon-alto` em contêiner local com síntese em 1–2 voltas (abaixo de `R$ 3,50`), resgatando `/saida` mesmo em status `parcial`.
3. **Carga pesada homogênea em lote no Colab:** apenas filas volumosas já fatiadas (como lotes de `T1`–`T6` ou centenas de entradas de leitura) sobem uma VM GPU (`≥ 22 GB` VRAM), com disparo assíncrono, polling curto sobre `estado_rodada.json` e desligamento imediato pós-resgate.

### Cenário 2 — Hermes Autônomo Orientado a Fila com "Miniagentes" Empilhados na Mesma VM
Fluxo desenhado para **produção contínua de entregas fatiadas (`T1`–`T6`) amortizando um único boot de GPU**:
1. **Empilhamento na mesma VM:** o `vLLM` sobe uma única vez (`--enforce-eager`, contexto `16384`). Em vez de um agente monolítico longo, um despachante local dentro da VM executa uma fila de "miniagentes" especializados de turno curto (extrator → redator de contrato → revisor de esquema), cada um recebendo apenas os insumos estritos da sua micro-etapa e gravando manifesto criptográfico incremental a cada item concluído.
2. **Validação entre etapas na própria fila:** antes de passar o bastão ao próximo miniagente, um validador Python determinístico confere schema, hashes e `relatorio_rodada.json`, abortando na primeira anomalia (`erro_fatal`) sem queimar cota no restante do lote.

#### Análise crítica: manter um projeto/agente residente no Colab conversando com o `AGENTES` no Antigravity
Manter um agente residente "sempre ligado" no Colab aguardando mensagens interativas do chat no Antigravity é **arquiteturalmente desfavorável** por quatro razões medidas:
- **Queima ociosa de cota:** enquanto o operador humano lê, pensa ou roda testes locais no Antigravity, a GPU remota drena `~1.32+ un./hora` sem processar tokens.
- **Efemeridade e sumiço sem aviso:** como comprovado pelo incidente `ag-hermes-colab-20261213-211738-9dce` (`sumiu`), o Colab revoga VMs unilateralmente; qualquer estado residente não sincronizado a cada passo é perdido.
- **Divergência de fonte de verdade:** manter projeto mutável residente no Colab cria estado duplo frente ao repositório local protegido por `git` e `ContratoPrincipio.lean`.
- **Alternativa superior:** substituir a "residência de VM" por **residência de fila e estado no disco local (`AGENTES`)** combinada com **sessão em rajada (*burst session*)** no Colab — a VM sobe apenas quando a fila local acumula lote viável, processa todos os miniagentes empilhados em regime `100%` ocupado com checkpoint a cada entrega e desliga imediatamente ao esvaziar a fila.
