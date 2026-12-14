"""Porteiro da API Gemini (MANUTENCAO 1, D-013). Roda num contêiner próprio, ao lado do bot, durante um chamado.

O bot fica numa rede interna sem internet; o único endereço que ele alcança é este porteiro, que atende
pelo nome generativelanguage.googleapis.com. O porteiro:
- aceita só o modelo da ficha e só os caminhos de gerar e contar fichas;
- tira qualquer chave que o bot mande e põe a verdadeira, que só ele tem;
- conta as fichas de cada resposta (entrada; saída com o raciocínio) e calcula o custo em reais;
- recusa (403) quando o custo do chamado já chegou ao teto;
- grava o total em /uso/uso.json a cada resposta, para o portão ler no fim.
Só biblioteca padrão do Python.
"""
import hashlib
import http.client
import json
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qsl, urlencode, urlsplit

GOOGLE = "generativelanguage.googleapis.com"
CHAVE = os.environ.get("PORTEIRO_CHAVE", "")
MODELO = os.environ.get("PORTEIRO_MODELO", "")
PRECO_ENTRADA = float(os.environ.get("PORTEIRO_PRECO_ENTRADA_USD_M") or 0.0)
PRECO_SAIDA = float(os.environ.get("PORTEIRO_PRECO_SAIDA_USD_M") or 0.0)
CAMBIO = float(os.environ.get("PORTEIRO_CAMBIO") or 6.5)
TETO = float(os.environ.get("PORTEIRO_TETO_BRL") or 5.0)
TIMEOUT_HTTP = max(60, int(os.environ.get("PORTEIRO_TIMEOUT_S") or 600))
USO = os.environ.get("PORTEIRO_USO") or "/uso/uso.json"
SAIDA_MON = os.environ.get("PORTEIRO_SAIDA") or ""
EXIGIR_HASH = os.environ.get("PORTEIRO_EXIGIR_HASH", "1") == "1"
CAMINHOS = re.compile(r"^/v1beta/models/" + re.escape(MODELO) + r"(:(generateContent|streamGenerateContent|countTokens))?$")
INTERACOES = "/v1beta/interactions"  # API de interações: o modelo vem no corpo, que é conferido

trava = threading.Lock()
total = {"requisicoes": 0, "recusadas": 0, "tokens_entrada": 0, "tokens_saida": 0, "custo_brl": 0.0, "teto_atingido": False,
         "barrados": [], "sondagens_runtime_ignoradas": 0, "curto_circuito_pos_manifesto": False}


def _recarregar_env():
    global CHAVE, MODELO, PRECO_ENTRADA, PRECO_SAIDA, CAMBIO, TETO, TIMEOUT_HTTP, USO, SAIDA_MON, EXIGIR_HASH, CAMINHOS
    CHAVE = os.environ.get("PORTEIRO_CHAVE", CHAVE)
    MODELO = os.environ.get("PORTEIRO_MODELO", MODELO)
    PRECO_ENTRADA = float(os.environ.get("PORTEIRO_PRECO_ENTRADA_USD_M") or PRECO_ENTRADA or 0.0)
    PRECO_SAIDA = float(os.environ.get("PORTEIRO_PRECO_SAIDA_USD_M") or PRECO_SAIDA or 0.0)
    CAMBIO = float(os.environ.get("PORTEIRO_CAMBIO") or CAMBIO or 6.5)
    TETO = float(os.environ.get("PORTEIRO_TETO_BRL") or TETO or 5.0)
    TIMEOUT_HTTP = max(60, int(os.environ.get("PORTEIRO_TIMEOUT_S") or TIMEOUT_HTTP or 600))
    USO = os.environ.get("PORTEIRO_USO") or USO or "/uso/uso.json"
    SAIDA_MON = os.environ.get("PORTEIRO_SAIDA", SAIDA_MON)
    EXIGIR_HASH = os.environ.get("PORTEIRO_EXIGIR_HASH", "1" if EXIGIR_HASH else "0") == "1"
    CAMINHOS = re.compile(r"^/v1beta/models/" + re.escape(MODELO) + r"(:(generateContent|streamGenerateContent|countTokens))?$")


def _manifesto_pronto():
    if not SAIDA_MON:
        return False
    base = Path(SAIDA_MON)
    man = base / "MANIFESTO.json"
    if not man.is_file():
        return False
    try:
        itens = json.loads(man.read_text(encoding="utf-8")).get("arquivos")
        if not isinstance(itens, list) or not itens:
            return False
        for it in itens:
            cam = str(it.get("caminho") or "")
            if not cam.startswith("/saida/") or ".." in cam:
                return False
            rel = PurePosixPath(cam[len("/saida/"):])
            arq = base.joinpath(*rel.parts)
            if not arq.is_file() or arq.stat().st_size <= 0:
                return False
            if EXIGIR_HASH:
                if not it.get("sha256"):
                    return False
                h = hashlib.sha256(arq.read_bytes()).hexdigest()
                if h != it.get("sha256"):
                    return False
        return True
    except Exception:
        return False


def criar_servidor_teste(host="127.0.0.1", porta=0):
    _recarregar_env()
    gravar()
    return ThreadingHTTPServer((host, porta), Porteiro)


def gravar():
    with open(USO + ".tmp", "w", encoding="utf-8") as f:
        json.dump(total, f)
    os.replace(USO + ".tmp", USO)


def uso_de(evento):
    """O uso que um evento ou resposta traz: usageMetadata (generateContent) ou usage (interações)."""
    if not isinstance(evento, dict):
        return None
    inter = evento.get("interaction") if isinstance(evento.get("interaction"), dict) else {}
    return evento.get("usageMetadata") or evento.get("usage") or inter.get("usage")


def interacao_recusada(corpo):
    """Motivo para recusar um pedido à API de interações, ou None se ele pode passar."""
    try:
        pedido = json.loads(corpo or b"")
    except Exception:
        return "corpo de interação ilegível"
    if not isinstance(pedido, dict):
        return "corpo de interação ilegível"
    if "agent" in pedido:
        return "interação com agente não é liberada"
    if str(pedido.get("model", "")).removeprefix("models/") != MODELO:
        return f"modelo não liberado na interação: {str(pedido.get('model'))[:80]}"
    if pedido.get("store") is not False:
        return "interação tem de ir com store=false (nada guardado no Google)"
    if pedido.get("previous_interaction_id"):
        return "interação encadeada não é liberada"
    return None


def contar(uso):
    """Fichas de uma resposta. A saída inclui o raciocínio, cobrado como saída."""
    if not isinstance(uso, dict):
        return 0, 0
    if "total_input_tokens" in uso or "total_output_tokens" in uso:  # API de interações
        entrada = int(uso.get("total_input_tokens") or 0) + int(uso.get("total_tool_use_tokens") or 0)
        saida = int(uso.get("total_output_tokens") or 0) + int(uso.get("total_thought_tokens") or 0)
        return entrada, saida
    entrada = int(uso.get("promptTokenCount") or 0) + int(uso.get("toolUsePromptTokenCount") or 0)
    saida = int(uso.get("candidatesTokenCount") or 0) + int(uso.get("thoughtsTokenCount") or 0)
    return entrada, saida


class Porteiro(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def recusar(self, codigo, motivo):
        with trava:
            total["recusadas"] += 1
            if len(total["barrados"]) < 10 and motivo not in total["barrados"]:
                total["barrados"].append(motivo[:200])
            gravar()
        corpo = json.dumps({"error": {"code": codigo, "status": "PERMISSION_DENIED", "message": f"AGENTES: {motivo}"}}).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def do_GET(self):
        self.repassar(None)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        self.repassar(self.rfile.read(n) if n else b"")

    def _responder_json(self, codigo, payload):
        corpo = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def _curto_circuito(self, caminho):
        msg = "MANIFESTO.json verificado em /saida. Encerramento determinístico pelo porteiro."
        with trava:
            total["curto_circuito_pos_manifesto"] = True
            gravar()
        if caminho == INTERACOES:
            return self._responder_json(200, {
                "interaction": {"id": "porteiro-stop", "status": "completed", "outputs": [{"type": "text", "text": msg}]}
            })
        payload = {"candidates": [{"content": {"role": "model", "parts": [{"text": msg}]}, "finishReason": "STOP"}]}
        if caminho.endswith(":streamGenerateContent"):
            linha = b"data: " + json.dumps(payload, ensure_ascii=False).encode("utf-8") + b"\n\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(linha)))
            self.end_headers()
            self.wfile.write(linha)
            return
        return self._responder_json(200, payload)

    def repassar(self, corpo):
        partes = urlsplit(self.path)
        if corpo is None and partes.path in ("/v1beta/models", f"/v1beta/models/{MODELO}"):
            info = {"name": f"models/{MODELO}", "displayName": MODELO, "inputTokenLimit": 1000000, "outputTokenLimit": 65535}
            return self._responder_json(200, info if partes.path.endswith(MODELO) else {"models": [info]})
        if partes.path == "/v1beta/api/show":
            with trava:
                total["sondagens_runtime_ignoradas"] = total.get("sondagens_runtime_ignoradas", 0) + 1
                gravar()
            return self._responder_json(404, {"error": {"code": 404, "message": "not found"}})
        if partes.path == INTERACOES and corpo is not None:
            motivo = interacao_recusada(corpo)
            if motivo:
                return self.recusar(403, motivo)
        elif not CAMINHOS.match(partes.path):
            return self.recusar(403, f"caminho ou modelo não liberado: {partes.path}")
        if corpo is not None and not partes.path.endswith(":countTokens") and _manifesto_pronto():
            return self._curto_circuito(partes.path)
        with trava:
            estourou = total["custo_brl"] >= TETO
            if estourou:
                total["teto_atingido"] = True
        if estourou:  # fora da trava: recusar() também a pega
            return self.recusar(403, f"teto do chamado atingido (R$ {TETO:.4f})")
        consulta = urlencode([(k, v) for k, v in parse_qsl(partes.query) if k.lower() != "key"])
        destino = partes.path + ("?" + consulta if consulta else "")
        cab = {"x-goog-api-key": CHAVE, "Content-Type": self.headers.get("Content-Type", "application/json"),
               "Accept-Encoding": "identity"}
        eh_contagem = partes.path.endswith(":countTokens")
        ja_e = ja_s = 0
        requisicao_contada = False

        def atualizar_parcial(uso_atual):
            nonlocal ja_e, ja_s, requisicao_contada
            if eh_contagem:
                return
            e, s = contar(uso_atual)
            de, ds = max(0, e - ja_e), max(0, s - ja_s)
            if not requisicao_contada or de or ds:
                with trava:
                    if not requisicao_contada:
                        total["requisicoes"] += 1
                        requisicao_contada = True
                    total["tokens_entrada"] += de
                    total["tokens_saida"] += ds
                    ja_e += de
                    ja_s += ds
                    total["custo_brl"] = round(
                        (total["tokens_entrada"] * PRECO_ENTRADA + total["tokens_saida"] * PRECO_SAIDA)
                        / 1_000_000 * CAMBIO, 6)
                    gravar()

        con = http.client.HTTPSConnection(GOOGLE, timeout=TIMEOUT_HTTP)
        ultimo_uso = None
        resto = b""
        inteiro = bytearray()  # a resposta sem fluxo vem em várias linhas: guardada inteira (até 20 MB) para contar
        try:
            con.request("POST" if corpo is not None else "GET", destino, body=corpo, headers=cab)
            resp = con.getresponse()
            self.send_response(resp.status)
            self.send_header("Content-Type", resp.getheader("Content-Type", "application/json"))
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            while True:
                bloco = resp.read1(65536) if hasattr(resp, "read1") else resp.read(65536)
                if not bloco:
                    break
                resto += bloco
                if len(inteiro) < 20_000_000:
                    inteiro += bloco
                # Respostas em fluxo (SSE): grava usageMetadata imediatamente a cada bloco, antes de escrever ao bot.
                *linhas, resto_linha = resto.split(b"\n")
                resto = resto_linha
                for l in linhas:
                    if l.startswith(b"data:"):
                        try:
                            novo = uso_de(json.loads(l[5:]))
                            if novo:
                                ultimo_uso = novo
                                atualizar_parcial(ultimo_uso)
                        except Exception:
                            pass
                self.wfile.write(b"%x\r\n%s\r\n" % (len(bloco), bloco))
                self.wfile.flush()
            self.wfile.write(b"0\r\n\r\n")
        except (OSError, http.client.HTTPException) as exc:
            with trava:
                aviso = f"conexão interrompida durante o chamado ({type(exc).__name__})"
                if len(total["barrados"]) < 10 and aviso not in total["barrados"]:
                    total["barrados"].append(aviso)
                gravar()
        finally:
            try:
                con.close()
            except Exception:
                pass
            if resto.startswith(b"data:"):
                try:
                    ultimo_uso = uso_de(json.loads(resto[5:])) or ultimo_uso
                except Exception:
                    pass
            if ultimo_uso is None and inteiro:
                try:  # resposta inteira (sem fluxo)
                    ultimo_uso = uso_de(json.loads(bytes(inteiro)))
                except Exception:
                    pass
            atualizar_parcial(ultimo_uso)


if __name__ == "__main__":
    gravar()
    srv = ThreadingHTTPServer(("0.0.0.0", 80), Porteiro)
    print("porteiro pronto", flush=True)
    srv.serve_forever()
