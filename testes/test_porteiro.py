"""Testes do porteiro da API (MANUTENCAO 1, D-013): escritos antes dele.

O bot de ficha com "api" não tem internet nem chave. Ele só alcança o porteiro, numa rede interna do Docker
criada para o chamado. O porteiro:
- só aceita o modelo da ficha e só os caminhos de gerar e contar fichas;
- põe a chave verdadeira (que só ele tem) e repassa ao Google;
- conta as fichas de cada resposta, calcula o custo em reais e barra quando passa do teto do chamado;
- o portão recusa o chamado antes de abrir quando o gasto do AGENTES já chegou ao teto total.
No fim, porteiro, rede e bot são apagados e o custo vai para o registro.

Rodam contra o Docker e a API reais. Gasto: frações de centavo (modelo mais barato, respostas de 5 fichas).
"""
import hashlib
import json
import os
import unittest
from pathlib import Path

from apoio import RAIZ_REAL
from test_conteiner import Caso, IMAGEM_TESTE, docker

MODELO = "gemini-3.5-flash-lite"
URL = "http://generativelanguage.googleapis.com.porteiro/v1beta"


def chave_real():
    for l in (RAIZ_REAL / ".env").read_text(encoding="utf-8").splitlines():
        if l.startswith("GEMINI_API_KEY_AGENTES="):
            return l.split("=", 1)[1].strip()
    raise AssertionError("sem GEMINI_API_KEY_AGENTES na .env")


def post(caminho, corpo, marca):
    """Linha de shell (busybox) que faz um POST ao porteiro e imprime MARCA=ok ou MARCA=recusado."""
    dados = json.dumps(corpo).replace("'", "")
    return (f"wget -q -O- --header 'Content-Type: application/json' --post-data '{dados}' '{URL}/{caminho}' "
            f">/tmp/{marca} 2>&1 && echo {marca}=ok || echo {marca}=recusado")


GERAR = {"contents": [{"parts": [{"text": "Responda só: ok"}]}], "generationConfig": {"maxOutputTokens": 5}}
CONTAR = {"contents": [{"parts": [{"text": "uma frase curta"}]}]}
# A API de interações, que o Hermes usa nos modelos novos: só o modelo da ficha, sem guardar nada no Google, sem agente.
INTERACAO = {"model": MODELO, "input": "Responda só: ok", "store": False, "generation_config": {"max_output_tokens": 5}}

SONDA = " ; ".join([
    post(f"models/{MODELO}:countTokens", CONTAR, "CONTAR"),
    post(f"models/{MODELO}:generateContent", GERAR, "GERAR"),
    post("models/gemini-4-hydrogen:generateContent", GERAR, "OUTRO_MODELO"),
    post("files", CONTAR, "OUTRO_CAMINHO"),
    post("interactions", INTERACAO, "INTERACAO"),
    post("interactions", dict(INTERACAO, model="gemini-4-hydrogen"), "INTERACAO_OUTRO_MODELO"),
    post("interactions", dict(INTERACAO, store=True), "INTERACAO_GUARDADA"),
    post("interactions", dict(INTERACAO, agent="antigravity-preview-09-2026"), "INTERACAO_AGENTE"),
    "wget -q -T 3 -O- http://example.com >/dev/null 2>&1 && echo INTERNET=sim || echo INTERNET=nao",
    'H=$(cat /entrada/pedido.txt); env | cut -d= -f2- | while read -r v; do printf %s "$v" | sha256sum; done '
    '| grep -q "^$H " && echo CHAVE_NO_BOT=sim || echo CHAVE_NO_BOT=nao',
    '[ -n "$(cat /entrada/pedido.txt)" ] && echo HASH_RECEBIDO',
    "grep -c totalTokens /tmp/CONTAR || true",
])


def ficha_api(**extra):
    f = {"imagem": IMAGEM_TESTE, "comando": ["sh", "-c", SONDA],
         "api": {"modelo": MODELO, "chave": "GEMINI_API_KEY_AGENTES"}}
    f.update(extra)
    return f


def config_com_api(**troca):
    cfg = json.loads((RAIZ_REAL / "cli/conteiner/config.json").read_text(encoding="utf-8"))
    cfg["api"].update(troca)
    return cfg


class CasoApi(Caso):
    bot_cfg = ficha_api()

    def setUp(self):
        super().setUp()
        self.chave = chave_real()
        (self.r.raiz / ".env").write_text(f"GEMINI_API_KEY_AGENTES={self.chave}\n", encoding="utf-8")
        self.hash_chave = hashlib.sha256(self.chave.encode()).hexdigest()  # o bot procura a chave pelo hash

    def assertSemRastroApi(self):
        self.assertSemRastro()
        redes = docker("network", "ls", "--filter", "label=agentes=1", "--format", "{{.Name}}").stdout.split()
        self.assertEqual(redes, [], "sobrou rede do chamado")


class T1Ficha(CasoApi):
    def test_api_com_rede_aberta_recusada(self):
        self.r.bot(ficha_api(rede=True))
        r = self.rodar()
        self.assertEqual(r["status"], "erro")
        self.assertIn("rede", r["resumo"].lower())

    def test_modelo_sem_preco_recusado(self):
        self.r.bot(ficha_api(api={"modelo": "gemini-modelo-sem-preco", "chave": "GEMINI_API_KEY_AGENTES"}))
        r = self.rodar()
        self.assertEqual(r["status"], "erro")
        self.assertIn("preço", r["resumo"].lower())

    def test_teto_total_atingido_recusa_antes_de_abrir(self):
        teto = json.loads((RAIZ_REAL / "cli/conteiner/config.json").read_text(encoding="utf-8"))["api"]["teto_total_brl"]
        reg = self.r.raiz / "cli/registro.jsonl"
        reg.parent.mkdir(parents=True, exist_ok=True)
        reg.write_text(json.dumps({"ambiente": "conteiner", "bot": "x", "projeto": "p", "status": "ok",
                                   "custo_brl": teto}) + "\n", encoding="utf-8")
        r = self.rodar()
        self.assertEqual(r["status"], "erro")
        self.assertIn("teto", r["resumo"].lower())
        self.assertIsNone(self.r.registro()[-1].get("custo_brl"))
        self.assertSemRastroApi()


class T2PorteiroReal(CasoApi):
    def test_porteiro_guarda_a_chave_filtra_e_conta(self):
        r = self.rodar(pedido=self.hash_chave, tempo_max_s=120)
        s = r["resumo"] + "\n" + (self.r.raiz / "cli/conteiner/estado/resposta-b-teste.md").read_text(encoding="utf-8")
        for marca in ("CONTAR=ok", "GERAR=ok", "OUTRO_MODELO=recusado", "OUTRO_CAMINHO=recusado", "INTERACAO=ok",
                      "INTERACAO_OUTRO_MODELO=recusado", "INTERACAO_GUARDADA=recusado", "INTERACAO_AGENTE=recusado",
                      "INTERNET=nao", "CHAVE_NO_BOT=nao", "HASH_RECEBIDO"):
            self.assertIn(marca, s)
        self.assertNotIn(self.chave, s)
        # auditoria vê o que foi barrado: no fim da resposta completa e no registro; o chamado não vira "parcial"
        self.assertIn("O porteiro barrou:", s)
        self.assertIn("gemini-4-hydrogen", s.split("O porteiro barrou:")[1])
        self.assertIn("/v1beta/files", s.split("O porteiro barrou:")[1])
        self.assertIn("porteiro barrou", self.r.registro()[-1]["observacao"])
        self.assertEqual(r["status"], "ok", r)
        l = self.r.registro()[-1]
        self.assertGreater(l["tokens_entrada"], 0)
        self.assertGreater(l["tokens_saida"], 0)
        self.assertGreater(l["custo_brl"], 0)
        self.assertLess(l["custo_brl"], 0.05)
        self.assertEqual(l["modelo"], MODELO)
        self.assertNotIn(self.chave, self.r.registro_bruto())
        self.assertSemRastroApi()


class T3TetoDoChamado(CasoApi):
    troca = {"api": config_com_api(teto_por_chamado_brl=0.0000001)["api"]}
    bot_cfg = ficha_api(comando=["sh", "-c", " ; ".join([
        post(f"models/{MODELO}:generateContent", GERAR, "PRIMEIRA"),
        post(f"models/{MODELO}:generateContent", GERAR, "SEGUNDA"),
    ])])

    def test_passou_do_teto_o_porteiro_barra(self):
        r = self.rodar(tempo_max_s=120)
        s = (self.r.raiz / "cli/conteiner/estado/resposta-b-teste.md").read_text(encoding="utf-8")
        self.assertIn("PRIMEIRA=ok", s)
        self.assertIn("SEGUNDA=recusado", s)
        self.assertTrue(any("teto" in p.lower() for p in r["perguntas"]), r)
        self.assertSemRastroApi()


class T4PorteiroGravaEmFluxoEQueda(unittest.TestCase):
    """MANUTENCAO 1: o timeout HTTP acompanha o chamado (não corta em 300 s) e a contagem em fluxo (SSE)
    é gravada a cada bloco, mesmo se o contêiner do bot cair (BrokenPipeError) no meio da resposta."""

    def test_timeout_http_configuravel_e_grava_sse_antes_do_fim(self):
        import importlib.util
        import io
        import tempfile
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            uso_arq = Path(tmp) / "uso.json"
            amb = {
                "PORTEIRO_CHAVE": "chave-falsa",
                "PORTEIRO_MODELO": MODELO,
                "PORTEIRO_PRECO_ENTRADA_USD_M": "1.5",
                "PORTEIRO_PRECO_SAIDA_USD_M": "7.5",
                "PORTEIRO_CAMBIO": "6.5",
                "PORTEIRO_TETO_BRL": "10.0",
                "PORTEIRO_TIMEOUT_S": "960",
            }
            with mock.patch.dict(os.environ, amb, clear=False):
                spec = importlib.util.spec_from_file_location("porteiro_t4", RAIZ_REAL / "cli/conteiner/porteiro.py")
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                mod.USO = str(uso_arq)
                self.assertGreaterEqual(getattr(mod, "TIMEOUT_HTTP", 0), 960,
                                        "porteiro não respeitou PORTEIRO_TIMEOUT_S (cortaria chamadas longas em 300 s)")

                # Simula resposta SSE do Google com usageMetadata no 1º bloco e queda do cliente no 2º bloco.
                blocos = [
                    b'data: {"usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 200, "thoughtsTokenCount": 300}}\n\n',
                    b'data: {"candidates": [{"content": {"parts": [{"text": "continua"}]}}]}\n\n',
                ]

                class RespFalsa:
                    status = 200

                    def getheader(self, k, d=None):
                        return "text/event-stream"

                    def read1(self, n):
                        return blocos.pop(0) if blocos else b""

                class WFileQueCai:
                    def __init__(self):
                        self.escritas = 0

                    def write(self, b):
                        self.escritas += 1
                        if self.escritas >= 2:
                            raise BrokenPipeError("bot encerrado por timeout")

                    def flush(self):
                        pass

                h = mod.Porteiro.__new__(mod.Porteiro)
                h.path = f"/v1beta/models/{MODELO}:streamGenerateContent?alt=sse"
                h.headers = {"Content-Type": "application/json"}
                h.wfile = WFileQueCai()
                h.send_response = lambda *a: None
                h.send_header = lambda *a: None
                h.end_headers = lambda *a: None

                with mock.patch("http.client.HTTPSConnection") as mcon:
                    inst = mcon.return_value
                    inst.getresponse.return_value = RespFalsa()
                    h.repassar(b'{"contents":[]}')
                    self.assertEqual(mcon.call_args.kwargs.get("timeout"), 960)

                gravado = json.loads(uso_arq.read_text(encoding="utf-8"))
                self.assertEqual(gravado["tokens_entrada"], 1000)
                self.assertEqual(gravado["tokens_saida"], 500)
                self.assertGreater(gravado["custo_brl"], 0, "perdeu o custo quando o contêiner caiu no meio do fluxo")


if __name__ == "__main__":
    unittest.main()
