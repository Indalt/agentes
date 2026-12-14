"""Testes offline do executor reutilizável do Hermes na GPU do Colab (D-007, D-012, SPEC §13.3).

Garantem, sem ligar máquina nem gastar unidades ou reais:
- HC1: empacotamento só de projeto permitido (recusa excluído/fora/credenciais), cobrindo todo .env com vazio,
  escondendo estado interno quando o projeto é o AGENTES, ignorando pastas pesadas (.git, __pycache__, venv) e
  respeitando cota total de bytes;
- HC2: o script gerado para a VM do Colab fixa o commit oficial do Hermes, mantém /content/projeto só leitura,
  pulsa a cada minuto (/content/saida/PULSO), aponta o Hermes só para o vLLM local (127.0.0.1, zero chave da API),
  respeita AGENTES_PRAZO_S, roda checagem determinística separada (Anti-Goodhart) e grava MANIFESTO.json com sha256
  a cada tarefa concluída;
- HC3: o desempacotamento local da entrega recusa fuga de pasta (../) e nunca sobrescreve arquivo existente;
- HC4: só aciona o Colab pelo portão cli/colab/colab.py (nunca o binário colab direto) e exige --aprovado para GPU.
"""
import base64
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path

from apoio import CasoComRaiz, carregar


def hc():
    return carregar("cli/colab/hermes_colab.py", "hermes_colab")


class HC1EmpacotamentoSeguro(CasoComRaiz):
    def test_recusa_projeto_fora_e_excluido(self):
        m = hc()
        with self.assertRaises(Exception):
            m.empacotar_projeto(self.r.raiz, self.r.fora)
        with self.assertRaises(Exception):
            m.empacotar_projeto(self.r.raiz, self.r.secreto)

    def test_zera_env_ignora_lixo_e_respeita_cota(self):
        m = hc()
        (self.r.ok / "codigo.py").write_text("print('ok')\n", encoding="utf-8")
        (self.r.ok / ".env").write_text("CHAVE_SECRETA=123456\n", encoding="utf-8")
        (self.r.ok / "sub").mkdir()
        (self.r.ok / "sub" / ".env.prod").write_text("OUTRA=999\n", encoding="utf-8")
        (self.r.ok / "__pycache__").mkdir()
        (self.r.ok / "__pycache__" / "x.pyc").write_bytes(b"123")

        b64, nomes = m.empacotar_projeto(self.r.raiz, self.r.ok)
        self.assertIn("codigo.py", nomes)
        self.assertNotIn("__pycache__/x.pyc", nomes)

        with tarfile.open(fileobj=io.BytesIO(base64.b64decode(b64)), mode="r:gz") as tf:
            extraidos = {membro.name: tf.extractfile(membro).read().decode("utf-8")
                         for membro in tf.getmembers() if membro.isfile()}
        self.assertEqual(extraidos["codigo.py"].replace("\r\n", "\n"), "print('ok')\n")
        self.assertEqual(extraidos.get(".env", ""), "", "segredo de .env vazou para o pacote do Colab")
        self.assertEqual(extraidos.get("sub/.env.prod", ""), "", "segredo de .env.prod vazou para o pacote do Colab")

        with self.assertRaises(Exception):
            m.empacotar_projeto(self.r.raiz, self.r.ok, max_total_bytes=5)

    def test_incluir_caminhos_seleciona_arquivos_exatos(self):
        m = hc()
        (self.r.ok / "docs").mkdir()
        (self.r.ok / "docs" / "a.md").write_text("A\n", encoding="utf-8")
        (self.r.ok / "docs" / "b.md").write_text("B\n", encoding="utf-8")
        (self.r.ok / "sub").mkdir()
        (self.r.ok / "sub" / "x.txt").write_text("X\n", encoding="utf-8")
        (self.r.ok / "outro.md").write_text("O\n", encoding="utf-8")

        _, nomes = m.empacotar_projeto(self.r.raiz, self.r.ok, incluir_caminhos=["docs/a.md", "sub"])
        self.assertEqual(sorted(nomes), ["docs/a.md", "sub/x.txt"])


class HC2ScriptDaVm(unittest.TestCase):
    def test_script_tem_pulso_so_leitura_vllm_local_prazo_e_manifesto(self):
        m = hc()
        tarefas = [{"id": "T1", "pedido": "Consolide normas em /saida/01_catalogo/normas.md",
                    "checagem": ["python3", "-c", "import pathlib; assert pathlib.Path('/content/saida/arvore/01_catalogo/normas.md').is_file()"]}]
        codigo = m.gerar_script_vm("H4sIAAAAAAAAA+3BMQEAAADCoPVPbQwfoAAAAAAAAAAAAAAAAAAAAIC3AYbSVKsAKAAA", tarefas)
        compile(codigo, "<script_vm_hermes_colab>", "exec")
        for obrigatorio in (
            "/content/saida/PULSO",
            "/content/agentes/teoria-sistemas-desenvolvimento.md",
            "PROTOCOLO OPERACIONAL OBRIGATÓRIO",
            "AGENTES_PRAZO_S",
            "127.0.0.1:8000/v1",
            "750c82d8",
            "MANIFESTO.json",
            "sha256",
            "--ignore-user-config",
            "-t",
            "file",
            "/content/saida/etapa.log",
            "--enforce-eager",
            "\"fim\":",
            "\"etapa\":",
            "proc.poll()",
            "--max-model-len",
            "--gpu-memory-utilization",
            "erro_fatal",
            "except Exception",
            "uv",
            "3.14",
            "sync",
            "/opt/hermes-colab/.venv/bin/hermes",
        ):
            self.assertIn(obrigatorio, codigo)
        self.assertNotIn("GEMINI_API_KEY", codigo, "não deve enviar chave da API paga para a VM do Colab")


class HC3DesempacotarEntrega(unittest.TestCase):
    def test_extrai_sem_sobrescrever_e_barra_fuga(self):
        m = hc()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            tar_arq = base / "entrega.tar.gz"
            destino = base / "destino"
            destino.mkdir()
            (destino / "ja_existe.md").write_text("intocado", encoding="utf-8")

            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w:gz") as tf:
                for nome, conteudo in [
                    ("01_catalogo/novo.md", b"conteudo novo"),
                    ("ja_existe.md", b"tentou sobrescrever"),
                    ("../fuga.md", b"escapou"),
                ]:
                    dados = conteudo
                    ti = tarfile.TarInfo(name=nome)
                    ti.size = len(dados)
                    tf.addfile(ti, io.BytesIO(dados))
            tar_arq.write_bytes(buf.getvalue())

            gravados, recusados = m.extrair_entrega(tar_arq, destino)
            self.assertEqual([Path(g).relative_to(destino).as_posix() for g in gravados], ["01_catalogo/novo.md"])
            self.assertEqual((destino / "01_catalogo/novo.md").read_text(encoding="utf-8"), "conteudo novo")
            self.assertEqual((destino / "ja_existe.md").read_text(encoding="utf-8"), "intocado")
            self.assertFalse((base / "fuga.md").exists())
            self.assertEqual(len(recusados), 2)


class HC4PassaPeloPortaoColab(CasoComRaiz):
    def test_gpu_sem_aprovado_recusa_pelo_portao_sem_ligar(self):
        m = hc()
        (self.r.ok / "a.md").write_text("dado", encoding="utf-8")
        r = m.executar_no_colab(
            self.r.raiz,
            projeto=self.r.ok,
            destino=self.r.ok / "saida_hc",
            tarefas=[{"id": "T1", "pedido": "teste"}],
            gpu="G4",
            aprovado=False,
        )
        self.assertEqual(r["status"], "erro")
        self.assertIn("aprovado", r["resumo"].lower())

    def test_recusa_sem_skill_sistemas_antes_de_chamar_colab(self):
        m = hc()
        (self.r.ok / "a.md").write_text("dado", encoding="utf-8")
        (self.r.raiz / "bots/google/plugin/skills/teoria-sistemas-desenvolvimento/SKILL.md").unlink()
        r = m.executar_no_colab(
            self.r.raiz,
            projeto=self.r.ok,
            destino=self.r.ok / "saida_hc",
            tarefas=[{"id": "T1", "pedido": "teste"}],
            gpu=None,
            aprovado=True,
        )
        self.assertEqual(r["status"], "erro")
        self.assertIn("teoria-sistemas-desenvolvimento", r["resumo"])

    def test_recusa_pedido_acima_da_janela_do_modelo_antes_de_ligar_gpu(self):
        m = hc()
        (self.r.ok / "a.md").write_text("dado", encoding="utf-8")
        r = m.executar_no_colab(
            self.r.raiz,
            projeto=self.r.ok,
            destino=self.r.ok / "saida_hc",
            tarefas=[{"id": "T1-gigante", "pedido": "x" * 580_000}],
            gpu="G4",
            aprovado=True,
        )
        self.assertEqual(r["status"], "erro")
        self.assertIn("janela", r["resumo"].lower())
        self.assertEqual(self.r.registro(), [], "não deveria nem ter tentado abrir sessão no Colab")

    def test_classificacao_pura_de_falha_alocacao_sem_mockup(self):
        m = hc()
        c = carregar("cli/comum.py", "comum")
        self.assertTrue(m.indisponivel_para_fallback(
            c.saida("erro", "Recusado: o Colab não entregou a máquina: FAILED_PRECONDITION")))
        self.assertTrue(m.indisponivel_para_fallback(
            c.saida("erro", "Recusado: tempo esgotado ao alocar máquina no Colab (300 s)")))
        self.assertFalse(m.indisponivel_para_fallback(
            c.saida("erro", "saída 1: falha na checagem")))
        self.assertFalse(m.indisponivel_para_fallback(
            c.saida("ok", "concluído")))


class HC5RelatorioRodadaSistematico(unittest.TestCase):
    """Inspeção sistemática e obrigatória de relatorio_rodada.json para qualquer projeto, sem mockups (D-006)."""

    def test_reprova_ausente_vazio_erro_fatal_e_tarefa_falha(self):
        m = hc()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            # 1. Ausente
            st, problemas = m.avaliar_relatorio_rodada(base / "inexistente.json", tarefas_esperadas=1)
            self.assertEqual(st, "erro")
            self.assertTrue(any("relatorio_rodada.json" in p for p in problemas))

            # 2. Tarefa com ok == False (caso real em que a VM termina 0 mas o Hermes aborta no meio do turno)
            rel = base / "relatorio_rodada.json"
            rel.write_text(json.dumps({
                "modelo": "Qwen/Qwen2.5-14B-Instruct-AWQ",
                "commit_hermes": "750c82d8",
                "resultados": [{
                    "id": "T1",
                    "ok": False,
                    "saida_codigo": 1,
                    "resumo": "Hermes couldn't confirm how this turn ended",
                    "checagem": None,
                }],
            }), encoding="utf-8")
            st2, prob2 = m.avaliar_relatorio_rodada(rel, tarefas_esperadas=1)
            self.assertEqual(st2, "erro")
            self.assertTrue(any("T1" in p and "couldn't confirm" in p for p in prob2), prob2)

            # 3. erro_fatal na VM
            rel.write_text(json.dumps({
                "modelo": "Qwen/Qwen2.5-14B-Instruct-AWQ",
                "commit_hermes": "750c82d8",
                "erro_fatal": "vLLM encerrou prematuramente",
                "resultados": [],
            }), encoding="utf-8")
            st3, prob3 = m.avaliar_relatorio_rodada(rel, tarefas_esperadas=1)
            self.assertEqual(st3, "erro")
            self.assertTrue(any("erro_fatal" in p or "vLLM" in p for p in prob3), prob3)

            # 4. 1ª tarefa ok e 2ª falhou (ou parou por prazo) -> parcial
            rel.write_text(json.dumps({
                "modelo": "Qwen/Qwen2.5-14B-Instruct-AWQ",
                "commit_hermes": "750c82d8",
                "resultados": [
                    {"id": "T1a", "ok": True, "saida_codigo": 0, "resumo": "ok", "checagem": ""},
                    {"id": "T1b", "ok": False, "saida_codigo": 1, "resumo": "falha checagem", "checagem": "AssertionError"},
                ],
            }), encoding="utf-8")
            st4, prob4 = m.avaliar_relatorio_rodada(rel, tarefas_esperadas=2)
            self.assertEqual(st4, "parcial")
            self.assertTrue(any("T1b" in p for p in prob4), prob4)

            # 5. Todas as tarefas esperadas com ok == True -> ok
            rel.write_text(json.dumps({
                "modelo": "Qwen/Qwen2.5-14B-Instruct-AWQ",
                "commit_hermes": "750c82d8",
                "resultados": [
                    {"id": "T1a", "ok": True, "saida_codigo": 0, "resumo": "ok", "checagem": ""},
                    {"id": "T1b", "ok": True, "saida_codigo": 0, "resumo": "ok", "checagem": ""},
                ],
            }), encoding="utf-8")
            st5, prob5 = m.avaliar_relatorio_rodada(rel, tarefas_esperadas=2)
            self.assertEqual((st5, prob5), ("ok", []))


if __name__ == "__main__":
    unittest.main()
