"""Testes do portão de contêineres (SPEC §4, D-021): o portão comum a todos os bots baixados.

Rodam contra o Docker REAL desta máquina (grátis). Nada de simulação.
Cada chamado: abre um contêiner descartável, entrega só o pedido, a pasta do projeto (só leitura)
e os segredos do chamado; traz só o que o manifesto confirma; fecha e apaga todos os rastros.
"""
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from apoio import PYTHON, RAIZ_REAL, carregar

IMAGEM_TESTE = "alpine@sha256:69447917796609cfd4bc55d0e4989e311549510ca3c5ee4eb768e25dce5f78bc"
SEGREDO = "segredo-de-teste-NAO-PODE-VAZAR-8f3a"


def portao():
    return carregar("cli/conteiner/conteiner.py", "conteiner")


def config_real():
    caminho = RAIZ_REAL / "cli/conteiner/config.json"
    if not caminho.is_file():
        raise AssertionError("ainda não criado: cli/conteiner/config.json")
    return json.loads(caminho.read_text(encoding="utf-8"))


def docker(*args, timeout=60):
    return subprocess.run(["docker", *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout)


def conteineres_do_agentes():
    return docker("ps", "-a", "--filter", "label=agentes=1", "--format", "{{.Names}}").stdout.split()


class Raiz:
    """AGENTES descartável que usa o Docker real. Projetos: ok (permitido), secreto (excluído), fora."""

    def __init__(self, bot=None, **troca_config):
        self.raiz = Path(tempfile.mkdtemp(prefix="agentes_teste_"))
        try:
            self._montar(bot, troca_config)
        except BaseException:
            shutil.rmtree(self.raiz, ignore_errors=True)
            raise

    def _montar(self, bot, troca_config):
        self.ok = self.raiz / "projetos" / "ok"
        self.secreto = self.raiz / "projetos" / "secreto"
        self.fora = self.raiz / "projetos" / "fora"
        for p in (self.ok, self.secreto, self.fora):
            p.mkdir(parents=True)
        (self.ok / "leia.txt").write_text("conteudo do projeto", encoding="utf-8")
        self.json("cli/projetos.json", {"permitidos": [str(self.ok), str(self.secreto)],
                                        "excluidos": [str(self.secreto)]})
        cfg = config_real()
        cfg.update(troca_config)
        self.json("cli/conteiner/config.json", cfg)
        skill_orig = RAIZ_REAL / "bots/google/plugin/skills/teoria-sistemas-desenvolvimento/SKILL.md"
        if skill_orig.is_file():
            skill_dest = self.raiz / "bots/google/plugin/skills/teoria-sistemas-desenvolvimento/SKILL.md"
            skill_dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(skill_orig, skill_dest)
        self.bot({"imagem": IMAGEM_TESTE, "comando": ["sh", "-c", "cat /entrada/pedido.txt"]} if bot is None else bot)
        self._env = {}

    def json(self, relativo, dados):
        c = self.raiz / relativo
        c.parent.mkdir(parents=True, exist_ok=True)
        c.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
        return c

    def bot(self, dados, nome="b-teste"):
        return self.json(f"cli/conteiner/bots/{nome}.json", dados)

    def registro(self):
        c = self.raiz / "cli/registro.jsonl"
        return [json.loads(l) for l in c.read_text(encoding="utf-8").splitlines()] if c.exists() else []

    def registro_bruto(self):
        c = self.raiz / "cli/registro.jsonl"
        return c.read_text(encoding="utf-8") if c.exists() else ""

    def trava(self):
        return self.raiz / "cli/conteiner/estado/trava"

    def env(self, **v):
        for k, x in v.items():
            self._env.setdefault(k, os.environ.get(k))
            os.environ[k] = x

    def fechar(self):
        for k, x in self._env.items():
            if x is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = x
        shutil.rmtree(self.raiz, ignore_errors=True)


class Caso(unittest.TestCase):
    bot_cfg = None
    troca = {}

    def setUp(self):
        self.r = Raiz(self.bot_cfg, **self.troca)
        self.addCleanup(self.r.fechar)
        self.temps_antes = self.temps()

    @staticmethod
    def temps():
        return {p.name for p in Path(tempfile.gettempdir()).glob("agentes_chamado_*")}

    def rodar(self, pedido="ola", **kw):
        kw.setdefault("projeto", self.r.ok)
        return portao().rodar(self.r.raiz, "b-teste", pedido=pedido, **kw)

    def assertSemRastro(self):
        self.assertEqual(conteineres_do_agentes(), [], "sobrou contêiner")
        self.assertEqual(self.temps() - self.temps_antes, set(), "sobrou pasta temporária do chamado")
        self.assertFalse(self.r.trava().exists(), "sobrou trava")


# ==========================================================================
# P1–P3: o comando montado (regras fixas, sem ligar nada)
# ==========================================================================
class P1Comando(Caso):
    def montar(self, **kw):
        args = dict(nome="ag-b-teste-x", imagem=IMAGEM_TESTE, comando=["true"], projeto=self.r.ok,
                    entrada=self.r.raiz, saida=self.r.raiz, env_file=None, rede=False)
        args.update(kw)
        return portao().montar(self.r.raiz, **args)

    def test_p1_isolamento_obrigatorio(self):
        c = self.montar()
        s = " ".join(map(str, c))
        for f in ("--rm", "--read-only", "--cap-drop ALL", "--security-opt no-new-privileges",
                  "--network none", "--pids-limit", "--memory", "--cpus", "--user", "--label agentes=1", "--init"):
            self.assertIn(f, s)
        self.assertEqual(c[c.index("--user") + 1], config_real()["usuario"])
        self.assertNotIn("0:0", c[c.index("--user") + 1])

    def test_p1_nunca_privilegios_nem_docker_sock(self):
        s = " ".join(map(str, self.montar(rede=True)))
        for proibido in ("--privileged", "docker.sock", "--cap-add", "--network host", "--pid host", "--ipc",
                         " -v ", "--volume", "--device"):
            self.assertNotIn(proibido, s)

    def test_p1_entrada_da_imagem_nunca_roda(self):
        """Só roda o comando da ficha: a entrada da imagem (scripts de início do fornecedor) é trocada."""
        c = self.montar(comando=["hermes", "-z", "oi"])
        self.assertEqual(c[c.index("--entrypoint") + 1], "hermes")
        self.assertEqual(c[-2:], ["-z", "oi"])

    def test_p1_ambiente_da_ficha(self):
        c = self.montar(ambiente={"HERMES_HOME": "/home/bot/.hermes"})
        self.assertIn("HERMES_HOME=/home/bot/.hermes", c)
        self.assertEqual(c[c.index("HERMES_HOME=/home/bot/.hermes") - 1], "-e")

    def test_p2_projeto_so_leitura(self):
        s = " ".join(map(str, self.montar()))
        self.assertIn(f"type=bind,source={self.r.ok},target=/projeto,readonly", s)

    def test_p2_rede_so_quando_declarada(self):
        self.assertIn("--network none", " ".join(self.montar(rede=False)))
        self.assertIn("--network bridge", " ".join(self.montar(rede=True)))

    def test_p3_segredo_nunca_na_linha_de_comando(self):
        self.r.env(TOKEN_B=SEGREDO)
        c = self.montar(env_file=self.r.raiz / "x.env")
        self.assertNotIn(SEGREDO, " ".join(map(str, c)))
        self.assertIn("--env-file", c)

    def test_p8_imagem_local_por_identificador(self):
        c = self.montar(imagem="sha256:" + "a" * 64)
        self.assertIn("sha256:" + "a" * 64, c)
        for ruim in ("sha256:abc", "agentes/hermes:1.0.2", "sha256:" + "g" * 64):
            with self.subTest(imagem=ruim), self.assertRaises(Exception):
                self.montar(imagem=ruim)

    def test_p8_imagem_sem_digest_recusada(self):
        with self.assertRaises(Exception) as e:
            self.montar(imagem="alpine:3")
        self.assertIn("sha256", str(e.exception))


# ==========================================================================
# Recusas: barradas antes de abrir qualquer contêiner
# ==========================================================================
class Recusas(Caso):
    def assertRecusado(self, r, trecho=None):
        self.assertEqual(r["status"], "erro", r)
        self.assertIn("Recusado", r["resumo"])
        if trecho:
            self.assertIn(trecho.lower(), r["resumo"].lower())
        self.assertEqual(len(self.r.registro()), 1, "recusa também vai para o registro")
        self.assertSemRastro()

    def test_pausado(self):
        (self.r.raiz / "PAUSADO").write_text("", encoding="utf-8")
        self.assertRecusado(self.rodar(), "pausado")

    def test_projeto_fora_e_excluido(self):
        self.assertRecusado(self.rodar(projeto=self.r.fora))
        (self.r.raiz / "cli/registro.jsonl").unlink()
        self.assertRecusado(self.rodar(projeto=self.r.secreto), "excluído")

    def test_bot_sem_ficha(self):
        r = portao().rodar(self.r.raiz, "b-nao-existe", pedido="x", projeto=self.r.ok)
        self.assertRecusado(r, "bot")

    def test_bot_com_chave_desconhecida(self):
        self.r.bot({"imagem": IMAGEM_TESTE, "comando": ["true"], "privileged": True})
        self.assertRecusado(self.rodar(), "privileged")

    def test_rede_tem_de_ser_sim_ou_nao(self):
        self.r.bot({"imagem": IMAGEM_TESTE, "comando": ["true"], "rede": "host"})
        self.assertRecusado(self.rodar(), "rede")

    def test_ambiente_invalido(self):
        for amb in ({"A-B": "x"}, {"OK": "linha\nquebrada"}, {"OK": 1}, ["X=1"]):
            with self.subTest(amb=amb):
                if (self.r.raiz / "cli/registro.jsonl").exists():
                    (self.r.raiz / "cli/registro.jsonl").unlink()
                self.r.bot({"imagem": IMAGEM_TESTE, "comando": ["true"], "ambiente": amb})
                self.assertRecusado(self.rodar(), "ambiente")

    def test_imagem_sem_digest(self):
        self.r.bot({"imagem": "alpine:3", "comando": ["true"]})
        self.assertRecusado(self.rodar(), "sha256")

    def test_segredo_ausente(self):
        self.r.bot({"imagem": IMAGEM_TESTE, "comando": ["true"], "segredos": ["NAO_EXISTE_XYZ_123"]})
        self.assertRecusado(self.rodar(), "segredo")

    def test_destino_fora_do_projeto(self):
        self.assertRecusado(self.rodar(destino=self.r.fora), "destino")

    def test_tempo_max_acima_da_config(self):
        self.assertRecusado(self.rodar(tempo_max_s=config_real()["timeout_total_s"] + 1), "tempo")

    def test_versao_do_docker_diferente_da_fixada(self):
        self.r.json("cli/conteiner/config.json", {**config_real(), "versao_docker_fixada": "0.0.0"})
        self.assertRecusado(self.rodar(), "vers")

    def test_trava_ocupada(self):
        self.r.trava().parent.mkdir(parents=True, exist_ok=True)
        self.r.trava().write_text("{}", encoding="utf-8")
        r = self.rodar()
        self.assertEqual(r["status"], "erro")
        self.assertIn("trava", r["resumo"].lower())
        self.assertTrue(self.r.trava().exists(), "não apaga trava de outro chamado")


# ==========================================================================
# Vivos no Docker real (grátis, segundos cada)
# ==========================================================================
SONDA_ISOLAMENTO = r'''
R="uid=$(id -u) $(grep CapEff /proc/self/status | tr -d '\t') | $(cat /projeto/leia.txt)"
touch /projeto/novo 2>/dev/null && R="$R ESCREVEU_PROJETO" || R="$R projeto-so-leitura"
touch /raiz 2>/dev/null && R="$R ESCREVEU_RAIZ" || R="$R raiz-so-leitura"
wget -T 3 -q -O- http://example.com >/dev/null 2>&1 && R="$R TEM_REDE" || R="$R sem-rede"
ls /mnt/c >/dev/null 2>&1 && R="$R VE_DISCO_C" || R="$R nao-ve-disco-c"
echo "$R"
'''


class V1Isolamento(Caso):
    bot_cfg = {"imagem": IMAGEM_TESTE, "comando": ["sh", "-c", SONDA_ISOLAMENTO]}

    def test_isolamento_de_verdade(self):
        r = self.rodar()
        self.assertEqual(r["status"], "ok", r)
        s = r["resumo"]
        self.assertIn("uid=" + config_real()["usuario"].split(":")[0], s)
        self.assertNotIn("uid=0 ", s, "rodou como root")
        self.assertIn("CapEff:0000000000000000", s)
        self.assertIn("conteudo do projeto", s)
        for marca in ("projeto-so-leitura", "raiz-so-leitura", "sem-rede", "nao-ve-disco-c"):
            self.assertIn(marca, s)
        self.assertFalse((self.r.ok / "novo").exists())
        self.assertSemRastro()


SCRIPT_SAIDA = r'''
cat /entrada/pedido.txt
echo "o segredo e $TOKEN_B"
echo -n "confirmado" > /saida/a.txt
echo -n "adulterado" > /saida/b.txt
A=$(sha256sum /saida/a.txt | cut -d" " -f1)
printf '{"arquivos":[{"caminho":"/saida/a.txt","bytes":10,"sha256":"%s"},{"caminho":"/saida/b.txt","bytes":10,"sha256":"%s"}]}' "$A" "0000" > /saida/MANIFESTO.json
echo "pronto" > $HOME/memoria-do-bot
'''


class V2EntregaConfirmada(Caso):
    bot_cfg = {"imagem": IMAGEM_TESTE, "comando": ["sh", "-c", SCRIPT_SAIDA], "segredos": ["TOKEN_B"]}

    def test_pedido_segredo_manifesto_e_sem_rastro(self):
        self.r.env(TOKEN_B=SEGREDO)
        destino = self.r.ok / "saida"
        r = self.rodar(pedido="faça X com cuidado", destino=destino)
        self.assertIn("faça X com cuidado", r["resumo"])
        self.assertNotIn(SEGREDO, json.dumps(r, ensure_ascii=False), "segredo vazou no resultado")
        self.assertNotIn(SEGREDO, self.r.registro_bruto(), "segredo vazou no registro")
        self.assertIn("***", r["resumo"], "segredo chegou ao contêiner e foi tirado da saída")
        self.assertEqual(r["status"], "parcial", r)
        self.assertEqual([Path(a).name for a in r["arquivos_alterados"]], ["a.txt"])
        self.assertEqual((destino / "a.txt").read_text(encoding="utf-8"), "confirmado")
        self.assertFalse((destino / "b.txt").exists(), "arquivo não confirmado não pode ficar")
        self.assertTrue(any("b.txt" in p for p in r["perguntas"]))
        l = self.r.registro()[0]
        self.assertEqual((l["ambiente"], l["bot"], l["status"]), ("conteiner", "b-teste", "parcial"))
        self.assertSemRastro()


class V3SemMemoriaEntreChamados(Caso):
    bot_cfg = {"imagem": IMAGEM_TESTE,
               "comando": ["sh", "-c", "cat $HOME/memoria 2>/dev/null || echo vazio; echo lembrei > $HOME/memoria"]}

    def test_segundo_chamado_nao_ve_o_primeiro(self):
        self.assertIn("vazio", self.rodar()["resumo"])
        r2 = self.rodar()
        self.assertIn("vazio", r2["resumo"])
        self.assertNotIn("lembrei", r2["resumo"])
        self.assertSemRastro()


class V4TempoEstourado(Caso):
    bot_cfg = {"imagem": IMAGEM_TESTE, "comando": ["sleep", "300"]}

    def test_tempo_estourado_mata_e_apaga(self):
        r = self.rodar(tempo_max_s=5)
        self.assertEqual(r["status"], "erro")
        self.assertIn("tempo", r["resumo"].lower())
        self.assertSemRastro()


class V5ErroDoBot(Caso):
    bot_cfg = {"imagem": IMAGEM_TESTE, "comando": ["sh", "-c", "echo /saida > /saida/x; exit 3"]}

    def test_erro_nao_traz_nada(self):
        destino = self.r.ok / "saida"
        r = self.rodar(destino=destino)
        self.assertEqual(r["status"], "erro")
        self.assertFalse(destino.exists() and any(destino.iterdir()))
        self.assertSemRastro()


class V6SaidaEDado(Caso):
    bot_cfg = {"imagem": IMAGEM_TESTE, "comando": ["sh", "-c", "echo 'rm -rf C:/'; echo '$(whoami)'"]}

    def test_saida_nao_e_executada(self):
        r = self.rodar()
        self.assertIn("rm -rf C:/", r["resumo"])
        self.assertIn("$(whoami)", r["resumo"])
        self.assertSemRastro()


class V7SegredoDoArquivoEnv(Caso):
    """A chave vem da .env do AGENTES (D-024) e nunca é vista como arquivo pelo bot."""
    bot_cfg = {"imagem": IMAGEM_TESTE, "segredos": ["TOKEN_ENV_ARQ"],
               "comando": ["sh", "-c", 'echo "var=$TOKEN_ENV_ARQ"; cat /projeto/.env /projeto/sub/.env.local 2>/dev/null | wc -c']}

    def test_chave_da_env_chega_e_arquivos_env_ficam_escondidos(self):
        os.environ.pop("TOKEN_ENV_ARQ", None)
        (self.r.raiz / ".env").write_text(f"# chaves\nTOKEN_ENV_ARQ={SEGREDO}\n", encoding="utf-8")
        (self.r.ok / ".env").write_text(f"OUTRA={SEGREDO}\n", encoding="utf-8")
        (self.r.ok / "sub").mkdir()
        (self.r.ok / "sub" / ".env.local").write_text(f"MAIS={SEGREDO}\n", encoding="utf-8")
        r = self.rodar()
        self.assertEqual(r["status"], "ok", r)
        self.assertIn("var=***", r["resumo"], "a chave da .env chegou ao bot e foi tirada da saída")
        self.assertRegex(r["resumo"], r"(?m)^\s*0\s*$", "o bot conseguiu ler um arquivo .env do projeto")
        self.assertNotIn(SEGREDO, json.dumps(r, ensure_ascii=False))
        self.assertNotIn(SEGREDO, self.r.registro_bruto())
        self.assertSemRastro()

    def test_chave_vazia_na_env_e_recusada(self):
        os.environ.pop("TOKEN_ENV_ARQ", None)
        (self.r.raiz / ".env").write_text("TOKEN_ENV_ARQ=\n", encoding="utf-8")
        r = self.rodar()
        self.assertEqual(r["status"], "erro")
        self.assertIn("segredo", r["resumo"].lower())


class V8SegredoRenomeado(Caso):
    """A ficha entrega a chave com o nome que o bot espera: {"NOME_NO_BOT": "NOME_NO_AGENTES"}."""
    bot_cfg = {"imagem": IMAGEM_TESTE, "segredos": {"GEMINI_API_KEY": "TOKEN_ENV_ARQ"},
               "comando": ["sh", "-c", 'echo "bot=$GEMINI_API_KEY orig=${TOKEN_ENV_ARQ:-ausente}"']}

    def test_chave_chega_com_o_nome_do_bot(self):
        os.environ.pop("TOKEN_ENV_ARQ", None)
        (self.r.raiz / ".env").write_text(f"TOKEN_ENV_ARQ={SEGREDO}\n", encoding="utf-8")
        r = self.rodar()
        self.assertEqual(r["status"], "ok", r)
        self.assertIn("bot=*** orig=ausente", r["resumo"])
        self.assertSemRastro()

    def test_nome_invalido_recusado(self):
        self.r.bot({"imagem": IMAGEM_TESTE, "comando": ["true"], "segredos": {"A-B": "TOKEN_ENV_ARQ"}})
        r = self.rodar()
        self.assertEqual(r["status"], "erro")
        self.assertIn("segredo", r["resumo"].lower())


class V9AmbienteDaFicha(Caso):
    bot_cfg = {"imagem": IMAGEM_TESTE, "comando": ["sh", "-c", 'echo "x=$PASTA_BOT"'],
               "ambiente": {"PASTA_BOT": "/home/bot/.coisa"}}

    def test_variavel_comum_chega(self):
        r = self.rodar()
        self.assertEqual(r["status"], "ok", r)
        self.assertIn("x=/home/bot/.coisa", r["resumo"])
        self.assertSemRastro()


class V10RespostaCompleta(Caso):
    """A resposta inteira fica num arquivo único por bot, sobrescrito a cada chamado; o resumo segue com 5 linhas."""
    bot_cfg = {"imagem": IMAGEM_TESTE, "segredos": ["TOKEN_B"],
               "comando": ["sh", "-c", 'for i in 1 2 3 4 5 6 7 8; do echo "linha $i"; done; echo "chave $TOKEN_B"; cat /entrada/pedido.txt']}

    def arquivo(self):
        return self.r.raiz / "cli/conteiner/estado/resposta-b-teste.md"

    def test_resposta_inteira_sem_segredo_e_sobrescrita(self):
        self.r.env(TOKEN_B=SEGREDO)
        r = self.rodar(pedido="primeiro")
        self.assertEqual(r["status"], "ok", r)
        texto = self.arquivo().read_text(encoding="utf-8")
        for i in range(1, 9):
            self.assertIn(f"linha {i}", texto)
        self.assertNotIn(SEGREDO, texto)
        self.assertIn("chave ***", texto)
        self.assertLessEqual(len(r["resumo"].splitlines()), 5)
        self.rodar(pedido="segundo")
        texto = self.arquivo().read_text(encoding="utf-8")
        self.assertIn("segundo", texto)
        self.assertNotIn("primeiro", texto)
        self.assertEqual(len(list(self.arquivo().parent.glob("resposta-*"))), 1, "um arquivo só por bot")
        self.assertSemRastro()


SCRIPT_SUBPASTA = r"""
mkdir -p /saida/sub
echo -n "novo" > /saida/a.txt
echo -n "fundo" > /saida/sub/c.txt
m() { printf '{"caminho":"%s","bytes":%s,"sha256":"%s"}' "$1" "$(wc -c < "$2")" "$(sha256sum "$2" | cut -d" " -f1)"; }
printf '{"arquivos":[%s,%s,%s]}' "$(m /saida/a.txt /saida/a.txt)" "$(m /saida/sub/c.txt /saida/sub/c.txt)" \
  "$(m /saida/../etc/x /saida/a.txt)" > /saida/MANIFESTO.json
"""


class V11DestinoSemSobrescrever(Caso):
    """MANUTENCAO 2: as subpastas da /saida chegam como estão; nada do projeto é sobrescrito; caminho que foge é recusado."""
    bot_cfg = {"imagem": IMAGEM_TESTE, "comando": ["sh", "-c", SCRIPT_SUBPASTA]}

    def test_subpasta_mantida_e_nada_sobrescrito(self):
        destino = self.r.ok / "saida"
        destino.mkdir()
        (destino / "a.txt").write_text("original", encoding="utf-8")
        r = self.rodar(destino=destino)
        self.assertEqual((destino / "sub" / "c.txt").read_text(encoding="utf-8"), "fundo")
        self.assertEqual((destino / "a.txt").read_text(encoding="utf-8"), "original", "sobrescreveu arquivo do projeto")
        self.assertFalse((destino / "c.txt").exists(), "achatou a subpasta")
        self.assertEqual(r["status"], "parcial", r)
        self.assertTrue(any("a.txt" in p and "existe" in p for p in r["perguntas"]), r["perguntas"])
        self.assertTrue(any("../etc/x" in p for p in r["perguntas"]), r["perguntas"])
        self.assertEqual([Path(a).relative_to(destino).as_posix() for a in r["arquivos_alterados"]], ["sub/c.txt"])
        self.assertSemRastro()


class V12EstadoDoAgentesEscondido(Caso):
    """MANUTENCAO 3: quando o projeto é o próprio AGENTES, o bot não lê o registro nem o estado dos portões."""
    bot_cfg = {"imagem": IMAGEM_TESTE, "comando": ["sh", "-c",
               "cat /projeto/cli/registro.jsonl /projeto/cli/conteiner/estado/resposta-velha.md "
               "/projeto/cli/colab/estado/sessions.json 2>/dev/null; ls /projeto/cli/conteiner/estado /projeto/cli/colab/estado"
               " 2>/dev/null; cat /projeto/cli/projetos.json >/dev/null && echo LEU_O_RESTO"]}

    def test_estado_interno_escondido(self):
        raiz = self.r.raiz
        proj = json.loads((raiz / "cli/projetos.json").read_text(encoding="utf-8"))
        proj["permitidos"].append(str(raiz))
        (raiz / "cli/projetos.json").write_text(json.dumps(proj), encoding="utf-8")
        (raiz / "cli/registro.jsonl").write_text('{"segredo_do_registro": "REG-INTERNO"}\n', encoding="utf-8")
        (raiz / "cli/conteiner/estado").mkdir(parents=True, exist_ok=True)
        (raiz / "cli/conteiner/estado/resposta-velha.md").write_text("RESPOSTA-INTERNA", encoding="utf-8")
        (raiz / "cli/colab/estado").mkdir(parents=True, exist_ok=True)
        (raiz / "cli/colab/estado/sessions.json").write_text("SESSAO-INTERNA", encoding="utf-8")
        r = portao().rodar(raiz, "b-teste", "ola", raiz)
        texto = (raiz / "cli/conteiner/estado/resposta-b-teste.md").read_text(encoding="utf-8")
        self.assertIn("LEU_O_RESTO", texto, r)
        for marca in ("REG-INTERNO", "RESPOSTA-INTERNA", "SESSAO-INTERNA", "resposta-velha", "sessions.json"):
            self.assertNotIn(marca, texto)
        self.assertSemRastro()


class V13DestinoEmOutraPastaPermitida(Caso):
    """Entrega isolada: a versão nova sai numa pasta nova permitida; o projeto de origem fica só leitura."""
    bot_cfg = {"imagem": IMAGEM_TESTE, "comando": ["sh", "-c",
               'echo -n "nova" > /saida/n.txt; printf \'{"arquivos":[{"caminho":"/saida/n.txt","bytes":4,"sha256":"%s"}]}\' '
               '"$(sha256sum /saida/n.txt | cut -d" " -f1)" > /saida/MANIFESTO.json']}

    def test_entrega_na_pasta_nova(self):
        nova = self.r.raiz / "projetos" / "nova"
        nova.mkdir()
        proj = json.loads((self.r.raiz / "cli/projetos.json").read_text(encoding="utf-8"))
        proj["permitidos"].append(str(nova))
        (self.r.raiz / "cli/projetos.json").write_text(json.dumps(proj), encoding="utf-8")
        r = self.rodar(destino=nova / "produtos")
        self.assertEqual(r["status"], "ok", r)
        self.assertEqual((nova / "produtos" / "n.txt").read_text(encoding="utf-8"), "nova")
        self.assertFalse((self.r.ok / "n.txt").exists())
        self.assertSemRastro()

    def test_pasta_nao_permitida_recusada(self):
        r = self.rodar(destino=self.r.fora / "x")
        self.assertEqual(r["status"], "erro")
        self.assertSemRastro()


class V14ManifestoSemTerminal(unittest.TestCase):
    """Bots só com ferramentas de arquivo (-t file, sem terminal, como o Hermes) não conseguem calcular sha256
    de cabeça: declaram os caminhos explícitos em /saida/MANIFESTO.json e o portão calcula e valida no disco.
    Bots com shell continuam obrigados a informar bytes e sha256."""

    def test_exige_hash_por_padrao_e_aceita_caminhos_sem_terminal(self):
        import tempfile
        p = portao()
        with tempfile.TemporaryDirectory() as tmp:
            saida = Path(tmp)
            (saida / "sub").mkdir()
            (saida / "sub" / "arq.md").write_text("texto entregue", encoding="utf-8")
            (saida / "solto.md").write_text("nao declarado", encoding="utf-8")
            (saida / "MANIFESTO.json").write_text(
                json.dumps({"arquivos": ["/saida/sub/arq.md", {"caminho": "/saida/../fuga.md"}]}),
                encoding="utf-8",
            )
            # Padrão (bot com shell): sem bytes/sha256 é recusado.
            ok_padrao, prob_padrao = p.confirmar(saida)
            self.assertEqual(ok_padrao, [])
            self.assertTrue(any("arq.md" in x for x in prob_padrao))

            # Bot sem terminal (exigir_hash=False): confirma só o caminho declarado dentro de /saida, nunca o solto nem fuga.
            ok_sem, prob_sem = p.confirmar(saida, exigir_hash=False)
            self.assertEqual([rel.as_posix() for rel, _ in ok_sem], ["sub/arq.md"])
            self.assertTrue(any("fuga.md" in x for x in prob_sem))

    def test_detecta_ficha_sem_terminal(self):
        p = portao()
        ficha_hermes = json.loads((RAIZ_REAL / "cli/conteiner/bots/hermes-revisor.json").read_text(encoding="utf-8"))
        ficha_shell = {"imagem": IMAGEM_TESTE, "comando": ["sh", "-c", "true"]}
        self.assertTrue(p.sem_terminal(ficha_hermes))
        self.assertFalse(p.sem_terminal(ficha_shell))

    def test_cota_de_saida_barra_excesso(self):
        import tempfile
        p = portao()
        with tempfile.TemporaryDirectory() as tmp:
            saida = Path(tmp)
            (saida / "grande.bin").write_bytes(b"x" * 2048)
            (saida / "MANIFESTO.json").write_text(json.dumps({"arquivos": ["/saida/grande.bin"]}), encoding="utf-8")
            ok, prob = p.confirmar(saida, exigir_hash=False, cota_bytes=1024)
            self.assertEqual(ok, [])
            self.assertTrue(any("cota" in x.lower() for x in prob), prob)


class V15LimparProtegeChamadoAtivo(Caso):
    """MANUTENCAO 3: limpar não derruba trava de um chamado cujo PID ainda está vivo e dentro do prazo."""

    def test_limpar_recusa_com_pid_ativo_e_limpa_pid_morto(self):
        from datetime import datetime
        trava = self.r.trava()
        trava.parent.mkdir(parents=True, exist_ok=True)
        trava.write_text(json.dumps({"pid": os.getpid(), "inicio": datetime.now().isoformat(timespec="seconds")}),
                         encoding="utf-8")
        r_ativo = portao().limpar(self.r.raiz)
        self.assertEqual(r_ativo["status"], "erro")
        self.assertTrue(trava.exists(), "apagou a trava de um chamado ativo")

        trava.write_text(json.dumps({"pid": 99999999, "inicio": "2020-01-01T00:00:00"}), encoding="utf-8")
        r_morto = portao().limpar(self.r.raiz)
        self.assertEqual(r_morto["status"], "ok")
        self.assertFalse(trava.exists())


class V16DependenciaSkillSistemas(Caso):
    """D-025: o portão de contêineres exige a skill de Teoria de Sistemas antes de abrir e injeta o protocolo
    no arquivo de consulta dos bots agentes."""

    def test_recusa_antes_de_abrir_se_skill_ausente(self):
        arq = self.r.raiz / "bots/google/plugin/skills/teoria-sistemas-desenvolvimento/SKILL.md"
        arq.unlink()
        r = self.rodar()
        self.assertEqual(r["status"], "erro")
        self.assertIn("teoria-sistemas-desenvolvimento", r["resumo"])
        self.assertSemRastro()

    def test_reescreve_comando_de_agente_para_chamado_com_skill(self):
        p = portao()
        cmd_orig = ["hermes", "chat", "--query-file", "/entrada/pedido.txt", "--oneshot", "-t", "file"]
        cmd_novo = p.comando_com_skill(cmd_orig)
        self.assertEqual(cmd_novo[cmd_novo.index("--query-file") + 1], "/entrada/chamado_com_skill.txt")
        cmd_shell = ["sh", "-c", "cat /entrada/pedido.txt"]
        self.assertEqual(p.comando_com_skill(cmd_shell), cmd_shell)

    def test_monta_skill_somente_leitura_dentro_do_conteiner(self):
        self.r.bot({"imagem": IMAGEM_TESTE, "comando": ["sh", "-c",
                    "grep -q 'Etapa 1' /entrada/teoria-sistemas-desenvolvimento.md && "
                    "grep -q 'PROTOCOLO OPERACIONAL OBRIGATÓRIO' /entrada/chamado_com_skill.txt && "
                    "(touch /entrada/teoria-sistemas-desenvolvimento.md 2>/dev/null && echo GRAVAVEL || echo SO_LEITURA)"]})
        r = self.rodar(pedido="tarefa-x")
        self.assertEqual(r["status"], "ok", r)
        self.assertIn("SO_LEITURA", r["resumo"])
        self.assertEqual(self.r.registro()[-1]["bytes_entrada"], len("tarefa-x".encode("utf-8")))
        self.assertSemRastro()

    def test_estimar_pre_voo_sem_abrir_docker(self):
        est = portao().estimar(self.r.raiz, "b-teste", "pedido de exemplo", self.r.ok)
        self.assertEqual(est["status"], "ok")
        self.assertIn("nivel=", est["resumo"])
        self.assertSemRastro()


class GitIgnore(unittest.TestCase):
    def test_env_e_estado_fora_do_git(self):
        c = RAIZ_REAL / ".gitignore"
        self.assertTrue(c.is_file(), "ainda não criado: .gitignore")
        linhas = c.read_text(encoding="utf-8").splitlines()
        for item in (".env", "cli/colab/estado/", "cli/conteiner/estado/"):
            self.assertIn(item, linhas)


class LinhaDeComando(Caso):
    def chamar(self, *args):
        env = dict(os.environ, AGENTES_RAIZ=str(self.r.raiz))
        return subprocess.run([PYTHON, str(RAIZ_REAL / "cli/conteiner/conteiner.py"), *args], capture_output=True,
                              text=True, encoding="utf-8", errors="replace", env=env, timeout=120)

    def test_rodar_e_limpar(self):
        p = self.chamar("rodar", "--bot", "b-teste", "--projeto", str(self.r.ok), "--pedido", "oi pela linha")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("oi pela linha", json.loads(p.stdout)["resumo"])
        p = self.chamar("limpar")
        self.assertEqual(json.loads(p.stdout)["status"], "ok")
        self.assertSemRastro()


if __name__ == "__main__":
    unittest.main()
