"""Testes do portão do Colab (SPEC §12 e §13.3). Sem simulação: tudo contra o Colab real.

Três grupos:
  - Regras puras (montar comandos, código enviado, conferência do manifesto): grátis, não falam com a rede.
  - Recusas: o portão barra ANTES de ligar a máquina; grátis. Prova de que não ligou: o registro
    não tem versão nem taxa (o portão só lê a versão depois de passar todas as checagens locais).
  - Vivos (AGENTES_TESTE_VIVO=1): ligam máquinas CPU de verdade, poucos minutos cada.

Riscos sem teste (não dá para provocar no real sem gastar muito ou depender do Google),
declarados na SPEC §13.3: falha do Google ao desligar; placa indisponível; sessão alheia aberta.

Contrato de `cli/colab/colab.py`:
  SUBCOMANDOS_LIBERADOS, GPUS, TPUS, PREFIXO_SESSAO="ag-", PASTA_SAIDA="/content/saida",
  MANIFESTO="/content/saida/MANIFESTO.json"
  montar(raiz, sub, *args) -> list[str]                  levanta comum.Recusado
  codigo_exec(script, env, segredos) -> str              preâmbulo + script, enviado pela entrada padrão
  comando_exec(raiz, nome, cfg) -> list[str]             sem segredo nem variável na linha de comando
  confirmar(manifesto_local, arquivos) -> (ok, problemas)
  rodar(raiz, bot, projeto, script, env=None, segredos=(), gpu=None, tpu=None, high_mem=False,
        aprovado=False, trazer=(), destino=None, pedido="") -> dict (contrato da §9.3)
  uso(raiz), sessoes(raiz), limpar(raiz), destravar(raiz) -> dict
  Linha de comando: python cli/colab/colab.py rodar|uso|sessoes|limpar|destravar …
"""
import hashlib
import json
import os
import re
import subprocess
import unittest
from pathlib import Path

from apoio import (MOTIVO_VIVO, PYTHON, RAIZ_REAL, VIVO, CasoComRaiz, carregar, config_real, envelhecer)

SEGREDO = "ghp_SEGREDO_DE_TESTE_999"


def portao():
    carregar("cli/comum.py", "comum")
    return carregar("cli/colab/colab.py", "colab_portao")


def recusado():
    return carregar("cli/comum.py", "comum").Recusado


def subcomando(argv):
    i = 0
    while i < len(argv):
        if argv[i] in ("--config", "-c"):
            i += 2
        elif argv[i].startswith("-"):
            i += 1
        else:
            return argv[i]
    return None


# ==========================================================================
# Regras puras
# ==========================================================================
class C1C2Comandos(CasoComRaiz):
    """C1: --auth=adc e --config isolado. C2: lista fechada. C4: nunca --keep."""

    def test_c1_globais_antes_do_subcomando(self):
        cmd = portao().montar(self.r.raiz, "usage")
        cfg = config_real()
        resto = cmd[len(cfg["comando"]):]
        self.assertEqual(cmd[: len(cfg["comando"])], cfg["comando"])
        antes = resto[: resto.index("usage")]
        self.assertIn("--auth=adc", antes)
        self.assertEqual(Path(antes[antes.index("--config") + 1]).resolve(),
                         (self.r.raiz / "cli/colab/estado/sessions.json").resolve())

    def test_c2_liberados(self):
        self.assertEqual(set(portao().SUBCOMANDOS_LIBERADOS),
                         {"new", "exec", "download", "stop", "sessions", "status", "usage", "version", "whoami"})

    def test_c2_proibidos(self):
        for sub in ("pay", "repl", "ssh", "auth", "drivemount", "edit", "logout", "update", "url",
                    "install", "upload", "rm", "run", "log", "restart-kernel", "qualquer"):
            with self.subTest(sub=sub), self.assertRaises(recusado()):
                portao().montar(self.r.raiz, sub)

    def test_c4_keep_nunca(self):
        with self.assertRaises(recusado()):
            portao().montar(self.r.raiz, "new", "--keep")

    def test_listas_de_maquina(self):
        self.assertEqual(set(portao().GPUS), {"T4", "L4", "G4", "H100", "A100"})
        self.assertEqual(set(portao().TPUS), {"v5e1", "v6e1"})


class C14SegredoForaDaLinhaDeComando(CasoComRaiz):
    """C14: segredo e variáveis vão num arquivo temporário privado, nunca na linha de comando."""

    def test_comando_exec_sem_segredo(self):
        cmd = portao().comando_exec(self.r.raiz, "ag-x", config_real(), self.r.ok / "job.py")
        self.assertEqual(subcomando(cmd[len(config_real()["comando"]):]), "exec")
        self.assertNotIn("--env", cmd)
        self.assertIn("-f", cmd)
        self.assertIn("--timeout", cmd)
        self.assertFalse(any(SEGREDO in str(x) for x in cmd))

    def test_limpar_reconhece_formato_real(self):
        # formato real do `colab sessions` (11/12/2026): "[?] <nome> | Hardware: CPU | ..."
        texto = "[?] ag-g-teste-20261211-164841-c1d2 | Hardware: CPU | Shape: Standard\nm-s-outra | Hardware: CPU"
        self.assertEqual(portao().nomes_do_portao(texto), ["ag-g-teste-20261211-164841-c1d2"])

    def test_codigo_leva_segredo_e_script(self):
        script = self.r.script(conteudo="print('corpo')\n")
        codigo = portao().codigo_exec(script, {"LOTE": "3"}, {"TOKEN_X": SEGREDO})
        self.assertIn("print('corpo')", codigo)
        self.assertIn(repr(SEGREDO), codigo)
        self.assertIn(repr("3"), codigo)

    def test_nome_de_variavel_invalido(self):
        with self.assertRaises(recusado()):
            portao().codigo_exec(self.r.script(), {"A;rm -rf /": "1"}, {})


class C19Caminhos(unittest.TestCase):
    """MANUTENCAO 2: o arquivo trazido mantém a subpasta que tinha em /content/saida."""

    def test_subpasta_mantida(self):
        d = Path("C:/x/destino")
        self.assertEqual(portao().caminho_local("/content/saida/a/b.csv", d), d / "a" / "b.csv")
        self.assertEqual(portao().caminho_local("/content/saida/c.txt", d), d / "c.txt")

    def test_mesmo_nome_em_subpastas_diferentes(self):
        d = Path("C:/x/destino")
        self.assertNotEqual(portao().caminho_local("/content/saida/a/r.txt", d),
                            portao().caminho_local("/content/saida/b/r.txt", d))


class C20TetoDoProjeto(CasoComRaiz):
    """Teto somado por projeto (C20). O gasto vem do registro
    (taxa por hora × duração de cada execução); o tempo da execução encolhe para caber no que resta."""

    def gravar_registro(self, *linhas):
        reg = self.r.raiz / "cli/registro.jsonl"
        reg.parent.mkdir(parents=True, exist_ok=True)
        reg.write_text("".join(json.dumps(l) + "\n" for l in linhas), encoding="utf-8")

    def test_soma_so_o_colab_do_projeto(self):
        p = str(self.r.ok)
        self.gravar_registro({"ambiente": "colab", "projeto": p, "taxa_hora": 4.0, "duracao_s": 1800},
                             {"ambiente": "colab", "projeto": p, "taxa_hora": 2.0, "duracao_s": 3600},
                             {"ambiente": "colab", "projeto": str(self.r.fora), "taxa_hora": 9.0, "duracao_s": 3600},
                             {"ambiente": "conteiner", "projeto": p, "taxa_hora": 9.0, "duracao_s": 3600},
                             {"ambiente": "colab", "projeto": p, "taxa_hora": None, "duracao_s": 5})
        self.assertAlmostEqual(portao().unidades_gastas(self.r.raiz, self.r.ok), 4.0)

    def test_tempo_encolhe_para_caber(self):
        # restam 2 unidades a 4/h: meia hora, com 5% de folga e 5 min para trazer e desligar
        self.assertEqual(portao().tempo_que_cabe(taxa=4.0, restante=2.0, limite_s=7200), int(0.95 * 1800 - 300))
        self.assertEqual(portao().tempo_que_cabe(taxa=1.0, restante=40.0, limite_s=7200), 7200)

    def test_teto_do_projeto_atingido_recusa_sem_ligar(self):
        teto = config_real()["teto_unidades_por_projeto"]
        self.gravar_registro({"ambiente": "colab", "projeto": str(self.r.ok), "taxa_hora": teto, "duracao_s": 3600})
        r = portao().rodar(self.r.raiz, "g-teste", self.r.ok, self.r.script())
        self.assertEqual(r["status"], "erro", r)
        self.assertIn("teto do projeto", r["resumo"])
        self.assertIsNone(self.r.registro()[-1]["taxa_hora"], "não pode ter ligado máquina")


class C17Manifesto(CasoComRaiz):
    """C17: só é confirmado o arquivo cujo tamanho e sha256 batem com o manifesto."""

    def preparar(self, conteudo_real, conteudo_declarado):
        destino = self.r.ok / "saida"
        destino.mkdir()
        arq = destino / "a.txt"
        arq.write_bytes(conteudo_real)
        (destino / "MANIFESTO.json").write_text(json.dumps({"arquivos": [{
            "caminho": "/content/saida/a.txt", "bytes": len(conteudo_declarado),
            "sha256": hashlib.sha256(conteudo_declarado).hexdigest()}]}), encoding="utf-8")
        return destino / "MANIFESTO.json", arq

    def test_bate(self):
        m, a = self.preparar(b"abc", b"abc")
        ok, problemas = portao().confirmar(m, [("/content/saida/a.txt", a)])
        self.assertEqual((ok, problemas), ([str(a)], []))

    def test_conteudo_diferente_mesmo_tamanho(self):
        m, a = self.preparar(b"abc", b"abd")
        ok, problemas = portao().confirmar(m, [("/content/saida/a.txt", a)])
        self.assertEqual(ok, [])
        self.assertIn("sha256", problemas[0])

    def test_fora_do_manifesto(self):
        m, _ = self.preparar(b"abc", b"abc")
        outro = m.parent / "b.txt"
        outro.write_text("x", encoding="utf-8")
        ok, problemas = portao().confirmar(m, [("/content/saida/b.txt", outro)])
        self.assertEqual(ok, [])
        self.assertIn("manifesto", problemas[0])

    def test_manifesto_ilegivel(self):
        m, a = self.preparar(b"abc", b"abc")
        m.write_text("{quebrado", encoding="utf-8")
        ok, problemas = portao().confirmar(m, [("/content/saida/a.txt", a)])
        self.assertEqual(ok, [])
        self.assertTrue(problemas)


# ==========================================================================
# Recusas: barradas antes de ligar a máquina (grátis)
# ==========================================================================
class Recusas(CasoComRaiz):

    def rodar(self, **kw):
        projeto = kw.pop("projeto", self.r.ok)
        script = kw.pop("script", None) or self.r.script()
        return portao().rodar(self.r.raiz, "g-teste", projeto, script, **kw)

    def assertRecusadoSemLigar(self, r, trecho=None):
        self.assertEqual(r["status"], "erro", r)
        self.assertIn("Recusado", r["resumo"])
        if trecho:
            self.assertIn(trecho.lower(), r["resumo"].lower())
        linhas = self.r.registro()
        self.assertEqual(len(linhas), 1, "recusa também vai para o registro")
        self.assertIsNone(linhas[0]["taxa_hora"], "não pode ter ligado máquina")

    def test_e3_pausado(self):
        (self.r.raiz / "PAUSADO").write_text("", encoding="utf-8")
        self.assertRecusadoSemLigar(self.rodar(), "pausado")

    def test_e4_projeto_fora(self):
        self.assertRecusadoSemLigar(self.rodar(projeto=self.r.fora, script=self.r.script(projeto=self.r.fora)))

    def test_e4_projeto_excluido(self):
        self.assertRecusadoSemLigar(self.rodar(projeto=self.r.secreto,
                                               script=self.r.script(projeto=self.r.secreto)), "excluído")

    def test_c11_script_inexistente(self):
        self.assertRecusadoSemLigar(self.rodar(script=self.r.ok / "nao_existe.py"))

    def test_c11_script_fora_do_projeto(self):
        self.assertRecusadoSemLigar(self.rodar(script=self.r.script(projeto=self.r.fora)))

    def test_c11_so_python(self):
        self.assertRecusadoSemLigar(self.rodar(script=self.r.script(nome="dados.env", conteudo="X=1")))

    def test_c3_gpu_sem_aprovacao(self):
        self.assertRecusadoSemLigar(self.rodar(gpu="H100"), "aprova")

    def test_c3_high_mem_sem_aprovacao(self):
        self.assertRecusadoSemLigar(self.rodar(high_mem=True), "aprova")

    def test_c3_gpu_desconhecida(self):
        self.assertRecusadoSemLigar(self.rodar(gpu="X100", aprovado=True), "desconhecida")

    def test_c3_gpu_e_tpu(self):
        self.assertRecusadoSemLigar(self.rodar(gpu="T4", tpu="v5e1", aprovado=True))

    def test_c14_segredo_ausente(self):
        self.assertRecusadoSemLigar(self.rodar(segredos=("NAO_EXISTE_NESTA_MAQUINA_XYZ",)), "segredo")

    def test_c15_trazer_sem_destino(self):
        self.assertRecusadoSemLigar(self.rodar(trazer=("/content/saida/a.txt",)))

    def test_c15_destino_fora_do_projeto(self):
        self.assertRecusadoSemLigar(self.rodar(trazer=("/content/saida/a.txt",), destino=self.r.fora))

    def test_c15_so_traz_da_pasta_de_saida(self):
        for remoto in ("/etc/passwd", "/content/outra/a.txt", "/content/saida/../x"):
            with self.subTest(remoto=remoto):
                self.r.registro().clear()
                r = self.rodar(trazer=(remoto,), destino=self.r.ok / "saida")
                self.assertEqual(r["status"], "erro")

    def test_c19_nao_sobrescreve_o_projeto(self):
        destino = self.r.ok / "saida"
        (destino / "sub").mkdir(parents=True)
        (destino / "sub" / "a.txt").write_text("original", encoding="utf-8")
        self.assertRecusadoSemLigar(self.rodar(trazer=("/content/saida/sub/a.txt",), destino=destino), "existe")
        self.assertEqual((destino / "sub" / "a.txt").read_text(encoding="utf-8"), "original")

    def test_c10_trava_em_andamento(self):
        self.r.trava().write_text("{}", encoding="utf-8")
        self.assertRecusadoSemLigar(self.rodar(), "andamento")
        self.assertTrue(self.r.trava().exists(), "não apaga trava de outra execução")

    def test_c10_trava_velha_avisa(self):
        self.r.trava().write_text("{}", encoding="utf-8")
        envelhecer(self.r.trava(), config_real()["timeout_total_s"] + 3600)
        self.assertRecusadoSemLigar(self.rodar(), "destravar")
        self.assertTrue(self.r.trava().exists(), "trava velha só sai por `destravar`")

    def test_c18_tempo_max_acima_da_config(self):
        self.assertRecusadoSemLigar(self.rodar(tempo_max_s=config_real()["timeout_total_s"] + 1), "tempo")

    def test_c18_tempo_max_invalido(self):
        for t in (0, -5):
            with self.subTest(t=t):
                self.r.registro().clear()
                r = self.rodar(tempo_max_s=t)
                self.assertEqual(r["status"], "erro")
                self.assertIn("tempo", r["resumo"].lower())

    def test_c6_versao_diferente_da_fixada(self):
        self.r.escrever_json("cli/colab/config.json", {**config_real(), "versao_fixada": "0.0.0"})
        r = self.rodar()
        self.assertEqual(r["status"], "erro")
        self.assertIn("vers", r["resumo"].lower())
        self.assertIsNone(self.r.registro()[0]["taxa_hora"], "não pode ter ligado máquina")


class Leitura(CasoComRaiz):
    """Ações que só leem o Colab real (grátis)."""

    def test_uso(self):
        r = portao().uso(self.r.raiz)
        self.assertEqual(r["status"], "ok", r)
        self.assertRegex(r["resumo"].lower(), r"balance")

    def test_sessoes(self):
        self.assertEqual(portao().sessoes(self.r.raiz)["status"], "ok")

    def test_destravar_remove_trava(self):
        self.r.trava().write_text("{}", encoding="utf-8")
        r = portao().destravar(self.r.raiz)
        self.assertEqual(r["status"], "ok")
        self.assertFalse(self.r.trava().exists())


class C16LinhaDeComando(CasoComRaiz):
    def chamar(self, *args):
        env = dict(os.environ, AGENTES_RAIZ=str(self.r.raiz))
        return subprocess.run([PYTHON, str(RAIZ_REAL / "cli/colab/colab.py"), *args], capture_output=True,
                              text=True, encoding="utf-8", errors="replace", env=env, timeout=120)

    def test_recusa_sai_1_com_json(self):
        p = self.chamar("rodar", "--bot", "g-teste", "--projeto", str(self.r.fora),
                        str(self.r.script(projeto=self.r.fora)))
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(json.loads(p.stdout)["status"], "erro")

    def test_gpu_sem_aprovado_sai_1(self):
        p = self.chamar("rodar", "--bot", "g-teste", "--projeto", str(self.r.ok), "--gpu", "G4", str(self.r.script()))
        self.assertEqual(p.returncode, 1)

    def test_c18_tempo_max_pela_linha_de_comando(self):
        p = self.chamar("rodar", "--bot", "g-teste", "--projeto", str(self.r.ok), "--tempo-max", "999999",
                        str(self.r.script()))
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("tempo", json.loads(p.stdout)["resumo"].lower())

    def test_uso_sai_0(self):
        p = self.chamar("uso")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["status"], "ok")


# ==========================================================================
# Ambiente (CA): o Colab CLI de verdade, sem gastar saldo
# ==========================================================================
def colab_real(*args):
    return subprocess.run([*portao()._expandir_cmd(config_real()["comando"]), "--auth=adc", *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)


class AmbienteColab(unittest.TestCase):
    def test_ca1_ca2_versao_bate_com_a_fixada(self):
        p = colab_real("version")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(re.search(r"\d+\.\d+\.\d+", p.stdout).group(0), config_real()["versao_fixada"],
                         "versão mudou: rodar os testes de novo e atualizar versao_fixada (§7.3)")

    def test_ca3_conta_com_escopo_colaboratory(self):
        p = colab_real("whoami")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("colaboratory", p.stdout)

    def test_ca3_saldo_legivel(self):
        p = colab_real("usage")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("balance", p.stdout.lower())


class S1Sonda(unittest.TestCase):
    def test_sonda_localmente(self):
        p = subprocess.run([PYTHON, str(RAIZ_REAL / "cli/colab/sonda.py")], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        d = json.loads(p.stdout.strip().splitlines()[-1])
        for chave in ("gpu", "gpu_memoria_gb", "vcpus", "cpu_modelo", "ram_gb", "disco_livre_gb", "python"):
            self.assertIn(chave, d)


# ==========================================================================
# R: recuperar antes de desligar (12/12/2026: a internet caiu, a máquina seguiu ~10 h trabalhando e foi
# encerrada sem que se trouxesse o que ela fez; 27 unidades perdidas). Sem rede de verdade: um proxy morto
# (127.0.0.1:9) derruba a conexão do `colab` desta máquina, como na queda real. Grátis.
# ==========================================================================
SEM_REDE = {"HTTPS_PROXY": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9"}


class RRecuperarAntesDeDesligar(CasoComRaiz):

    def pendente(self, nome="ag-g-teste-20261212-000000-abcd", **extra):
        p = {"nome": nome, "bot": "g-teste", "projeto": str(self.r.ok), "destino": str(self.r.ok / "saida"),
             "trazer": ["/content/saida/a.txt"], "prazo": 0, "taxa_hora": 2.73, "desde": 0, **extra}
        self.r.escrever_json(f"cli/colab/estado/pendentes/{nome}.json", p)
        return self.r.raiz / f"cli/colab/estado/pendentes/{nome}.json"

    def test_r1_decidir(self):
        d = portao().decidir
        agora = 100_000
        self.assertEqual(d(agora, prazo=agora + 3600, pulso=agora - 60, fim=False), "esperar")  # trabalhando
        self.assertEqual(d(agora, prazo=agora + 3600, pulso=agora - 60, fim=True), "fechar")  # terminou
        self.assertEqual(d(agora, prazo=agora - 1, pulso=agora - 60, fim=False), "fechar")  # prazo passou
        self.assertEqual(d(agora, prazo=agora + 3600, pulso=agora - 1800, fim=False), "fechar")  # script morto
        self.assertEqual(d(agora, prazo=agora + 3600, pulso=None, fim=False), "fechar")  # sem sinal de vida

    def test_r2_sessions_mente_sem_rede_e_o_portao_nao_acredita(self):
        """Sem rede, `colab sessions` diz "nenhuma sessão" e sai 0: não serve para saber se a máquina desligou."""
        self.r.env(**SEM_REDE)
        self.assertFalse(portao().conectado(self.r.raiz))

    def test_r2_conectado_com_rede(self):
        self.assertTrue(portao().conectado(self.r.raiz))

    def test_r3_sem_rede_a_pendencia_fica_e_nada_e_desligado(self):
        arq = self.pendente()
        self.r.env(**SEM_REDE)
        r = portao().resgatar(self.r.raiz)
        self.assertNotEqual(r["status"], "ok", r)
        self.assertTrue(arq.exists(), "sem conexão a pendência não pode sumir")
        self.assertTrue(any("conexão" in p for p in r["perguntas"]), r)

    def test_r4_sessao_que_nao_existe_mais_sai_da_lista_com_o_gasto_lancado(self):
        arq = self.pendente(desde=time_now() - 3600)
        r = portao().resgatar(self.r.raiz)
        self.assertFalse(arq.exists(), r)
        linha = self.r.registro()[-1]
        self.assertEqual((linha["ambiente"], linha["projeto"], linha["taxa_hora"]), ("colab", str(self.r.ok), 2.73))
        self.assertGreater(linha["duracao_s"], 3000)  # o tempo em que ela seguiu ligada conta no teto (C20)

    def test_r5_limpar_e_destravar_nao_desligam_sem_conexao(self):
        arq = self.pendente()
        self.r.env(**SEM_REDE)
        for acao in (portao().limpar, portao().destravar):
            r = acao(self.r.raiz)
            self.assertNotEqual(r["status"], "ok", r)
            self.assertTrue(arq.exists())

    def test_r6_sem_rede_nao_liga(self):
        """O login e a conexão são conferidos antes de ligar (MANUTENCAO 1d)."""
        self.r.env(**SEM_REDE)
        r = portao().rodar(self.r.raiz, "g-teste", self.r.ok, self.r.script())
        self.assertEqual(r["status"], "erro", r)
        self.assertIn("conexão", r["resumo"])
        self.assertIsNone(self.r.registro()[-1]["taxa_hora"], "não pode ter ligado máquina")
        self.assertIn("conexão", self.r.registro()[-1]["observacao"])  # MANUTENCAO 2: o motivo fica no registro

    def test_r7_com_maquina_pendente_nao_liga_outra(self):
        self.pendente()
        r = portao().rodar(self.r.raiz, "g-teste", self.r.ok, self.r.script())
        self.assertEqual(r["status"], "erro", r)
        self.assertIn("pendente", r["resumo"])
        self.assertIsNone(self.r.registro()[-1]["taxa_hora"])


def time_now():
    import time
    return time.time()


# ==========================================================================
# Vivos: máquinas CPU de verdade (AGENTES_TESTE_VIVO=1)
# ==========================================================================
SCRIPT_COMPLETO = '''
import hashlib, json, os, pathlib
saida = pathlib.Path("/content/saida"); saida.mkdir(exist_ok=True)
segredo = os.environ["TOKEN_TESTE_AGENTES"]
(saida / "a.txt").write_text("conteudo confirmado")
(saida / "b.txt").write_text("conteudo adulterado")
def item(nome, declarado=None):
    dados = (declarado or (saida / nome).read_text()).encode()
    return {"caminho": f"/content/saida/{nome}", "bytes": len(dados), "sha256": hashlib.sha256(dados).hexdigest()}
(saida / "MANIFESTO.json").write_text(json.dumps({"arquivos": [item("a.txt"), item("b.txt", "conteudo ORIGINALL")]}))
print("hash do segredo:", hashlib.sha256(segredo.encode()).hexdigest())
print("lote:", os.environ["LOTE"])
print("o segredo é", segredo)
'''


@unittest.skipUnless(VIVO, MOTIVO_VIVO)
class Vivo(CasoComRaiz):
    """Cada teste liga uma máquina CPU por poucos minutos e confere que ela foi desligada."""

    troca_config = {"timeout_total_s": 60}  # teste não passa de 1 min rodando (D-015)

    def tearDown(self):
        s = portao().sessoes(self.r.raiz)["resumo"]
        self.assertNotIn("ag-g-teste", s, "sobrou máquina ligada")

    def test_cv1_ciclo_completo(self):
        """Abre, roda com segredo, traz, confirma pelo manifesto, desliga e fecha."""
        self.r.env(TOKEN_TESTE_AGENTES=SEGREDO)
        destino = self.r.ok / "saida"
        r = portao().rodar(self.r.raiz, "g-teste", self.r.ok, self.r.script(conteudo=SCRIPT_COMPLETO),
                           env={"LOTE": "7"}, segredos=("TOKEN_TESTE_AGENTES",),
                           trazer=("/content/saida/a.txt", "/content/saida/b.txt"), destino=destino,
                           pedido="teste vivo do ciclo")
        # segredo chegou à VM (hash confere) e não vazou
        self.assertIn(hashlib.sha256(SEGREDO.encode()).hexdigest(), r["resumo"])
        self.assertIn("lote: 7", r["resumo"])
        self.assertNotIn(SEGREDO, json.dumps(r, ensure_ascii=False))
        self.assertNotIn(SEGREDO, self.r.registro_bruto())
        # a.txt confirmado; b.txt adulterado não fica
        self.assertEqual(r["status"], "parcial", r)
        self.assertEqual([Path(a).name for a in r["arquivos_alterados"]], ["a.txt"])
        self.assertEqual((destino / "a.txt").read_text(encoding="utf-8"), "conteudo confirmado")
        self.assertFalse((destino / "b.txt").exists(), "arquivo não confirmado não pode ficar")
        self.assertTrue(any("b.txt" in p for p in r["perguntas"]))
        # registro e porta fechada
        l = self.r.registro()[0]
        self.assertEqual((l["ambiente"], l["status"]), ("colab", "parcial"))
        self.assertIsNotNone(l["taxa_hora"])
        self.assertIn("balance", str(l["cota_antes"]).lower())
        self.assertFalse(self.r.trava().exists())

    def test_cv2_erro_no_script_desliga(self):
        r = portao().rodar(self.r.raiz, "g-teste", self.r.ok, self.r.script(conteudo="import sys\nsys.exit(3)\n"))
        self.assertEqual(r["status"], "erro", r)
        self.assertFalse(self.r.trava().exists())


@unittest.skipUnless(VIVO, MOTIVO_VIVO)
class VivoTimeout(CasoComRaiz):

    def test_cv3_timeout_desliga(self):
        """O limite por execução (--tempo-max, C18) vale: 60 s e a máquina desliga."""
        r = portao().rodar(self.r.raiz, "g-teste", self.r.ok,
                           self.r.script(conteudo="import time\ntime.sleep(300)\n"), tempo_max_s=60)
        self.assertEqual(r["status"], "erro")
        self.assertIn("timeout", r["resumo"].lower())
        self.assertNotIn("ag-g-teste", portao().sessoes(self.r.raiz)["resumo"])
        self.assertFalse(self.r.trava().exists())


@unittest.skipUnless(VIVO, MOTIVO_VIVO)
class VivoTeto(CasoComRaiz):
    troca_config = {"teto_unidades_por_execucao": 0.000001}

    def test_c13_teto_desliga_antes_de_rodar(self):
        r = portao().rodar(self.r.raiz, "g-teste", self.r.ok, self.r.script(conteudo='print("NAO_DEVIA_RODAR")\n'))
        taxa = self.r.registro()[0]["taxa_hora"]
        if not taxa:
            self.skipTest("a máquina CPU não mostrou taxa por hora; o teto não pode ser provado com ela")
        self.assertEqual(r["status"], "erro")
        self.assertIn("teto", r["resumo"].lower())
        self.assertNotIn("NAO_DEVIA_RODAR", r["resumo"])
        self.assertNotIn("ag-g-teste", portao().sessoes(self.r.raiz)["resumo"])


class EnvSemIgualNaoQuebraJson(CasoComRaiz):
    """MANUTENCAO 6: colab.py rodar --env CHAVE sem '=' devolve JSON de erro em vez de quebrar com ValueError."""

    def test_env_sem_igual_devolve_json_de_erro(self):
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = portao().main(["rodar", "--bot", "g-teste", "--projeto", str(self.r.ok), "--env", "CHAVE_SEM_IGUAL",
                                str(self.r.script())])
        self.assertNotEqual(rc, 0)
        dados = json.loads(buf.getvalue())
        self.assertEqual(dados["status"], "erro")
        self.assertIn("--env", dados["resumo"])


class C21TransporteHttpsMcp(CasoComRaiz):
    """Transporte HTTPS puro (colaboratory.googleapis.com/mcp) sem WebSocket e sem mockups (D-006)."""

    def test_espec_runtime_cpu_gpu_tpu_highmem(self):
        p = portao()
        self.assertEqual(p.espec_runtime(), {"variant": "VARIANT_CPU", "accelerator": "NONE", "shape": "SHAPE_STANDARD"})
        self.assertEqual(p.espec_runtime(high_mem=True),
                         {"variant": "VARIANT_CPU", "accelerator": "NONE", "shape": "SHAPE_HIGHMEM"})
        self.assertEqual(p.espec_runtime(gpu="L4"),
                         {"variant": "VARIANT_GPU", "accelerator": "L4", "shape": "SHAPE_STANDARD"})
        self.assertEqual(p.espec_runtime(gpu="A100", high_mem=True),
                         {"variant": "VARIANT_GPU", "accelerator": "A100", "shape": "SHAPE_HIGHMEM"})
        self.assertEqual(p.espec_runtime(tpu="v5e1"),
                         {"variant": "VARIANT_TPU", "accelerator": "V5E1", "shape": "SHAPE_STANDARD"})

    def test_mcp_sem_rede_falha_limpo(self):
        self.r.env(**SEM_REDE)
        with self.assertRaises(Exception):
            portao().mcp_listar_runtimes(self.r.raiz, timeout=5)

    def test_mcp_leitura_real_https_dentro_do_ambiente(self):
        p = portao()
        runtimes = p.mcp_listar_runtimes(self.r.raiz, timeout=30)
        self.assertIsInstance(runtimes, list)
        especs = p.mcp_especs_elegiveis(self.r.raiz, timeout=30)
        self.assertTrue(any(e.get("accelerator") == "NONE" for e in especs), especs)

    def test_resgatar_forcar_fecha_sem_esperar_pulso(self):
        p = portao()
        agora = 100_000
        self.assertEqual(p.decidir(agora, prazo=agora + 3600, pulso=agora - 10, fim=False), "esperar")
        self.assertEqual(p.decidir(agora, prazo=agora + 3600, pulso=agora - 10, fim=False, forcar=True), "fechar")


if __name__ == "__main__":
    unittest.main()
