"""Testes do Hermes Agent no portão comum (D-020, D-021). Escritos antes da ficha.

H1 (offline): a ficha só deixa o Hermes ler; nada de terminal, web, skills, memória ou subagentes.
H2 (ambiente, grátis): a imagem fixada existe nesta máquina.
H3 (vivo, gasta centavos da API): AGENTES_TESTE_HERMES=1. Um chamado real, só leitura, sem rastro.
"""
import json
import os
import unittest

from apoio import RAIZ_REAL, carregar
from test_conteiner import Caso, docker

FICHA = RAIZ_REAL / "cli/conteiner/bots/hermes.json"
PROIBIDOS = {"terminal", "web", "search", "browser", "skills", "memory", "delegation", "code_execution",
             "cronjob", "computer_use", "session_search", "connections", "kanban", "image_gen", "tts",
             "x_search", "video", "video_gen", "discord", "discord_admin", "debugging", "safe"}
VIVO = os.environ.get("AGENTES_TESTE_HERMES") == "1"


def ficha(nome="hermes"):
    c = RAIZ_REAL / f"cli/conteiner/bots/{nome}.json"
    if not c.is_file():
        raise AssertionError(f"ainda não criado: cli/conteiner/bots/{nome}.json")
    return json.loads(c.read_text(encoding="utf-8"))


def opcao(cmd, nome):
    return cmd[cmd.index(nome) + 1]


class H1Ficha(unittest.TestCase):
    nome = "hermes"

    def test_ficha_valida_no_portao(self):
        carregar("cli/conteiner/conteiner.py", "conteiner").ler_ficha(RAIZ_REAL, self.nome)

    def test_so_leitura_e_limites(self):
        f = ficha(self.nome)
        cmd = f["comando"]
        self.assertEqual(cmd[0], "hermes")
        self.assertNotIn("--yolo", cmd)
        self.assertIn("--ignore-user-config", cmd)
        self.assertIn("--oneshot", cmd)
        self.assertEqual(opcao(cmd, "--query-file"), "/entrada/pedido.txt")
        toolsets = set(opcao(cmd, "-t").split(","))
        self.assertFalse(toolsets & PROIBIDOS, f"ferramentas proibidas: {toolsets & PROIBIDOS}")
        self.assertLessEqual(int(opcao(cmd, "--max-turns")), 6)
        self.assertNotIn("--run-budget", cmd, "não existe no modo de uma pergunta; o tempo é do portão")
        self.assertEqual(f.get("ambiente", {}).get("HERMES_HOME"), "/home/bot/.hermes",
                         "a pasta do Hermes tem de ficar na memória descartável")

    def test_modelo_barato_e_chave_da_env(self):
        f = ficha()
        self.assertIn("flash-lite", opcao(f["comando"], "-m"))
        self.assertApiPeloPorteiro(f)

    def assertApiPeloPorteiro(self, f):
        """Sem internet e sem chave: só o porteiro da API (MANUTENCAO 1, D-013), com o modelo do comando."""
        self.assertEqual(f["api"], {"modelo": opcao(f["comando"], "-m"), "chave": "GEMINI_API_KEY_AGENTES"})
        self.assertFalse(f.get("rede", False), "o Hermes não tem internet; fala só com o porteiro")
        self.assertFalse(f.get("segredos"), "a chave fica com o porteiro, nunca no bot")


class H1Revisor(H1Ficha):
    """Hermes para revisões e sínteses: mesmo isolamento e ferramentas restritas a arquivo, modelo analítico forte."""
    nome = "hermes-revisor"

    def test_modelo_barato_e_chave_da_env(self):
        f = ficha(self.nome)
        self.assertEqual(opcao(f["comando"], "-m"), "gemini-4-hydrogen")
        self.assertEqual(opcao(f["comando"], "--reasoning"), "medium")
        self.assertApiPeloPorteiro(f)
        self.assertEqual(f["imagem"], ficha()["imagem"], "mesma imagem fixada do Hermes")


class H1Esforcos(unittest.TestCase):
    """Fichas por perfil de esforço do Hermes: mesmo isolamento, turnos limitados e todo modelo tarifado no porteiro."""
    FICHAS = {"hermes-carbon": ("gemini-4-carbon", "medium"), "hermes-carbon-alto": ("gemini-4-carbon", "high"),
              "hermes-neon-medio": ("gemini-4-neon", "medium"),
              "hermes-neon-alto": ("gemini-4-neon", "high"),
              "hermes-revisor": ("gemini-4-hydrogen", "medium"),
              "hermes-alto": ("gemini-4-hydrogen", "high"), "hermes-xalto": ("gemini-4-hydrogen", "xhigh")}

    def test_modelo_esforco_e_isolamento(self):
        for nome, (modelo, esforco) in self.FICHAS.items():
            with self.subTest(nome):
                f = ficha(nome)
                carregar("cli/conteiner/conteiner.py", "conteiner").ler_ficha(RAIZ_REAL, nome)
                self.assertEqual((opcao(f["comando"], "-m"), opcao(f["comando"], "--reasoning")), (modelo, esforco))
                H1Ficha.assertApiPeloPorteiro(self, f)
                self.assertEqual(f["imagem"], ficha()["imagem"])
                self.assertFalse(set(opcao(f["comando"], "-t").split(",")) & PROIBIDOS)
                self.assertLessEqual(int(opcao(f["comando"], "--max-turns")), 6,
                                     "voltas demais reenviam contexto e queimam saldo num chamado só")

    def test_teto_por_chamado_conservador(self):
        api_cfg = json.loads((RAIZ_REAL / "cli/conteiner/config.json").read_text(encoding="utf-8"))["api"]
        self.assertLessEqual(api_cfg["teto_por_chamado_brl"], 5.0,
                             "teto por chamado alto demais permite queimar dezenas de reais num erro")

    def test_todo_modelo_tem_preco(self):
        precos = json.loads((RAIZ_REAL / "cli/conteiner/config.json").read_text(encoding="utf-8"))["api"][
            "precos_usd_por_milhao"]
        for nome in [*self.FICHAS, "hermes"]:
            with self.subTest(nome):
                self.assertIn(ficha(nome)["api"]["modelo"], precos)


class H2Imagem(unittest.TestCase):
    def test_imagem_fixada_existe(self):
        p = docker("image", "inspect", ficha()["imagem"], "--format", "{{.Id}}")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), ficha()["imagem"])


@unittest.skipUnless(VIVO, "chamado real ao Gemini (centavos): rodar com AGENTES_TESTE_HERMES=1")
class H3ChamadoReal(Caso):
    def setUp(self):
        self.bot_cfg = ficha()
        super().setUp()
        env_real = (RAIZ_REAL / ".env").read_text(encoding="utf-8")
        chave = next(l.split("=", 1)[1].strip() for l in env_real.splitlines()
                     if l.startswith("GEMINI_API_KEY_AGENTES="))
        self.r.env(GEMINI_API_KEY_AGENTES=chave)
        self.chave = chave

    def test_le_o_projeto_e_nao_deixa_rastro(self):
        r = self.rodar(pedido="Leia o arquivo leia.txt desta pasta e responda só com o conteúdo dele, sem mais nada.",
                       tempo_max_s=300)
        self.assertEqual(r["status"], "ok", r)
        self.assertIn("conteudo do projeto", r["resumo"])
        self.assertNotIn(self.chave, json.dumps(r, ensure_ascii=False))
        self.assertNotIn(self.chave, self.r.registro_bruto())
        self.assertEqual(sorted(p.name for p in self.r.ok.iterdir()), ["leia.txt"], "o bot mexeu no projeto")
        l = self.r.registro()[-1]
        self.assertGreater(l["custo_brl"], 0, "o porteiro tem de contar o gasto")
        self.assertEqual(l["modelo"], "gemini-3.5-flash-lite")
        self.assertSemRastro()
        redes = docker("network", "ls", "--filter", "label=agentes=1", "--format", "{{.Name}}").stdout.split()
        self.assertEqual(redes, [], "sobrou rede do chamado")


if __name__ == "__main__":
    unittest.main()
