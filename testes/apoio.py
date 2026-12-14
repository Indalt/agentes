"""Apoio comum aos testes do AGENTES (SPEC §12). Sem simulação: tudo roda contra o real.

Enquanto uma peça não existe, `carregar()` faz o teste falhar com "ainda não criado: <caminho>".
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

RAIZ_REAL = Path(__file__).resolve().parent.parent
PYTHON = sys.executable
VIVO = os.environ.get("AGENTES_TESTE_VIVO") == "1"
MOTIVO_VIVO = "liga máquina de verdade no Colab (gasta poucas unidades): rodar com AGENTES_TESTE_VIVO=1"

_CLI = str(RAIZ_REAL / "cli")
if _CLI not in sys.path:
    sys.path.insert(0, _CLI)


def carregar(relativo, nome=None):
    """Importa um módulo do AGENTES pelo caminho; falha (vermelho) se não existir."""
    caminho = RAIZ_REAL / relativo
    if not caminho.is_file():
        raise AssertionError(f"ainda não criado: {relativo}")
    nome = nome or relativo.replace("/", "_").removesuffix(".py")
    # Um módulo só por nome: o portão faz `import comum` e precisa ver a mesma classe Recusado.
    ja = sys.modules.get(nome)
    if ja is not None and Path(getattr(ja, "__file__", "")).resolve() == caminho.resolve():
        return ja
    spec = importlib.util.spec_from_file_location(nome, caminho)
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[nome] = modulo
    spec.loader.exec_module(modulo)
    return modulo


def config_real():
    caminho = RAIZ_REAL / "cli/colab/config.json"
    if not caminho.is_file():
        raise AssertionError("ainda não criado: cli/colab/config.json")
    return json.loads(caminho.read_text(encoding="utf-8"))


class RaizTemporaria:
    """Pasta AGENTES descartável que usa o Colab REAL (o comando de cli/colab/config.json).

    Isola só o que é nosso: registro, trava, estado de sessões e lista de projetos.
      <tmp>/projetos/ok       permitido
      <tmp>/projetos/secreto  permitido E excluído (excluído vence)
      <tmp>/projetos/fora     fora da lista
    """

    def __init__(self, **troca_config):
        self.raiz = Path(tempfile.mkdtemp(prefix="agentes_teste_"))
        (self.raiz / "cli" / "colab" / "estado").mkdir(parents=True)
        self.ok = self.raiz / "projetos" / "ok"
        self.secreto = self.raiz / "projetos" / "secreto"
        self.fora = self.raiz / "projetos" / "fora"
        for p in (self.ok, self.secreto, self.fora):
            p.mkdir(parents=True)
        self.escrever_json("cli/projetos.json",
                           {"permitidos": [str(self.ok), str(self.secreto)], "excluidos": [str(self.secreto)]})
        try:
            cfg = config_real()
        except BaseException:
            shutil.rmtree(self.raiz, ignore_errors=True)
            raise
        cfg.update(troca_config)
        self.escrever_json("cli/colab/config.json", cfg)
        skill_orig = RAIZ_REAL / "bots/google/plugin/skills/teoria-sistemas-desenvolvimento/SKILL.md"
        if skill_orig.is_file():
            skill_dest = self.raiz / "bots/google/plugin/skills/teoria-sistemas-desenvolvimento/SKILL.md"
            skill_dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(skill_orig, skill_dest)
        self._env_antigo = {}

    def escrever_json(self, relativo, dados):
        caminho = self.raiz / relativo
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
        return caminho

    def script(self, nome="job.py", conteudo='print("ola")\n', projeto=None):
        caminho = (projeto or self.ok) / nome
        caminho.write_text(conteudo, encoding="utf-8")
        return caminho

    def registro(self):
        caminho = self.raiz / "cli" / "registro.jsonl"
        if not caminho.exists():
            return []
        return [json.loads(l) for l in caminho.read_text(encoding="utf-8").splitlines() if l.strip()]

    def registro_bruto(self):
        caminho = self.raiz / "cli" / "registro.jsonl"
        return caminho.read_text(encoding="utf-8") if caminho.exists() else ""

    def trava(self):
        return self.raiz / "cli/colab/estado/trava"

    def env(self, **valores):
        for chave, valor in valores.items():
            if chave not in self._env_antigo:
                self._env_antigo[chave] = os.environ.get(chave)
            os.environ[chave] = str(valor)

    def fechar(self):
        for chave, valor in self._env_antigo.items():
            if valor is None:
                os.environ.pop(chave, None)
            else:
                os.environ[chave] = valor
        shutil.rmtree(self.raiz, ignore_errors=True)


class CasoComRaiz(unittest.TestCase):
    troca_config = {}

    def setUp(self):
        self.r = RaizTemporaria(**self.troca_config)
        self.addCleanup(self.r.fechar)


def envelhecer(caminho, segundos):
    t = time.time() - segundos
    os.utime(caminho, (t, t))
