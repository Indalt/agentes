"""Testes reais das decisões D-029 a D-034 do AGENTES (D-006, D-007, sem mockups)."""
import http.client
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from apoio import PYTHON, RAIZ_REAL, CasoComRaiz, carregar


def _comum():
    return carregar("cli/comum.py", "comum")


def _medicao():
    return carregar("cli/medicao.py", "medicao")


def _conteiner():
    return carregar("cli/conteiner/conteiner.py", "conteiner")


def _porteiro():
    return carregar("cli/conteiner/porteiro.py", "porteiro")


def _esquema():
    return carregar("cli/colab/esquema_estado.py", "esquema_estado")


def _hermes_colab():
    return carregar("cli/colab/hermes_colab.py", "hermes_colab")


def _lean():
    return carregar("cli/lean_verificador.py", "lean_verificador")


class D029LiquidacaoEModuloPromover(CasoComRaiz):
    """D-029: entrega íntegra com returncode != 0 vai para estado/resgatados/<id> e promove em 0 s."""

    def test_resgate_e_promocao_sem_gasto_extra(self):
        c = _conteiner()
        temp_saida = self.r.raiz / "tmp_saida_d029"
        temp_saida.mkdir(parents=True)
        (temp_saida / "entrega.md").write_text("conteudo integro validado", encoding="utf-8")
        (temp_saida / "MANIFESTO.json").write_text(
            json.dumps({"arquivos": [{"caminho": "/saida/entrega.md"}]}), encoding="utf-8"
        )
        res = c.liquidar_saida_pos_execucao(
            self.r.raiz,
            chamado_id="ch-d029-1",
            returncode=1,
            saida=temp_saida,
            destino=self.r.ok,
            exigir_hash=False,
            cota_bytes=64 * 1024 * 1024,
            texto="falha no turno final",
        )
        self.assertEqual(res["status"], "parcial", res)
        self.assertFalse((self.r.ok / "entrega.md").exists(), "não deve escrever direto no destino em parcial")
        resgate_dir = self.r.raiz / "cli/conteiner/estado/resgatados/ch-d029-1"
        self.assertTrue((resgate_dir / "entrega.md").is_file())

        prom = c.promover(self.r.raiz, "ch-d029-1", self.r.ok, exigir_hash=False)
        self.assertEqual(prom["status"], "ok", prom)
        self.assertEqual((self.r.ok / "entrega.md").read_text(encoding="utf-8"), "conteudo integro validado")


class D030PorteiroStubsECurtoCircuito(unittest.TestCase):
    """D-030: stub local /v1beta/models, silêncio em /v1beta/api/show e curto-circuito pós-manifesto."""

    def test_stubs_e_curto_circuito_sse(self):
        p = _porteiro()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            saida_dir = base / "saida"
            saida_dir.mkdir()
            uso_arq = base / "uso.json"

            # Inicia servidor Porteiro em thread local isolada com PORTEIRO_SAIDA ativo
            env_ant = {k: os.environ.get(k) for k in ("PORTEIRO_CHAVE", "PORTEIRO_MODELO", "PORTEIRO_SAIDA",
                                                       "PORTEIRO_EXIGIR_HASH", "PORTEIRO_USO", "PORTEIRO_TETO_BRL")}
            os.environ["PORTEIRO_CHAVE"] = "chave-falsa-local"
            os.environ["PORTEIRO_MODELO"] = "gemini-4-carbon"
            os.environ["PORTEIRO_SAIDA"] = str(saida_dir)
            os.environ["PORTEIRO_EXIGIR_HASH"] = "0"
            os.environ["PORTEIRO_USO"] = str(uso_arq)
            os.environ["PORTEIRO_TETO_BRL"] = "5.0"
            try:
                srv = p.criar_servidor_teste("127.0.0.1", 0)
                porta = srv.server_address[1]
                t = threading.Thread(target=srv.serve_forever, daemon=True)
                t.start()
                try:
                    # 1. GET /v1beta/models retorna 200 apenas com PORTEIRO_MODELO
                    conn = http.client.HTTPConnection("127.0.0.1", porta, timeout=5)
                    conn.request("GET", "/v1beta/models")
                    r1 = conn.getresponse()
                    corpo1 = json.loads(r1.read().decode("utf-8"))
                    self.assertEqual(r1.status, 200)
                    self.assertEqual([m["name"] for m in corpo1["models"]], ["models/gemini-4-carbon"])

                    # 2. POST /v1beta/api/show retorna 404 silencioso (incrementa sondagens_runtime_ignoradas)
                    conn.request("POST", "/v1beta/api/show", body=b"{}")
                    r2 = conn.getresponse()
                    r2.read()
                    self.assertEqual(r2.status, 404)

                    # 3. Curto-circuito pós-manifesto: cria arquivo + MANIFESTO.json válidos e chama generateContent
                    (saida_dir / "rel.md").write_text("ok", encoding="utf-8")
                    (saida_dir / "MANIFESTO.json").write_text(
                        json.dumps({"arquivos": [{"caminho": "/saida/rel.md"}]}), encoding="utf-8"
                    )
                    conn.request(
                        "POST",
                        "/v1beta/models/gemini-4-carbon:generateContent",
                        body=json.dumps({"contents": [{"role": "user", "parts": [{"text": "oi"}]}]}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                    )
                    r3 = conn.getresponse()
                    corpo3 = json.loads(r3.read().decode("utf-8"))
                    conn.close()
                    self.assertEqual(r3.status, 200)
                    self.assertEqual(corpo3["candidates"][0]["finishReason"], "STOP")
                finally:
                    srv.shutdown()
                    srv.server_close()
            finally:
                for k, v in env_ant.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v


class D031PreEmpacotamentoETelemetria(CasoComRaiz):
    """D-030/D-031: --empacotar-alvos e --insumo-telemetria sanitizado sem expor estado_interno."""

    def test_pre_empacotamento_e_telemetria(self):
        c = _conteiner()
        (self.r.ok / "a.py").write_text("L1\nL2\nL3\nL4\n", encoding="utf-8")
        pac = c.montar_contexto_alvos(self.r.ok, ["a.py:L2-L3"])
        self.assertIn("L2", pac)
        self.assertIn("L3", pac)
        self.assertNotIn("L4", pac)

        self.r.escrever_json("cli/registro.jsonl", {"ambiente": "conteiner", "status": "ok", "custo_brl": 1.2})
        tel = c.gerar_insumo_telemetria(self.r.raiz, janela=5)
        dados = json.loads(tel)
        self.assertIn("registro_recorte", dados)
        self.assertIn("mapa_ocultacao", dados)


class D032FisicaVramEFlags(CasoComRaiz):
    """D-032: equação física de VRAM, VRAM_PLACA_GB utilizável e flags --max-num-seqs 2."""

    def test_vram_utilizavel_e_flags_vllm(self):
        m = _medicao()
        self.assertLess(m.VRAM_PLACA_GB["T4"], 15.0)
        self.assertGreaterEqual(m.VRAM_PLACA_GB["L4"], 22.0)
        vram_14b = m.estimar_vram_runtime_gb("Qwen/Qwen2.5-14B-Instruct-AWQ", max_model_len=16384, max_num_seqs=2)
        self.assertGreater(vram_14b, m.VRAM_PLACA_GB["T4"])
        self.assertLessEqual(vram_14b, m.VRAM_PLACA_GB["L4"])

        hc = _hermes_colab()
        codigo = hc.gerar_script_vm("H4sIAAAAAAAAA+3BMQEAAADCoPVPbQwfoAAAAAAAAAAAAAAAAAAAAIC3AYbSVKsAKAAA",
                                    [{"id": "T1", "pedido": "teste"}])
        self.assertIn("--max-num-seqs", codigo)
        self.assertIn("TBE_RUNTIME_ADDR", codigo)
        self.assertIn("autodesalocar_vm_colab", codigo)


class D033EstadoTipadoEParserTotal(CasoComRaiz):
    """D-033: dataclass congelada, parser total tratando null e trava bloqueada com vmAtiva."""

    def test_parser_total_null_e_bloqueio_trava(self):
        esq = _esquema()
        self.assertIsNone(esq.ler_epoca_opcional(None))
        self.assertIsNone(esq.ler_epoca_opcional(""))
        self.assertIsNotNone(esq.ler_epoca_opcional(1700000000))
        self.assertIsNotNone(esq.ler_epoca_opcional("2026-12-14T10:00:00-03:00"))

        st = esq.EstadoExecucao(
            vm_ativa=True, trava_ativa=True, manifesto_ok=False, erro_fatal=False,
            tarefas_esperadas=1, tarefas_ok=0, vram_placa_gb=22, vram_min_gb=22,
            restante_unidades=10, timeout_total_s=60, cabe_s=60, status="parcial",
        )
        with self.assertRaises(Exception):
            esq.exigir_pode_liberar_trava(st)


class D034LeanOraculoParcialHonesto(CasoComRaiz):
    """D-034: ContratoPrincipio.lean do AGENTES aprova parcial com VM fechada e barra parcial com VM ativa."""

    def setUp(self):
        super().setUp()
        cfg = json.loads((RAIZ_REAL / "cli/conteiner/config.json").read_text(encoding="utf-8"))
        self.r.escrever_json("cli/conteiner/config.json", cfg)
        src = RAIZ_REAL / "cli/conteiner/estado/lean_auditoria/ContratoPrincipio.lean"
        self.contrato = self.r.ok / "ContratoPrincipio.lean"
        self.contrato.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")

    def test_parcial_com_vm_fechada_passa_e_com_vm_ativa_falha(self):
        lv = _lean()
        r_val = lv.validar_principio(self.r.raiz, self.r.ok, self.contrato)
        self.assertEqual(r_val["status"], "ok", r_val)
        manifesto = self.r.ok / "principio_lean.json"

        parcial_limpo = self.r.ok / "parcial_ok.json"
        parcial_limpo.write_text(json.dumps({
            "vmAtiva": False, "travaAtiva": False, "manifestoOk": True, "erroFatal": False,
            "tarefasEsperadas": 4, "tarefasOk": 2, "vramPlacaGb": 22, "vramMinGb": 22,
            "restanteUnidades": 10, "timeoutTotalS": 60, "cabeS": 60, "status": "parcial",
        }), encoding="utf-8")
        self.assertEqual(lv.verificar_conclusao(self.r.raiz, self.r.ok, manifesto, [parcial_limpo])["status"], "ok")

        parcial_sujo = self.r.ok / "parcial_vm_ativa.json"
        parcial_sujo.write_text(json.dumps({
            "vmAtiva": True, "travaAtiva": False, "manifestoOk": True, "erroFatal": False,
            "tarefasEsperadas": 4, "tarefasOk": 2, "vramPlacaGb": 22, "vramMinGb": 22,
            "restanteUnidades": 10, "timeoutTotalS": 60, "cabeS": 60, "status": "parcial",
        }), encoding="utf-8")
        self.assertEqual(lv.verificar_conclusao(self.r.raiz, self.r.ok, manifesto, [parcial_sujo])["status"], "erro")


if __name__ == "__main__":
    unittest.main()
