"""Portão do Colab (SPEC §13.3): a única porta para o `colab`."""
import argparse
import base64
import hashlib
import http.client
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path, PurePosixPath

import importlib.util as _imp_util
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import comum  # noqa: E402
from comum import Recusado  # noqa: E402
_esq_spec = _imp_util.spec_from_file_location("esquema_estado", Path(__file__).resolve().with_name("esquema_estado.py"))
esquema_estado = _imp_util.module_from_spec(_esq_spec)
_esq_spec.loader.exec_module(esquema_estado)

SUBCOMANDOS_LIBERADOS = {"new", "exec", "download", "stop", "sessions", "status", "usage", "version", "whoami"}
GPUS = {"T4", "L4", "G4", "H100", "A100"}
TPUS = {"v5e1", "v6e1"}
PREFIXO_SESSAO = "ag-"
PASTA_SAIDA = "/content/saida"
MANIFESTO = PASTA_SAIDA + "/MANIFESTO.json"
FOLGA_TRAVA_S = 600
RAIZ_PADRAO = Path(__file__).resolve().parent.parent.parent
MCP_URL = "https://colaboratory.googleapis.com/mcp"
OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"


def _ler_env_local(raiz):
    arq = Path(raiz) / ".env"
    if not arq.is_file():
        return {}
    dados = {}
    for linha in arq.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        k, v = linha.split("=", 1)
        dados[k.strip()] = v.strip().strip('"').strip("'")
    return dados


def _arquivo_adc():
    if os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"):
        return Path(os.environ["GOOGLE_APPLICATION_CREDENTIALS"])
    appdata = os.environ.get("APPDATA")
    if appdata:
        p = Path(appdata) / "gcloud/application_default_credentials.json"
        if p.is_file():
            return p
    return Path.home() / ".config/gcloud/application_default_credentials.json"


def _abrir_url(req, timeout):
    return urllib.request.build_opener(urllib.request.ProxyHandler()).open(req, timeout=timeout)


def _obter_token_adc(raiz, timeout=30):
    arq = _arquivo_adc()
    if not arq.is_file():
        raise RuntimeError(f"credenciais ADC não encontradas em {arq}")
    adc = json.loads(arq.read_text(encoding="utf-8"))
    corpo = urllib.parse.urlencode({
        "client_id": adc["client_id"],
        "client_secret": adc["client_secret"],
        "refresh_token": adc["refresh_token"],
        "grant_type": "refresh_token",
    }).encode("utf-8")
    req = urllib.request.Request(OAUTH_TOKEN_URL, data=corpo, method="POST")
    with _abrir_url(req, timeout=timeout) as resp:
        tok = json.loads(resp.read().decode("utf-8"))["access_token"]
    quota = (os.environ.get("GOOGLE_CLOUD_QUOTA_PROJECT")
             or _ler_env_local(raiz).get("GOOGLE_CLOUD_QUOTA_PROJECT")
             or adc.get("quota_project_id"))
    return tok, quota


def espec_runtime(gpu=None, tpu=None, high_mem=False):
    shape = "SHAPE_HIGHMEM" if high_mem else "SHAPE_STANDARD"
    if gpu:
        return {"variant": "VARIANT_GPU", "accelerator": str(gpu), "shape": shape}
    if tpu:
        return {"variant": "VARIANT_TPU", "accelerator": str(tpu).upper(), "shape": shape}
    return {"variant": "VARIANT_CPU", "accelerator": "NONE", "shape": shape}


def _extrair_json_mcp(texto):
    texto = (texto or "").strip()
    msg = None
    if texto.startswith("{"):
        msg = json.loads(texto)
    else:
        for linha in texto.splitlines():
            linha = linha.strip()
            if linha.startswith("data:"):
                trecho = linha[5:].strip()
                if trecho.startswith("{"):
                    cand = json.loads(trecho)
                    if "result" in cand or "error" in cand:
                        msg = cand
    if not isinstance(msg, dict):
        raise RuntimeError(f"resposta MCP ilegível: {texto[:240]}")
    if "error" in msg:
        err = msg["error"] if isinstance(msg["error"], dict) else {"message": str(msg["error"])}
        raise RuntimeError(f"MCP {err.get('code')}: {err.get('message')}")
    res = msg.get("result") or {}
    if res.get("isError"):
        partes = [str(x.get("text") or "") for x in (res.get("content") or []) if isinstance(x, dict)]
        raise RuntimeError(" ".join(partes).strip() or "erro retornado pela ferramenta MCP")
    if isinstance(res.get("structuredContent"), dict):
        return res["structuredContent"]
    for item in (res.get("content") or []):
        if isinstance(item, dict) and item.get("text"):
            t = str(item["text"]).strip()
            return json.loads(t) if t.startswith("{") else {"texto": t}
    return {}


def _mcp_chamar(raiz, ferramenta, argumentos=None, timeout=120):
    tok, quota = _obter_token_adc(raiz, timeout=min(30, max(3, int(timeout))))
    cabecalhos = {
        "Authorization": f"Bearer {tok}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if quota:
        cabecalhos["X-Goog-User-Project"] = quota
    pacote = json.dumps({
        "jsonrpc": "2.0",
        "id": uuid.uuid4().hex[:8],
        "method": "tools/call",
        "params": {"name": ferramenta, "arguments": argumentos or {}},
    }).encode("utf-8")
    req = urllib.request.Request(MCP_URL, data=pacote, headers=cabecalhos, method="POST")
    try:
        with _abrir_url(req, timeout=timeout) as resp:
            bruto = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        detalhe = e.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"HTTP {e.code} em {ferramenta}: {detalhe}") from e
    return _extrair_json_mcp(bruto)


def mcp_especs_elegiveis(raiz, timeout=30):
    d = _mcp_chamar(raiz, "list_runtime_specs", {}, timeout=timeout)
    return [s["key"] for s in (d.get("runtimeSpecs") or []) if s.get("eligible") and isinstance(s.get("key"), dict)]


def mcp_listar_runtimes(raiz, timeout=30):
    d = _mcp_chamar(raiz, "list_runtimes", {}, timeout=timeout)
    return list(d.get("runtimes") or [])


def mcp_deletar_runtime(raiz, nome, timeout=120):
    rid = str(nome).removeprefix("runtimes/")
    return _mcp_chamar(raiz, "delete_runtime", {"name": f"runtimes/{rid}", "allowMissing": True}, timeout=timeout)


def mcp_criar_runtime(raiz, nome, gpu=None, tpu=None, high_mem=False, timeout_s=300):
    espec = espec_runtime(gpu=gpu, tpu=tpu, high_mem=high_mem)
    req_id = str(uuid.uuid4())
    prazo = time.monotonic() + max(5, int(timeout_s))
    while True:
        restante = prazo - time.monotonic()
        if restante <= 0:
            raise subprocess.TimeoutExpired("create_runtime", timeout_s)
        try:
            return _mcp_chamar(
                raiz,
                "create_runtime",
                {"requestId": req_id, "runtimeId": nome, "runtime": {"runtimeSpec": espec}},
                timeout=min(620, max(5, int(restante))),
            )
        except (TimeoutError, socket.timeout, http.client.HTTPException):
            if time.monotonic() >= prazo:
                raise subprocess.TimeoutExpired("create_runtime", timeout_s)
            time.sleep(2)
        except urllib.error.URLError as e:
            if "timed out" in str(e).lower():
                if time.monotonic() >= prazo:
                    raise subprocess.TimeoutExpired("create_runtime", timeout_s)
                continue
            raise Recusado(f"o Colab não entregou a máquina: {str(e)[:200]}") from e
        except RuntimeError as e:
            msg = str(e)
            if any(k in msg for k in ("DEADLINE_EXCEEDED", "UNAVAILABLE")) and time.monotonic() + 2 < prazo:
                time.sleep(2)
                continue
            if "RESOURCE_EXHAUSTED" in msg and time.monotonic() + 5 < prazo:
                time.sleep(5)
                continue
            raise Recusado(f"o Colab não entregou a máquina: {msg[:200]}") from e


def mcp_executar_codigo(raiz, nome, codigo, prazo_total_s, assincrono=False, pasta_checkpoint=None):
    sessao = f"runtimes/{nome}/sessions/principal"
    prazo = time.monotonic() + max(1, int(prazo_total_s))
    if not assincrono:
        exec_id = str(uuid.uuid4())
        while True:
            restante = prazo - time.monotonic()
            if restante <= 0:
                raise subprocess.TimeoutExpired("execute_code", prazo_total_s)
            try:
                res = _mcp_chamar(
                    raiz,
                    "execute_code",
                    {"session": sessao, "executionId": exec_id, "code": codigo},
                    timeout=min(620, max(2, int(restante) + 1)),
                )
                stdout = str(res.get("stdout") or "")
                stderr = str(res.get("stderr") or "")
                err = res.get("executionError")
                if isinstance(err, dict) and (err.get("name") or err.get("value") or err.get("traceback")):
                    ename = str(err.get("name") or "")
                    evalor = str(err.get("value") or "").strip()
                    if ename == "SystemExit" and evalor in ("", "0", "None"):
                        return 0, stdout, stderr
                    tb = "\n".join(str(x) for x in (err.get("traceback") or []))
                    detalhe = tb or f"{ename}: {evalor}"
                    return 1, stdout, (stderr + "\n" + detalhe).strip()
                return 0, stdout, stderr
            except (TimeoutError, socket.timeout, http.client.HTTPException, OSError):
                if time.monotonic() >= prazo:
                    raise subprocess.TimeoutExpired("execute_code", prazo_total_s)
                time.sleep(2)
            except urllib.error.URLError as e:
                if "timed out" in str(e).lower():
                    if time.monotonic() >= prazo:
                        raise subprocess.TimeoutExpired("execute_code", prazo_total_s)
                    continue
                return 1, "", f"erro de rede em execute_code: {e}"
            except RuntimeError as e:
                msg = str(e)
                if any(k in msg for k in ("DEADLINE_EXCEEDED", "UNAVAILABLE")):
                    if time.monotonic() >= prazo:
                        raise subprocess.TimeoutExpired("execute_code", prazo_total_s)
                    time.sleep(1)
                    continue
                return 1, "", msg

    # Modo assíncrono (D-033): dispara worker em background (< 3 s) e faz polling curto a cada 20 s
    b64_cod = base64.b64encode(codigo.encode("utf-8")).decode("ascii")
    lancador = (
        "import base64, os, pathlib, subprocess, sys, time\n"
        "p = pathlib.Path('/tmp/_agentes_worker.py')\n"
        f"p.write_bytes(base64.b64decode({b64_cod!r}))\n"
        "pathlib.Path('/content/saida').mkdir(parents=True, exist_ok=True)\n"
        "pathlib.Path('/content/saida/host_vivo.stamp').write_text(str(int(time.time())), encoding='utf-8')\n"
        "lf = open('/content/saida/boot.log', 'a', encoding='utf-8')\n"
        "proc = subprocess.Popen([sys.executable, str(p)], stdout=lf, stderr=subprocess.STDOUT, "
        "env=os.environ.copy(), start_new_session=True)\n"
        "print(f'DISPARADO pid={proc.pid}', flush=True)\n"
    )
    res_disp = _mcp_chamar(raiz, "execute_code", {"session": sessao, "executionId": str(uuid.uuid4()), "code": lancador},
                           timeout=60)
    if isinstance(res_disp.get("executionError"), dict) and res_disp["executionError"]:
        return 1, str(res_disp.get("stdout") or ""), str(res_disp["executionError"])

    itens_baixados = set()
    ultimo_resumo = str(res_disp.get("stdout") or "")
    while time.monotonic() < prazo:
        time.sleep(min(20.0, max(1.0, prazo - time.monotonic())))
        pulso_code = (
            "import json, pathlib, time\n"
            "s = pathlib.Path('/content/saida')\n"
            "s.mkdir(parents=True, exist_ok=True)\n"
            "(s / 'host_vivo.stamp').write_text(str(int(time.time())), encoding='utf-8')\n"
            "m = s / 'MANIFESTO.json'\n"
            "r = s / 'relatorio_rodada.json'\n"
            "out = {'fim': False, 'erro_fatal': None, 'concluidos': []}\n"
            "if m.is_file():\n"
            "    try:\n"
            "        dm = json.loads(m.read_text(encoding='utf-8'))\n"
            "        out['fim'] = bool(dm.get('fim'))\n"
            "    except Exception:\n"
            "        pass\n"
            "if r.is_file():\n"
            "    try:\n"
            "        dr = json.loads(r.read_text(encoding='utf-8'))\n"
            "        out['erro_fatal'] = dr.get('erro_fatal')\n"
            "        out['etapa'] = dr.get('etapa')\n"
            "        out['concluidos'] = [x.get('id') for x in (dr.get('resultados') or []) if x.get('ok')]\n"
            "    except Exception:\n"
            "        pass\n"
            "print(json.dumps(out, ensure_ascii=False))\n"
        )
        try:
            st_res = _mcp_chamar(raiz, "execute_code",
                                 {"session": sessao, "executionId": str(uuid.uuid4()), "code": pulso_code},
                                 timeout=30)
            linha = (st_res.get("stdout") or "{}").strip().splitlines()[-1]
            info = json.loads(linha)
        except Exception:
            continue
        if pasta_checkpoint:
            for tid in info.get("concluidos") or []:
                if tid not in itens_baixados:
                    try:
                        mcp_baixar_arquivo(raiz, nome, "/content/saida/relatorio_rodada.json",
                                           Path(pasta_checkpoint) / f"{tid}_relatorio.json", timeout=60)
                        itens_baixados.add(tid)
                    except Exception:
                        pass
        if info.get("fim"):
            return (1 if info.get("erro_fatal") else 0), ultimo_resumo + f"\netapa={info.get('etapa')}", str(info.get("erro_fatal") or "")
    raise subprocess.TimeoutExpired("execute_code", prazo_total_s)


def mcp_baixar_arquivo(raiz, nome, remoto, destino_local, timeout=600):
    rt = _mcp_chamar(raiz, "get_runtime", {"name": f"runtimes/{nome}"}, timeout=min(60, max(10, int(timeout))))
    ci = rt.get("connectionInfo") or {}
    url_base = str(ci.get("url") or "").rstrip("/")
    token_rt = str(ci.get("token") or "")
    if not url_base or not token_rt:
        raise RuntimeError(f"runtime {nome} sem connectionInfo válido")
    quoted = urllib.parse.quote(str(remoto).lstrip("/"), safe="/")
    destino_local = Path(destino_local)
    destino_local.parent.mkdir(parents=True, exist_ok=True)
    req_files = urllib.request.Request(
        f"{url_base}/files/{quoted}",
        headers={"X-Colab-Runtime-Proxy-Token": token_rt, "X-Colab-Client-Agent": "colab-cli"},
    )
    try:
        with _abrir_url(req_files, timeout=timeout) as resp, open(destino_local, "wb") as fp:
            shutil.copyfileobj(resp, fp, length=1 << 20)
        return
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise FileNotFoundError(remoto) from e
    qs = urllib.parse.urlencode({
        "content": "1",
        "type": "file",
        "format": "base64",
        "authuser": "0",
        "colab-runtime-proxy-token": token_rt,
    })
    req_api = urllib.request.Request(
        f"{url_base}/api/contents/{quoted}?{qs}",
        headers={"X-Colab-Runtime-Proxy-Token": token_rt, "X-Colab-Client-Agent": "colab-cli"},
    )
    with _abrir_url(req_api, timeout=timeout) as resp:
        dados = json.loads(resp.read().decode("utf-8"))
    fmt = dados.get("format")
    conteudo = dados.get("content", "")
    if fmt == "base64":
        destino_local.write_bytes(base64.b64decode(conteudo))
    elif isinstance(conteudo, str):
        destino_local.write_bytes(conteudo.encode("utf-8"))
    else:
        destino_local.write_bytes(json.dumps(conteudo, ensure_ascii=False).encode("utf-8"))


def _formatar_runtimes_mcp(runtimes):
    linhas = []
    for rt in runtimes:
        rid = str(rt.get("name") or "").removeprefix("runtimes/")
        if not rid:
            continue
        spec = rt.get("runtimeSpec") or {}
        acc = spec.get("accelerator") or "CPU"
        if acc == "NONE":
            acc = "CPU"
        shp = str(spec.get("shape") or "SHAPE_STANDARD").removeprefix("SHAPE_").capitalize()
        linhas.append(f"[?] {rid} | Hardware: {acc} | Shape: {shp}")
    return "\n".join(linhas)


def _cfg(raiz):
    return json.loads((Path(raiz) / "cli/colab/config.json").read_text(encoding="utf-8"))


def montar(raiz, sub, *args):
    if sub not in SUBCOMANDOS_LIBERADOS:
        raise Recusado(f"subcomando não liberado: {sub}")
    if "--keep" in args:
        raise Recusado("--keep é proibido")
    estado = Path(raiz) / "cli/colab/estado/sessions.json"
    return [*_cfg(raiz)["comando"], "--auth=adc", "--config", str(estado), sub, *map(str, args)]


def _expandir_cmd(cmd):
    if cmd and isinstance(cmd[0], str) and (cmd[0].startswith("~") or "%" in cmd[0] or "$" in cmd[0]):
        return [str(Path(os.path.expandvars(cmd[0])).expanduser()), *cmd[1:]]
    return cmd


def _chamar(raiz, sub, *args, timeout=120):
    return subprocess.run(_expandir_cmd(montar(raiz, sub, *args)), stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout)


def _linha(texto, chave):
    return next((l.strip() for l in texto.splitlines() if chave in l.lower()), None)


def _taxa(texto):
    m = re.search(r"usage rate:\s*([\d.]+)", texto.lower())
    return float(m.group(1)) if m else None


def _dentro(filho, pai):
    try:
        Path(filho).resolve().relative_to(Path(pai).resolve())
        return True
    except ValueError:
        return False


def unidades_gastas(raiz, projeto):
    """Unidades que o Colab já gastou neste projeto, pelo registro: taxa por hora × duração de cada execução."""
    alvo = Path(projeto).resolve()
    total = 0.0
    reg = Path(raiz) / "cli/registro.jsonl"
    if not reg.exists():
        return total
    for l in reg.read_text(encoding="utf-8").splitlines():
        try:
            d = json.loads(l)
            if d.get("ambiente") == "colab" and Path(d.get("projeto", "")).resolve() == alvo:
                total += float(d["taxa_hora"]) * float(d["duracao_s"]) / 3600
        except Exception:
            continue
    return total


def tempo_que_cabe(taxa, restante, limite_s):
    """Segundos de execução que cabem no que resta do teto do projeto: 5% de folga e 5 min para trazer e desligar."""
    if not taxa:
        return limite_s
    return min(limite_s, int(0.95 * restante / taxa * 3600 - 300))


def codigo_exec(script, env=None, segredos=None):
    """Código enviado à VM pela entrada padrão: preâmbulo com as variáveis + o script.

    Segredos e variáveis nunca vão na linha de comando (que outros programas desta
    máquina podem ler). Vão num arquivo temporário privado, lido pelo `colab exec -f`
    e apagado logo depois. (A entrada padrão do `colab exec` trava no Windows: teste vivo de 11/12/2026.)
    """
    linhas = ["import os as _agentes_os"]
    for k, v in list((env or {}).items()) + list((segredos or {}).items()):
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k):
            raise Recusado(f"nome de variável inválido: {k}")
        linhas.append(f"_agentes_os.environ[{k!r}] = {str(v)!r}")
    linhas.append("del _agentes_os")
    return "\n".join(linhas) + "\n" + Path(script).read_text(encoding="utf-8")


def comando_exec(raiz, nome, cfg, arquivo):
    return montar(raiz, "exec", "-s", nome, "-f", arquivo, "--timeout", cfg["timeout_ocioso_s"])


def _sha256(caminho):
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def caminho_local(remoto, destino):
    """Onde um arquivo de /content/saida fica no projeto: a mesma subpasta, dentro do destino (MANUTENCAO 2)."""
    rel = PurePosixPath(str(remoto)[len(PASTA_SAIDA) + 1:])
    return Path(destino).joinpath(*rel.parts)


def confirmar(manifesto_local, pares):
    """Confere cada arquivo trazido, (caminho remoto, arquivo local), contra o manifesto, pelo caminho inteiro.
    Devolve (confirmados, problemas)."""
    try:
        dados = json.loads(Path(manifesto_local).read_text(encoding="utf-8"))
        itens = {str(i["caminho"]): i for i in dados["arquivos"]}
    except Exception as e:
        return [], [f"manifesto ilegível: {e}"]
    ok, problemas = [], []
    for remoto, local in pares:
        local = Path(local)
        nome = str(remoto)[len(PASTA_SAIDA) + 1:] if str(remoto).startswith(PASTA_SAIDA + "/") else str(remoto)
        item = itens.get(str(remoto))
        if item is None:
            problemas.append(f"{nome}: não está no manifesto")
        elif not local.is_file():
            problemas.append(f"{nome}: não chegou")
        elif local.stat().st_size != item.get("bytes"):
            problemas.append(f"{nome}: tamanho {local.stat().st_size} ≠ {item.get('bytes')}")
        elif _sha256(local) != item.get("sha256"):
            problemas.append(f"{nome}: sha256 não bate")
        else:
            ok.append(str(local))
    return ok, problemas


def _pegar_trava(trava, cfg):
    trava.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(trava, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        idade = time.time() - trava.stat().st_mtime
        if idade > cfg["timeout_total_s"] + FOLGA_TRAVA_S:
            raise Recusado(f"trava velha ({int(idade)} s): uma execução anterior não terminou. "
                           "Confira as sessões e rode `colab.py destravar`")
        raise Recusado("outra execução do Colab em andamento (trava)")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"pid": os.getpid(), "inicio": datetime.now().isoformat(timespec="seconds")}, f)


def rodar(raiz, bot, projeto, script, env=None, segredos=(), gpu=None, tpu=None, high_mem=False,
          aprovado=False, trazer=(), destino=None, pedido="", tempo_max_s=None, assincrono=False):
    raiz = Path(raiz)
    inicio = time.monotonic()
    reg = {"ambiente": "colab", "bot": bot, "projeto": str(projeto)}
    valores_secretos = []
    trava = raiz / "cli/colab/estado/trava"
    tenho_trava = False
    nome = None
    ligada = False
    perguntas = []
    trazidos = []
    pend = None
    rodou = False
    try:
        if comum.pausado(raiz):
            raise Recusado("AGENTES está PAUSADO")
        proj = comum.checar_projeto(raiz, projeto)
        s = Path(script).resolve()
        if not s.is_file():
            raise Recusado(f"script não existe: {s}")
        if s.suffix != ".py":
            raise Recusado("só scripts .py")
        if not _dentro(s, proj):
            raise Recusado("script fora do projeto")
        if gpu and tpu:
            raise Recusado("GPU e TPU ao mesmo tempo")
        if gpu and gpu not in GPUS:
            raise Recusado(f"GPU desconhecida: {gpu}")
        if tpu and tpu not in TPUS:
            raise Recusado(f"TPU desconhecida: {tpu}")
        if (gpu or tpu or high_mem) and not aprovado:
            raise Recusado("GPU, TPU ou high-mem exigem autorização explícita (--aprovado)")
        if trazer and not destino:
            raise Recusado("--trazer exige --destino")
        if destino and not _dentro(destino, proj):
            try:
                comum.checar_projeto(raiz, destino)
            except comum.Recusado:
                raise Recusado("destino fora do projeto e fora das pastas permitidas")
        for remoto in trazer:
            if not str(remoto).startswith(PASTA_SAIDA + "/") or ".." in str(remoto) or "\\" in str(remoto):
                raise Recusado(f"só se traz de {PASTA_SAIDA}/: {remoto}")
            if str(remoto) == MANIFESTO:
                raise Recusado("o manifesto vem sempre; não se pede")
            alvo = caminho_local(remoto, destino)
            if alvo.exists() or alvo.is_symlink():
                raise Recusado(f"{alvo} já existe no projeto; o portão não sobrescreve")
        valores = {}
        for n in segredos:
            v = os.environ.get(n)
            if not v:
                raise Recusado(f"segredo {n} não está definido nesta máquina")
            valores_secretos.append(v)
            valores[n] = v
        codigo = codigo_exec(s, env, valores)
        cfg = _cfg(raiz)
        if tempo_max_s is not None:  # C18: só baixa o limite da configuração, nunca sobe
            if not 0 < tempo_max_s <= cfg["timeout_total_s"]:
                raise Recusado(f"tempo máximo {tempo_max_s} s fora de 1..{cfg['timeout_total_s']} s")
            cfg = {**cfg, "timeout_total_s": tempo_max_s}
        restante = None
        if cfg.get("teto_unidades_por_projeto"):
            restante = cfg["teto_unidades_por_projeto"] - unidades_gastas(raiz, proj)
            if restante <= 0:
                raise Recusado(f"teto do projeto atingido: {cfg['teto_unidades_por_projeto']} unidades já gastas")
        if _pendentes(raiz).is_dir() and any(_pendentes(raiz).glob("*.json")):
            raise Recusado("há máquina pendente de uma rodada anterior: `colab.py resgatar` primeiro")
        _pegar_trava(trava, cfg)
        tenho_trava = True
        v = _chamar(raiz, "version")
        m = re.search(r"\d+\.\d+\.\d+", v.stdout)
        reg["versao"] = m.group(0) if m else None
        if reg["versao"] != cfg["versao_fixada"]:
            raise Recusado(f"versão do colab {reg['versao']} diferente da fixada {cfg['versao_fixada']}")
        if not conectado(raiz):  # MANUTENCAO 1d: sem conexão ou sem login válido, não se liga nada
            raise Recusado("sem conexão com o Google ou login inválido (`usage` falhou): nada foi ligado")
        reg["cota_antes"] = _linha(_chamar(raiz, "usage").stdout, "balance")
        nome = f"{PREFIXO_SESSAO}{bot}-{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
        timeout_new = int(cfg.get("timeout_alocacao_s", 300))
        try:
            mcp_criar_runtime(raiz, nome, gpu=gpu, tpu=tpu, high_mem=high_mem, timeout_s=timeout_new)
        except subprocess.TimeoutExpired:
            nome_falho, nome = nome, None
            try:
                _limpar_uma(raiz, nome_falho)
            except Exception:
                pass
            raise Recusado(f"tempo esgotado ao alocar máquina no Colab ({timeout_new} s)")
        except Recusado:
            nome_falho, nome = nome, None
            try:
                _limpar_uma(raiz, nome_falho)
            except Exception:
                pass
            raise
        ligada = True
        taxa = _taxa(_chamar(raiz, "usage").stdout)
        reg["taxa_hora"] = taxa
        pend = {"nome": nome, "bot": bot, "projeto": str(proj), "destino": str(destino) if destino else None,
                "trazer": list(trazer), "prazo": time.time() + cfg["timeout_total_s"], "taxa_hora": taxa,
                "desde": None}
        gravar_pendente(raiz, pend)  # até ser trazida e desligada, a máquina não se perde
        if restante is not None:  # o tempo encolhe para caber no que resta do teto do projeto
            cabe = tempo_que_cabe(taxa, restante, cfg["timeout_total_s"])
            if cabe < min(300, cfg["timeout_total_s"]):
                raise Recusado(f"o que resta do teto do projeto ({restante:.1f} unidades a {taxa}/h) não dá 5 min")
            cfg = {**cfg, "timeout_total_s": cabe}
        previsto = (taxa or 0) * cfg["timeout_total_s"] / 3600
        if previsto > cfg["teto_unidades_por_execucao"]:
            raise Recusado(f"teto: {taxa}/h × {cfg['timeout_total_s']} s = {previsto:.1f} unidades, "
                           f"acima do teto de {cfg['teto_unidades_por_execucao']}")
        # O script sabe quanto tempo tem: para de pegar trabalho novo antes e salva o que fez.
        codigo = codigo_exec(s, {**env, "AGENTES_PRAZO_S": str(cfg["timeout_total_s"])} if env else
                             {"AGENTES_PRAZO_S": str(cfg["timeout_total_s"])}, valores)
        pend["prazo"] = time.time() + cfg["timeout_total_s"]
        gravar_pendente(raiz, pend)
        rodou = True
        try:
            rc_exec, out_exec, err_exec = mcp_executar_codigo(
                raiz, nome, codigo, cfg["timeout_total_s"],
                assincrono=assincrono,
                pasta_checkpoint=(Path(destino) / "checkpoint" if assincrono and destino else None),
            )
        except subprocess.TimeoutExpired:
            pend["prazo"] = time.time() - 1
            gravar_pendente(raiz, pend)
            reg["observacao"] = f"timeout de {cfg['timeout_total_s']} s"
            r = comum.saida("erro", f"timeout: passou de {cfg['timeout_total_s']} s")
        else:
            if rc_exec == 0:
                if trazer:
                    trazidos, problemas, _ = _trazer(raiz, nome, trazer, destino)
                    perguntas.extend(f"não confirmado: {x}" for x in problemas)
                    if any("não chegou" in x for x in problemas) and not conectado(raiz):
                        raise Recusado("a conexão caiu ao trazer os resultados; a máquina fica pendente")
                rodou = False  # terminou bem e já trouxe: pode desligar
                r = comum.saida("ok" if not perguntas else "parcial", out_exec, arquivos_alterados=trazidos)
            else:
                pend["prazo"] = time.time() - 1
                gravar_pendente(raiz, pend)
                reg["observacao"] = f"saída {rc_exec}"
                r = comum.saida("erro", (out_exec + "\n" + err_exec).strip())
    except Recusado as e:
        reg["observacao"] = f"recusado: {e}"
        r = comum.saida("erro", f"Recusado: {e}")
    except subprocess.TimeoutExpired as e:
        reg["observacao"] = f"timeout em subcomando do colab ({e.timeout} s)"
        r = comum.saida("erro", f"Recusado: tempo esgotado ao consultar o Colab ({e.timeout} s)")
    finally:
        if ligada and nome and rodou:
            # Falhou depois de começar (erro, tempo, conexão caída): o que a máquina fez é trazido antes de
            # desligar; se ela ainda trabalha ou não há conexão, a pendência fica para `colab.py resgatar`.
            pend["desde"] = time.time()
            gravar_pendente(raiz, pend)
            try:
                situacao, t, q = resgatar_uma(raiz, pend)
            except Exception as e:
                situacao, t, q = "sem_conexao", [], [f"resgate falhou ({type(e).__name__}); `colab.py resgatar`"]
            trazidos += t
            perguntas += q
        elif ligada and nome:
            if _limpar_uma(raiz, nome):
                (_pendentes(raiz) / f"{nome}.json").unlink(missing_ok=True)
            else:
                if pend:
                    pend["desde"] = time.time()
                    gravar_pendente(raiz, pend)
                perguntas.append(f"a sessão {nome} pode ter ficado aberta: `colab.py resgatar` traz e desliga")
        if tenho_trava:
            trava.unlink(missing_ok=True)
    if perguntas:
        r["perguntas"] = perguntas
        if r["status"] == "ok":
            r["status"] = "precisa_decisao"
    try:
        reg["cota_depois"] = _linha(_chamar(raiz, "usage").stdout, "balance") if tenho_trava else None
    except Exception:
        pass
    reg["status"] = r["status"]
    if perguntas:  # MANUTENCAO 2: as perguntas não se perdem numa rodada automática
        reg["observacao"] = "; ".join(x for x in [reg.get("observacao"), *perguntas] if x)[:1000]
    reg["arquivos_alterados"] = trazidos or None
    reg["pedido_resumo"] = pedido or None
    reg["duracao_s"] = round(time.monotonic() - inicio, 1)

    def tirar(x):
        if isinstance(x, str):
            for v in valores_secretos:
                x = x.replace(v, "***")
        return x

    r = {k: ([tirar(i) for i in v] if isinstance(v, list) else tirar(v)) for k, v in r.items()}
    comum.registrar(raiz, **{k: tirar(v) for k, v in reg.items()})
    return r


# --------------------------------------------------------------------------
# Recuperar antes de desligar (MANUTENCAO 1, 12/12/2026). Enquanto uma máquina ligada pelo portão não foi
# desligada com o trabalho trazido, ela tem uma "pendência" em estado/pendentes/<nome>.json. Nada a desliga
# sem antes trazer o que o manifesto confirma, e nada é desligado sem conexão conferida pelo `usage`
# (sem rede, `colab sessions` diz "nenhuma sessão" e sai 0).
# --------------------------------------------------------------------------
PULSO = PASTA_SAIDA + "/PULSO"  # o script grava ali a hora (epoch) a cada minuto
PULSO_MORTO_S = 900


def _pendentes(raiz):
    return Path(raiz) / "cli/colab/estado/pendentes"


def gravar_pendente(raiz, p):
    pasta = _pendentes(raiz)
    esquema_estado.gravar_json_atomico(pasta / f"{p['nome']}.json", p)


def conectado(raiz):
    try:
        u = _chamar(raiz, "usage", timeout=60)
        return u.returncode == 0 and "balance" in u.stdout.lower()
    except Exception:
        return False


def decidir(agora, prazo, pulso, fim, forcar=False):
    """'fechar' (trazer e desligar) ou 'esperar' (a máquina ainda trabalha: desligar agora jogaria fora o trabalho)."""
    if forcar or fim or agora > prazo or pulso is None or agora - pulso > PULSO_MORTO_S:
        return "fechar"
    return "esperar"


def _baixar_remoto(raiz, nome, remoto, local, timeout=600):
    try:
        mcp_baixar_arquivo(raiz, nome, remoto, local, timeout=timeout)
    except Exception:
        _chamar(raiz, "download", "-s", nome, remoto, local, timeout=timeout)


def _lista_sessoes_combinada(raiz):
    partes = []
    try:
        partes.append(_formatar_runtimes_mcp(mcp_listar_runtimes(raiz, timeout=30)))
    except Exception:
        pass
    try:
        p = _chamar(raiz, "sessions", timeout=60)
        if p.stdout:
            partes.append(p.stdout.strip())
    except Exception:
        pass
    texto = "\n".join(x for x in partes if x).strip()
    return texto or "[colab] No active sessions found on server."


def _trazer(raiz, nome, trazer, destino):
    """Traz o manifesto e os arquivos pedidos; só o confirmado entra no destino, sem sobrescrever.
    Devolve (trazidos, problemas, manifesto_dict_ou_None)."""
    trazidos, problemas, dados = [], [], None
    passagem = Path(tempfile.mkdtemp(prefix="agentes_trazer_"))
    try:
        manifesto_local = passagem / "MANIFESTO.json"
        _baixar_remoto(raiz, nome, MANIFESTO, manifesto_local, timeout=600)
        try:
            dados = json.loads(manifesto_local.read_text(encoding="utf-8"))
        except Exception:
            dados = None
        pares = []
        for i, remoto in enumerate(trazer):
            local = passagem / f"{i}"
            _baixar_remoto(raiz, nome, remoto, local, timeout=1800)
            pares.append((remoto, local))
        confirmados, problemas = confirmar(manifesto_local, pares)
        for remoto, local in pares:
            if str(local) not in confirmados:
                continue
            alvo = caminho_local(remoto, destino)
            if alvo.exists() or alvo.is_symlink():
                problemas.append(f"{alvo.name}: já existe no destino; não foi sobrescrito")
                continue
            alvo.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(local), str(alvo))
            trazidos.append(str(alvo))
    finally:
        shutil.rmtree(passagem, ignore_errors=True)
    return trazidos, problemas, dados


def _ler_pulso(raiz, nome):
    pasta = Path(tempfile.mkdtemp(prefix="agentes_pulso_"))
    try:
        _baixar_remoto(raiz, nome, PULSO, pasta / "p", timeout=120)
        return float((pasta / "p").read_text(encoding="utf-8").strip())
    except Exception:
        return None
    finally:
        shutil.rmtree(pasta, ignore_errors=True)


def _ler_fim(raiz, nome):
    pasta = Path(tempfile.mkdtemp(prefix="agentes_fim_"))
    try:
        _baixar_remoto(raiz, nome, MANIFESTO, pasta / "m", timeout=120)
        return bool(json.loads((pasta / "m").read_text(encoding="utf-8")).get("fim"))
    except Exception:
        return False
    finally:
        shutil.rmtree(pasta, ignore_errors=True)


def resgatar_uma(raiz, p, agora=None, forcar=False):
    """Uma pendência: conexão conferida → se a máquina ainda trabalha, espera; senão traz o confirmado e desliga.
    Devolve (situacao, trazidos, perguntas); situacao: sem_conexao | esperando | fechada | presa | sumiu."""
    agora = agora or time.time()
    nome = p["nome"]
    arq = _pendentes(raiz) / f"{nome}.json"
    if not conectado(raiz):
        return "sem_conexao", [], [f"sem conexão com o Google: {nome} não foi conferida nem desligada; "
                                   "o que ela fez continua nela. Tentar `colab.py resgatar` quando a conexão voltar"]
    lista = _lista_sessoes_combinada(raiz)
    trazidos, perguntas = [], []
    if nome in lista:
        if decidir(agora, p.get("prazo", 0), _ler_pulso(raiz, nome), _ler_fim(raiz, nome), forcar=forcar) == "esperar":
            return "esperando", [], [f"{nome} ainda trabalha; será trazida e desligada ao terminar"]
        trazidos, problemas, _ = _trazer(raiz, nome, p.get("trazer", []), p["destino"]) if p.get("destino") \
            else ([], [], None)
        perguntas += [f"não confirmado: {x}" for x in problemas]
        if not _limpar_uma(raiz, nome):
            return "presa", trazidos, perguntas + [f"{nome} não desligou: conferir no painel do Colab"]
        situacao = "fechada"
    else:
        situacao = "sumiu"
        perguntas.append(f"{nome} não existe mais no Google; o que estava nela não pôde ser trazido")
    # o tempo em que a máquina seguiu ligada depois que o portão a perdeu conta no teto do projeto (C20)
    desde = esquema_estado.ler_epoca_opcional(p.get("desde")) or agora
    comum.registrar(raiz, ambiente="colab", bot=p.get("bot"), projeto=p.get("projeto"),
                    taxa_hora=p.get("taxa_hora"), duracao_s=round(max(0, agora - desde), 1),
                    status="ok" if situacao == "fechada" and not perguntas else "parcial",
                    arquivos_alterados=trazidos or None, pedido_resumo="resgate de máquina perdida pelo portão",
                    observacao=f"resgate: {situacao}" + (" | " + "; ".join(perguntas) if perguntas else ""))
    arq.unlink(missing_ok=True)
    return situacao, trazidos, perguntas


def resgatar(raiz, forcar=False):
    pasta = _pendentes(raiz)
    if not pasta.is_dir() or not any(pasta.glob("*.json")):
        return comum.saida("ok", "nenhuma máquina pendente")
    linhas, trazidos, perguntas, pendentes = [], [], [], 0
    for arq in sorted(pasta.glob("*.json")):
        p = json.loads(arq.read_text(encoding="utf-8"))
        situacao, t, q = resgatar_uma(raiz, p, forcar=forcar)
        linhas.append(f"{p['nome']}: {situacao}")
        trazidos += t
        perguntas += q
        pendentes += situacao in ("sem_conexao", "esperando", "presa")
    status = "ok" if not perguntas else ("precisa_decisao" if pendentes else "parcial")
    return comum.saida(status, "\n".join(linhas[-5:]), arquivos_alterados=trazidos, perguntas=perguntas)


def _limpar_uma(raiz, nome):
    try:
        mcp_deletar_runtime(raiz, nome, timeout=120)
    except Exception:
        pass
    try:
        _chamar(raiz, "stop", "-s", nome)
    except Exception:
        pass
    try:  # sem conexão, `sessions` diz "nenhuma sessão": só vale a lista com conexão conferida
        return conectado(raiz) and nome not in _lista_sessoes_combinada(raiz)
    except Exception:
        return False


def nomes_do_portao(texto):
    """Nomes de sessão abertos pelo portão, no formato real do `colab sessions` ("[?] nome | ...")."""
    return sorted(set(re.findall(r"(?<![\w-])" + re.escape(PREFIXO_SESSAO) + r"[\w.-]+", texto)))


def destravar(raiz, forcar=False):
    """Remove a trava velha só depois de encerrar as sessões do portão que tenham ficado abertas."""
    trava = Path(raiz) / "cli/colab/estado/trava"
    limpo = limpar(raiz, forcar=forcar)
    if limpo["status"] != "ok":  # sem conexão ou máquina ainda trabalhando: a trava fica
        return limpo
    if trava.exists():
        trava.unlink()
        return comum.saida("ok", "trava removida; " + limpo["resumo"])
    return comum.saida("ok", "não havia trava; " + limpo["resumo"])


def uso(raiz):
    p = _chamar(raiz, "usage")
    return comum.saida("ok" if p.returncode == 0 else "erro", p.stdout or p.stderr)


def sessoes(raiz):
    if not conectado(raiz):
        p = _chamar(raiz, "sessions")
        return comum.saida("ok" if p.returncode == 0 else "erro", p.stdout or p.stderr or "nenhuma sessão")
    return comum.saida("ok", _lista_sessoes_combinada(raiz))


def limpar(raiz, forcar=False):
    """Primeiro traz o que as máquinas pendentes fizeram; só desliga sessão do portão sem pendência."""
    if not conectado(raiz):
        return comum.saida("erro", "sem conexão com o Google: nada foi conferido nem desligado",
                           perguntas=["sem conexão: tentar de novo quando ela voltar (nada foi desligado)"])
    r = resgatar(raiz, forcar=forcar)
    pendentes = {a.stem for a in _pendentes(raiz).glob("*.json")} if _pendentes(raiz).is_dir() else set()
    nomes = [n for n in nomes_do_portao(_lista_sessoes_combinada(raiz)) if n not in pendentes]
    for n in nomes:
        _limpar_uma(raiz, n)
    resumo = f"encerradas: {', '.join(nomes) or 'nenhuma'}; " + r["resumo"]
    return comum.saida(r["status"], resumo, arquivos_alterados=r["arquivos_alterados"], perguntas=r["perguntas"])


def main(argv=None):
    raiz = Path(os.environ.get("AGENTES_RAIZ") or RAIZ_PADRAO)
    ap = argparse.ArgumentParser(prog="colab.py")
    sub = ap.add_subparsers(dest="acao", required=True)
    r = sub.add_parser("rodar")
    r.add_argument("--bot", required=True)
    r.add_argument("--projeto", required=True)
    r.add_argument("--gpu")
    r.add_argument("--tpu")
    r.add_argument("--high-mem", action="store_true")
    r.add_argument("--aprovado", action="store_true")
    r.add_argument("--env", action="append", default=[])
    r.add_argument("--segredo", action="append", default=[])
    r.add_argument("--trazer", action="append", default=[])
    r.add_argument("--destino")
    r.add_argument("--pedido", default="")
    r.add_argument("--tempo-max", type=int, help="segundos; só baixa o limite da configuração")
    r.add_argument("script")
    for nome in ("uso", "sessoes", "limpar", "destravar", "resgatar"):
        sp = sub.add_parser(nome)
        if nome in ("limpar", "destravar", "resgatar"):
            sp.add_argument("--forcar", action="store_true")
    a = ap.parse_args(argv)
    if a.acao == "rodar":
        if any("=" not in e for e in a.env):
            res = comum.saida("erro", "Recusado: --env exige o formato NOME=valor")
        else:
            env = dict(e.split("=", 1) for e in a.env)
            res = rodar(raiz, a.bot, a.projeto, a.script, env=env, segredos=a.segredo, gpu=a.gpu, tpu=a.tpu,
                        high_mem=a.high_mem, aprovado=a.aprovado, trazer=a.trazer, destino=a.destino, pedido=a.pedido,
                        tempo_max_s=a.tempo_max)
    elif a.acao in ("limpar", "destravar", "resgatar"):
        res = {"limpar": limpar, "destravar": destravar, "resgatar": resgatar}[a.acao](raiz, forcar=a.forcar)
    else:
        res = {"uso": uso, "sessoes": sessoes}[a.acao](raiz)
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
