"""Testes reais do verificador formal Lean 4 + Std do AGENTES (D-006, D-007).

Sem mockups: compila e executa contratos reais no kernel Lean 4 dentro de contêiner
Docker offline (--network none, --read-only, usuário 65534:65534).
"""
import json
import subprocess
import unittest
from pathlib import Path

from apoio import PYTHON, RAIZ_REAL, CasoComRaiz, carregar

CONTRATO_VALIDO = """import Lean.Data.Json

structure Registro where
  valor : Int
  protegido : Bool
  publicado : Bool

def valido (r : Registro) : Bool :=
  r.valor >= 0 && (!r.protegido || !r.publicado)

theorem nunca_vaza_protegido (r : Registro) :
    valido r = true -> r.protegido = true -> r.publicado = false := by
  intro h hp
  unfold valido at h
  simp [hp] at h
  exact h.2

theorem testemunha_positiva :
    ∃ r : Registro, valido r = true := by
  refine ⟨{ valor := 100, protegido := true, publicado := false }, ?_⟩
  decide

theorem testemunha_negativa :
    ∃ r : Registro, valido r = false := by
  refine ⟨{ valor := 100, protegido := true, publicado := true }, ?_⟩
  decide

def verificarJson (conteudo : String) : Bool :=
  match Lean.Json.parse conteudo with
  | Except.error _ => false
  | Except.ok j =>
    match j.getObjValAs? Int "valor", j.getObjValAs? Bool "protegido", j.getObjValAs? Bool "publicado" with
    | Except.ok v, Except.ok prot, Except.ok pub => valido { valor := v, protegido := prot, publicado := pub }
    | _, _, _ => false
"""


def verificador():
    return carregar("cli/lean_verificador.py", "lean_verificador")


def docker(*args):
    cfg = json.loads((RAIZ_REAL / "cli/conteiner/config.json").read_text(encoding="utf-8"))
    return subprocess.run([*cfg["docker"], *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=30)


class L1EstruturaEImagem(CasoComRaiz):
    def test_pecas_e_imagem_fixada_existem(self):
        self.assertTrue((RAIZ_REAL / "cli/conteiner/lean.Dockerfile").is_file(), "falta cli/conteiner/lean.Dockerfile")
        verificador()
        cfg = json.loads((RAIZ_REAL / "cli/conteiner/config.json").read_text(encoding="utf-8"))
        img = cfg.get("imagem_lean", "")
        self.assertTrue(img.startswith("sha256:") and len(img) == 71, f"imagem_lean sem digest sha256: {img!r}")
        p = docker("image", "inspect", img, "--format", "{{.Id}}")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), img)

    def test_recusa_quando_pausado_ou_projeto_fora(self):
        m = verificador()
        contrato = self.r.ok / "ContratoPrincipio.lean"
        contrato.write_text(CONTRATO_VALIDO, encoding="utf-8")
        (self.r.raiz / "PAUSADO").write_text("", encoding="utf-8")
        r1 = m.validar_principio(self.r.raiz, self.r.ok, contrato)
        self.assertEqual(r1["status"], "erro")
        self.assertIn("pausado", r1["resumo"].lower())
        (self.r.raiz / "PAUSADO").unlink()

        c_fora = self.r.fora / "ContratoPrincipio.lean"
        c_fora.write_text(CONTRATO_VALIDO, encoding="utf-8")
        r2 = m.validar_principio(self.r.raiz, self.r.fora, c_fora)
        self.assertEqual(r2["status"], "erro")


class CasoLean(CasoComRaiz):
    def setUp(self):
        super().setUp()
        cfg = json.loads((RAIZ_REAL / "cli/conteiner/config.json").read_text(encoding="utf-8"))
        self.r.escrever_json("cli/conteiner/config.json", cfg)


class L2ValidarPrincipioKernelReal(CasoLean):
    def _rodar(self, texto):
        contrato = self.r.ok / "ContratoPrincipio.lean"
        contrato.write_text(texto, encoding="utf-8")
        return contrato, verificador().validar_principio(self.r.raiz, self.r.ok, contrato)

    def test_contrato_valido_compila_sem_axiomas_proibidos_e_congela_manifesto(self):
        contrato, r = self._rodar(CONTRATO_VALIDO)
        self.assertEqual(r["status"], "ok", r)
        manifesto = self.r.ok / "principio_lean.json"
        self.assertTrue(manifesto.is_file(), "deve gravar manifesto com sha256 congelado")
        dados = json.loads(manifesto.read_text(encoding="utf-8"))
        self.assertEqual(len(dados["sha256"]), 64)
        self.assertEqual(Path(dados["contrato"]).resolve(), contrato.resolve())

    def test_reprova_sorry(self):
        ruim = CONTRATO_VALIDO.replace(
            "  refine ⟨{ valor := 100, protegido := true, publicado := false }, ?_⟩\n  decide",
            "  sorry",
        )
        _, r = self._rodar(ruim)
        self.assertEqual(r["status"], "erro", r)
        self.assertIn("sorry", r["resumo"].lower())

    def test_reprova_axiom_customizado(self):
        ruim = CONTRATO_VALIDO + "\naxiom atalho_falso : 1 = 2\ntheorem usa_atalho : 1 = 2 := atalho_falso\n"
        _, r = self._rodar(ruim)
        self.assertEqual(r["status"], "erro", r)
        self.assertTrue("axiom" in r["resumo"].lower() or "atalho_falso" in r["resumo"].lower(), r)

    def test_reprova_native_decide(self):
        ruim = CONTRATO_VALIDO.replace(
            "  refine ⟨{ valor := 100, protegido := true, publicado := false }, ?_⟩\n  decide",
            "  refine ⟨{ valor := 100, protegido := true, publicado := false }, ?_⟩\n  native_decide",
        )
        _, r = self._rodar(ruim)
        self.assertEqual(r["status"], "erro", r)
        self.assertTrue("native_decide" in r["resumo"].lower() or "reducebool" in r["resumo"].lower(), r)

    def test_reprova_sem_testemunha_positiva_ou_negativa(self):
        sem_pos = CONTRATO_VALIDO.replace("theorem testemunha_positiva :", "theorem outra_coisa :")
        _, r1 = self._rodar(sem_pos)
        self.assertEqual(r1["status"], "erro", r1)

        sem_neg = CONTRATO_VALIDO.replace("theorem testemunha_negativa :", "theorem outra_neg :")
        _, r2 = self._rodar(sem_neg)
        self.assertEqual(r2["status"], "erro", r2)


class L3VerificarConclusaoOraculoReal(CasoLean):
    def setUp(self):
        super().setUp()
        self.m = verificador()
        self.contrato = self.r.ok / "ContratoPrincipio.lean"
        self.contrato.write_text(CONTRATO_VALIDO, encoding="utf-8")
        r = self.m.validar_principio(self.r.raiz, self.r.ok, self.contrato)
        self.assertEqual(r["status"], "ok", r)
        self.manifesto = self.r.ok / "principio_lean.json"

    def test_reprova_adulteracao_do_contrato_principio(self):
        self.contrato.write_text(CONTRATO_VALIDO + "\n-- alterado depois\n", encoding="utf-8")
        alvo = self.r.ok / "saida_ok.json"
        alvo.write_text(json.dumps({"valor": 10, "protegido": True, "publicado": False}), encoding="utf-8")
        r = self.m.verificar_conclusao(self.r.raiz, self.r.ok, self.manifesto, [alvo])
        self.assertEqual(r["status"], "erro", r)
        self.assertIn("sha256", r["resumo"].lower())

    def test_aprova_artefatos_validos_e_barra_violador_no_oraculo_lean(self):
        bom = self.r.ok / "bom.json"
        bom.write_text(json.dumps({"valor": 250, "protegido": True, "publicado": False}), encoding="utf-8")
        r_ok = self.m.verificar_conclusao(self.r.raiz, self.r.ok, self.manifesto, [bom])
        self.assertEqual(r_ok["status"], "ok", r_ok)

        vazou = self.r.ok / "vazou.json"
        vazou.write_text(json.dumps({"valor": 250, "protegido": True, "publicado": True}), encoding="utf-8")
        r_err = self.m.verificar_conclusao(self.r.raiz, self.r.ok, self.manifesto, [bom, vazou])
        self.assertEqual(r_err["status"], "erro", r_err)
        self.assertIn("vazou.json", r_err["resumo"])


class L4LinhaDeComando(CasoLean):
    def test_cli_validar_e_verificar_devolvem_json_valido(self):
        import os
        contrato = self.r.ok / "ContratoPrincipio.lean"
        contrato.write_text(CONTRATO_VALIDO, encoding="utf-8")
        env = dict(os.environ, AGENTES_RAIZ=str(self.r.raiz))
        p1 = subprocess.run(
            [PYTHON, str(RAIZ_REAL / "cli/lean_verificador.py"), "validar-principio",
             "--projeto", str(self.r.ok), "--contrato", str(contrato)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=60,
        )
        self.assertEqual(p1.returncode, 0, p1.stderr + p1.stdout)
        self.assertEqual(json.loads(p1.stdout)["status"], "ok")

        bom = self.r.ok / "bom.json"
        bom.write_text(json.dumps({"valor": 50, "protegido": False, "publicado": True}), encoding="utf-8")
        p2 = subprocess.run(
            [PYTHON, str(RAIZ_REAL / "cli/lean_verificador.py"), "verificar-conclusao",
             "--projeto", str(self.r.ok), "--manifesto", str(self.r.ok / "principio_lean.json"),
             "--artefato", str(bom)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=60,
        )
        self.assertEqual(p2.returncode, 0, p2.stderr + p2.stdout)
        self.assertEqual(json.loads(p2.stdout)["status"], "ok")


if __name__ == "__main__":
    unittest.main()
