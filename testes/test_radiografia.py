"""Testes do módulo universal de pré-desenvolvimento `cli/radiografia.py` (RG1–RG4).

Valida, sem acoplamento a nenhum projeto específico (D-025):
- RG1: radiografia determinística de 100% do disco (código, testes, docs, pastas paralelas),
  capturando pendências (`TODO`, `FIXME`, `[ABERTO]`, itens de `RETOMAR.md`) e ignorando `.env*`/`.git`;
- RG2: modo conferência de material já reunido contra o disco real (identifica código, testes e
  pastas paralelas não cobertas + caminhos citados que não existem mais no disco);
- RG3: modo projeto parado (fatia insumos em lotes <= max_lote_bytes compatíveis com a janela da GPU)
  e respeita `PAUSADO` e `cli/projetos.json`;
- RG4: interface de linha de comando devolvendo JSON estrito (`cli/saida.schema.json`).
"""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from apoio import RAIZ_REAL, CasoComRaiz, carregar


def radiografia():
    return carregar("cli/radiografia.py", "radiografia")


def comum():
    return carregar("cli/comum.py", "comum")


def _montar_projeto_exemplo(pasta: Path):
    (pasta / "scripts").mkdir(parents=True, exist_ok=True)
    (pasta / "testes").mkdir(parents=True, exist_ok=True)
    (pasta / "docs").mkdir(parents=True, exist_ok=True)
    (pasta / "frente_extra").mkdir(parents=True, exist_ok=True)
    (pasta / ".git").mkdir(parents=True, exist_ok=True)

    (pasta / "scripts/motor.py").write_text("# TODO: corrigir falha codigo 1\ndef run():\n    return 1\n", encoding="utf-8")
    (pasta / "scripts/obsoleto.py").write_text("# FIXME: remover script legado\n", encoding="utf-8")
    (pasta / "testes/test_motor.py").write_text("import unittest\nclass T(unittest.TestCase):\n    pass\n", encoding="utf-8")
    (pasta / "docs/norma.md").write_text("# Norma\n- [ABERTO] definir exportacao\n", encoding="utf-8")
    (pasta / "RETOMAR.md").write_text(
        "# RETOMAR\n## Em aberto\n- [problema] falha recorrente em scripts/motor.py\n"
        "- [pendencia] remover scripts/obsoleto.py\n## Proximo\n- rodar testes\n",
        encoding="utf-8",
    )
    (pasta / "frente_extra/README.md").write_text("# Frente paralela\n", encoding="utf-8")
    (pasta / ".env").write_text("SEGREDO=nao_ler_nunca\n", encoding="utf-8")
    (pasta / ".git/HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")


class RG1RadiografiaDeterministica(CasoComRaiz):
    """RG1: varre 100% do disco real sem excluir código/testes e sem vazar .env."""

    def test_mapeia_codigo_testes_pendencias_e_ignora_env_e_git(self):
        _montar_projeto_exemplo(self.r.ok)
        rg = radiografia()
        mapa = rg.radiografar(self.r.raiz, self.r.ok)

        caminhos = {a["caminho"] for a in mapa["arquivos"]}
        self.assertIn("scripts/motor.py", caminhos)
        self.assertIn("testes/test_motor.py", caminhos)
        self.assertIn("frente_extra/README.md", caminhos)
        self.assertNotIn(".env", caminhos)
        self.assertFalse(any(c.startswith(".git/") for c in caminhos))

        self.assertEqual(mapa["contagem_por_categoria"]["codigo"], 2)
        self.assertEqual(mapa["contagem_por_categoria"]["teste"], 1)
        self.assertGreaterEqual(len(mapa["marcadores"]), 3)  # TODO, FIXME, [ABERTO]
        self.assertEqual(len(mapa["itens_retomar"]), 2)
        self.assertIn("frente_extra", mapa["pastas_raiz"])


class RG2ConferenciaMaterialReunido(CasoComRaiz):
    """RG2: cruza material já reunido com 100% do disco real."""

    def test_detecta_codigo_testes_e_frentes_fora_do_material_reunido(self):
        _montar_projeto_exemplo(self.r.ok)
        reunido = self.r.raiz / "projetos" / "pacote_reunido"
        reunido.mkdir(parents=True)
        self.r.escrever_json(
            "cli/projetos.json",
            {"permitidos": [str(self.r.ok), str(reunido)], "excluidos": [str(self.r.secreto)]},
        )
        # Material reunido cita apenas docs/norma.md e um caminho que nao existe mais.
        (reunido / "resumo.md").write_text(
            "# Pacote reunido\nBaseado em `docs/norma.md` e no antigo `scripts/apagado.py`.\n",
            encoding="utf-8",
        )

        rg = radiografia()
        laudo = rg.conferir(self.r.raiz, self.r.ok, reunido)

        self.assertIn("docs/norma.md", laudo["cobertos"])
        self.assertIn("scripts/motor.py", laudo["nao_cobertos_codigo"])
        self.assertIn("testes/test_motor.py", laudo["nao_cobertos_testes"])
        self.assertIn("frente_extra", laudo["pastas_sem_cobertura"])
        self.assertIn("scripts/apagado.py", laudo["citados_inexistentes"])
        self.assertGreaterEqual(len(laudo["pendencias_retomar_nao_cobertas"]), 1)


class RG3ProjetoParadoESeguranca(CasoComRaiz):
    """RG3: fatia projeto parado em lotes para GPU e obedece travas do AGENTES."""

    def test_fatia_em_lotes_compativeis_com_janela_gpu(self):
        _montar_projeto_exemplo(self.r.ok)
        (self.r.ok / "docs/grande.md").write_text("linha de conteudo\n" * 600, encoding="utf-8")
        rg = radiografia()
        lotes = rg.montar_lotes(self.r.raiz, self.r.ok, max_lote_bytes=4096)
        self.assertGreaterEqual(len(lotes), 2)
        for lote in lotes:
            self.assertLessEqual(lote["bytes"], 4096)
            self.assertTrue(lote["itens"])

    def test_recusa_quando_pausado_ou_projeto_fora_da_lista(self):
        rg = radiografia()
        c = comum()
        with self.assertRaises(c.Recusado):
            rg.radiografar(self.r.raiz, self.r.fora)
        (self.r.raiz / "PAUSADO").write_text("", encoding="utf-8")
        with self.assertRaises(c.Recusado):
            rg.radiografar(self.r.raiz, self.r.ok)


class RG4LinhaDeComando(CasoComRaiz):
    """RG4: CLI devolve JSON no contrato `cli/saida.schema.json`."""

    def test_cli_mapear_e_conferir_devolvem_contrato_valido(self):
        _montar_projeto_exemplo(self.r.ok)
        env = {**os.environ, "AGENTES_RAIZ": str(self.r.raiz)}
        script = str(RAIZ_REAL / "cli/radiografia.py")
        p = subprocess.run(
            [sys.executable, script, "mapear", "--projeto", str(self.r.ok)],
            capture_output=True, text=True, encoding="utf-8", env=env,
        )
        self.assertEqual(p.returncode, 0, p.stderr or p.stdout)
        dados = json.loads(p.stdout)
        self.assertEqual(comum().validar_saida(dados), [])
        self.assertEqual(dados["status"], "ok")
        self.assertIn("codigo=2", dados["resumo"])
