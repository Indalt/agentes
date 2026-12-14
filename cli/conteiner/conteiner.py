"""Portão de contêineres (SPEC §4, D-021): a porta comum a todos os bots baixados.

Cada chamado: lê a ficha do bot (cli/conteiner/bots/<bot>.json), abre um contêiner descartável e
endurecido, entrega só o pedido (/entrada, só leitura), a pasta do projeto (/projeto, só leitura) e os
segredos do chamado; traz só o que o manifesto (/saida/MANIFESTO.json) confirma; fecha e apaga tudo.
O único rastro que fica é a linha no registro do AGENTES.
"""
import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import comum  # noqa: E402
import medicao  # noqa: E402
from comum import Recusado  # noqa: E402

RAIZ_PADRAO = Path(__file__).resolve().parent.parent.parent
CHAVES_FICHA = {"imagem", "comando", "rede", "segredos", "ambiente", "api"}
PORTEIRO = Path(__file__).resolve().parent / "porteiro.py"
# Nome do porteiro na rede do chamado. Contém o nome do Google (o Hermes o reconhece como Gemini), mas não é ele:
# se fosse, o próprio porteiro, ao procurar o Google, acharia a si mesmo.
HOST_API = "generativelanguage.googleapis.com.porteiro"
# Estado interno do AGENTES: escondido do bot quando o projeto é o próprio AGENTES (MANUTENCAO 3).
ESTADO_ARQUIVOS = ("cli/registro.jsonl",)
ESTADO_PASTAS = ("cli/colab/estado", "cli/conteiner/estado")
ROTULO = "agentes=1"
PREFIXO = "ag-"


def _cfg(raiz):
    return json.loads((Path(raiz) / "cli/conteiner/config.json").read_text(encoding="utf-8"))


def _docker(cfg, *args, timeout=60):
    return subprocess.run([*cfg["docker"], *map(str, args)], stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout)


def _dentro(filho, pai):
    try:
        Path(filho).resolve().relative_to(Path(pai).resolve())
        return True
    except ValueError:
        return False


IMAGEM_FIXADA = re.compile(r"^(?:[a-z0-9][a-z0-9._/-]*@)?sha256:[0-9a-f]{64}$")


def imagem_fixada(imagem):
    """Só imagem fixada: `nome@sha256:<digest>` (do registro) ou `sha256:<id>` (montada aqui)."""
    return isinstance(imagem, str) and bool(IMAGEM_FIXADA.match(imagem))


def montar(raiz, nome, imagem, comando, projeto, entrada, saida, env_file, rede, esconder=(), vazio=None,
           ambiente=None, rede_nome=None, esconder_pastas=()):
    """O comando `docker run` de um chamado. Só o portão monta; a ficha não injeta opções."""
    cfg = _cfg(raiz)
    if not imagem_fixada(imagem):
        raise Recusado(f"imagem sem digest sha256 (versão fixada): {imagem}")
    for p in (projeto, entrada, saida):
        if "," in str(p):
            raise Recusado(f"caminho com vírgula não pode ser montado: {p}")
    uid = cfg["usuario"].split(":")[0]
    mb = cfg["tmpfs_mb"]
    if not comando:
        raise Recusado("a ficha não tem comando")
    c = [*cfg["docker"], "run", "--rm", "--init", "--name", nome, "--label", ROTULO,
         "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
         "--network", rede_nome or ("bridge" if rede is True else "none"),
         "--pids-limit", str(cfg["pids"]), "--memory", cfg["memoria"], "--cpus", str(cfg["cpus"]),
         "--user", cfg["usuario"],
         "--tmpfs", f"/tmp:rw,size={mb}m", "--tmpfs", f"/home/bot:rw,size={mb}m,uid={uid}",
         "-e", "HOME=/home/bot",
         "--mount", f"type=bind,source={projeto},target=/projeto,readonly",
         "--mount", f"type=bind,source={entrada},target=/entrada,readonly",
         "--mount", f"type=bind,source={saida},target=/saida"]
    for arq in esconder:  # cada .env do projeto vira um arquivo vazio lá dentro
        rel = Path(arq).resolve().relative_to(Path(projeto).resolve()).as_posix()
        if "," in rel:
            raise Recusado(f"caminho com vírgula não pode ser escondido: {rel}")
        c += ["--mount", f"type=bind,source={vazio},target=/projeto/{rel},readonly"]
    for pasta in esconder_pastas:  # pastas internas viram uma pasta vazia, sem escrita, lá dentro
        rel = Path(pasta).resolve().relative_to(Path(projeto).resolve()).as_posix()
        if "," in rel:
            raise Recusado(f"caminho com vírgula não pode ser escondido: {rel}")
        c += ["--mount", f"type=tmpfs,destination=/projeto/{rel},tmpfs-size=65536,tmpfs-mode=0555"]
    for k, v in (ambiente or {}).items():  # variáveis comuns da ficha (nada secreto)
        c += ["-e", f"{k}={v}"]
    if env_file:
        c += ["--env-file", str(env_file)]
    # A entrada da imagem nunca roda: só o comando da ficha (sem scripts de início do fornecedor).
    return c + ["--workdir", "/projeto", "--entrypoint", comando[0], imagem, *comando[1:]]


def ler_ficha(raiz, bot):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", bot):
        raise Recusado(f"nome de bot inválido: {bot}")
    caminho = Path(raiz) / "cli/conteiner/bots" / f"{bot}.json"
    if not caminho.is_file():
        raise Recusado(f"bot sem ficha: {bot}")
    f = json.loads(caminho.read_text(encoding="utf-8"))
    extras = set(f) - CHAVES_FICHA
    if extras:
        raise Recusado(f"chave não permitida na ficha: {', '.join(sorted(extras))}")
    if not imagem_fixada(f.get("imagem")):
        raise Recusado(f"imagem sem digest sha256 (versão fixada): {f.get('imagem')}")
    if not isinstance(f.get("comando"), list) or not all(isinstance(x, str) for x in f["comando"]):
        raise Recusado("comando da ficha tem de ser uma lista de textos")
    if not isinstance(f.get("rede", False), bool):
        raise Recusado("rede tem de ser true ou false")
    segs = f.get("segredos", [])
    if isinstance(segs, list):  # mesmo nome dentro e fora
        segs = {s: s for s in segs}
    nome_ok = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
    if not isinstance(segs, dict) or not all(isinstance(k, str) and isinstance(v, str) and nome_ok.fullmatch(k)
                                             and nome_ok.fullmatch(v) for k, v in segs.items()):
        raise Recusado("segredos da ficha têm de ser nomes de variáveis (lista, ou {nome_no_bot: nome_no_agentes})")
    amb = f.get("ambiente", {})
    if not isinstance(amb, dict) or not all(isinstance(k, str) and nome_ok.fullmatch(k) and isinstance(v, str)
                                            and "\n" not in v and "\r" not in v for k, v in amb.items()):
        raise Recusado("ambiente da ficha tem de ser {NOME: valor}, sem quebra de linha")
    api = f.get("api")
    if api is not None:
        if not isinstance(api, dict) or set(api) != {"modelo", "chave"} or not all(isinstance(v, str) for v in api.values()) \
                or not nome_ok.fullmatch(api["chave"]):
            raise Recusado("api da ficha tem de ser {modelo, chave}")
        if f.get("rede", False):
            raise Recusado("ficha com api não pode ter rede aberta: o bot só fala com o porteiro")
    return {"imagem": f["imagem"], "comando": f["comando"], "rede": f.get("rede", False), "segredos": segs,
            "ambiente": amb, "api": api}


PULAR_NA_BUSCA = {".git", "node_modules", ".venv", "venv", "__pycache__"}


def ler_env(raiz):
    """Chaves do arquivo .env do AGENTES (D-024). Só NOME=valor; comentários e linhas vazias ignorados."""
    c = Path(raiz) / ".env"
    if not c.is_file():
        return {}
    d = {}
    for linha in c.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        k, v = linha.split("=", 1)
        d[k.strip()] = v.strip().strip('"').strip("'")
    return d


def arquivos_env(projeto):
    """Todo arquivo .env ou .env.* dentro do projeto: o portão os cobre com um arquivo vazio."""
    achados = []
    for pasta, subpastas, arquivos in os.walk(projeto):
        subpastas[:] = [s for s in subpastas if s not in PULAR_NA_BUSCA]
        for a in arquivos:
            if a == ".env" or a.startswith(".env."):
                achados.append(Path(pasta) / a)
    return achados


def _sha256(caminho):
    h = hashlib.sha256()
    with open(caminho, "rb") as fp:
        for bloco in iter(lambda: fp.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def estado_interno(raiz, proj):
    """Quando o projeto é o próprio AGENTES: (arquivos, pastas) do estado interno a esconder do bot."""
    if Path(proj).resolve() != Path(raiz).resolve():
        return [], []
    arquivos = [p for p in (Path(raiz) / a for a in ESTADO_ARQUIVOS) if p.is_file()]
    pastas = [p for p in (Path(raiz) / a for a in ESTADO_PASTAS) if p.is_dir()]
    return arquivos, pastas


def comando_com_skill(comando):
    """Para bots agentes que recebem consulta por --query-file /entrada/pedido.txt, aponta para o chamado
    composto com o protocolo obrigatório de engenharia sistêmica (D-025)."""
    cmd = list(comando or [])
    if cmd and cmd[0] == "hermes" and "--query-file" in cmd:
        idx = cmd.index("--query-file")
        if idx + 1 < len(cmd) and cmd[idx + 1] == "/entrada/pedido.txt":
            cmd[idx + 1] = "/entrada/chamado_com_skill.txt"
    return cmd


def sem_terminal(ficha):
    """Bots que operam exclusivamente com ferramentas de arquivo (como o Hermes com `-t file`, sem shell)
    não conseguem calcular hash sha256 por conta própria; o portão calcula e valida no disco local."""
    cmd = (ficha or {}).get("comando") or []
    if not cmd or cmd[0] != "hermes" or "-t" not in cmd:
        return False
    idx = cmd.index("-t")
    if idx + 1 >= len(cmd):
        return False
    ferramentas = {x.strip() for x in cmd[idx + 1].split(",") if x.strip()}
    return bool(ferramentas) and not (ferramentas & {"terminal", "code_execution"})


COTA_SAIDA_BYTES_PADRAO = 64 * 1024 * 1024


def confirmar(pasta_saida, exigir_hash=True, cota_bytes=COTA_SAIDA_BYTES_PADRAO):
    """Confere os arquivos da /saida contra o MANIFESTO.json. Devolve (confirmados, problemas);
    cada confirmado é (caminho relativo à /saida, arquivo local), com as subpastas como estão."""
    m = Path(pasta_saida) / "MANIFESTO.json"
    if not m.is_file():
        return [], ["o bot não gravou /saida/MANIFESTO.json"]
    try:
        itens = json.loads(m.read_text(encoding="utf-8"))["arquivos"]
        if not isinstance(itens, list):
            raise TypeError("arquivos deve ser lista")
    except Exception as e:
        return [], [f"manifesto ilegível: {e}"]
    ok, problemas = [], []
    soma_bytes = 0
    base = Path(pasta_saida).resolve()
    for bruto in itens:
        if isinstance(bruto, str):
            item = {"caminho": bruto}
        elif isinstance(bruto, dict):
            item = bruto
        else:
            problemas.append(f"entrada inválida no manifesto: {bruto!r}")
            continue
        caminho = str(item.get("caminho", ""))
        rel = PurePosixPath(caminho[len("/saida/"):]) if caminho.startswith("/saida/") else None
        local = (Path(pasta_saida) / rel) if rel is not None else None
        nome = rel.as_posix() if rel is not None else caminho
        tem_bytes = "bytes" in item and item.get("bytes") is not None
        tem_hash = "sha256" in item and item.get("sha256") is not None
        if (rel is None or not rel.parts or ".." in rel.parts or rel.is_absolute() or nome == "MANIFESTO.json"
                or "\\" in nome or ":" in nome):
            problemas.append(f"{caminho}: fora de /saida")
        elif local.is_symlink() or not local.resolve().is_relative_to(base):
            problemas.append(f"{nome}: atalho para fora de /saida")
        elif not local.is_file():
            problemas.append(f"{nome}: não existe")
        elif (exigir_hash or tem_bytes) and local.stat().st_size != item.get("bytes"):
            problemas.append(f"{nome}: tamanho {local.stat().st_size} ≠ {item.get('bytes')}")
        elif (exigir_hash or tem_hash) and _sha256(local) != item.get("sha256"):
            problemas.append(f"{nome}: sha256 não bate")
        elif cota_bytes and soma_bytes + local.stat().st_size > cota_bytes:
            problemas.append(f"{nome}: cota de /saida excedida ({cota_bytes} bytes)")
        else:
            soma_bytes += local.stat().st_size
            ok.append((rel, local))
    return ok, problemas


def _pegar_trava(trava):
    trava.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(trava, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise Recusado("outro chamado em andamento (trava); se nenhum estiver rodando, rode `limpar`")
    with os.fdopen(fd, "w", encoding="utf-8") as fp:
        json.dump({"pid": os.getpid(), "inicio": datetime.now().isoformat(timespec="seconds")}, fp)


def gasto_api(raiz):
    """Quanto o AGENTES já gastou na API, somando o registro (R$)."""
    c = Path(raiz) / "cli/registro.jsonl"
    if not c.exists():
        return 0.0
    total = 0.0
    for l in c.read_text(encoding="utf-8").splitlines():
        try:
            total += float(json.loads(l).get("custo_brl") or 0)
        except Exception:
            continue
    return total


def montar_contexto_alvos(projeto, alvos):
    """Pré-empacota no host os trechos pedidos (ex.: arq.py:L10-L50) para evitar voltas de busca."""
    proj = Path(projeto).resolve()
    blocos = []
    for esp in alvos or ():
        item = str(esp).strip()
        if not item:
            continue
        faixa = None
        if ":L" in item:
            rel_s, faixa_s = item.rsplit(":L", 1)
            partes = faixa_s.replace("L", "").split("-", 1)
            ini = max(1, int(partes[0]))
            fim = int(partes[1]) if len(partes) > 1 and partes[1] else ini
            faixa = (ini, max(ini, fim))
        else:
            rel_s = item
        alvo = (proj / rel_s).resolve()
        if not alvo.is_file() or not alvo.is_relative_to(proj):
            raise Recusado(f"alvo inválido para pré-empacotamento: {esp}")
        linhas = alvo.read_text(encoding="utf-8", errors="replace").splitlines()
        if faixa:
            trecho = "\n".join(f"{i}: {linhas[i - 1]}" for i in range(faixa[0], min(len(linhas), faixa[1]) + 1))
        else:
            trecho = "\n".join(linhas)
        blocos.append(f"=== {rel_s} ===\n{trecho}")
    return "\n\n".join(blocos)


def gerar_insumo_telemetria(raiz, janela=10):
    """Extrato sanitizado somente-leitura de cli/registro.jsonl e estado agregado sem PIDs."""
    raiz = Path(raiz)
    reg_arq = raiz / "cli/registro.jsonl"
    registros = []
    if reg_arq.is_file():
        for l in reg_arq.read_text(encoding="utf-8", errors="replace").splitlines()[-max(1, int(janela)):]:
            try:
                d = json.loads(l)
                registros.append({k: d.get(k) for k in ("data", "ambiente", "bot", "modelo", "duracao_s",
                                                        "status", "custo_brl", "taxa_hora", "requisicoes")})
            except Exception:
                continue
    pendentes_dir = raiz / "cli/colab/estado/pendentes"
    pend_count = len(list(pendentes_dir.glob("*.json"))) if pendentes_dir.is_dir() else 0
    return json.dumps({
        "registro_recorte": registros,
        "resumo_estado": {"pendentes_colab": pend_count},
        "mapa_ocultacao": {"ocultos": ["cli/registro.jsonl", "cli/conteiner/estado", "cli/colab/estado"],
                           "substituto": "/entrada/telemetria.json"},
    }, ensure_ascii=False, indent=2)


def liquidar_saida_pos_execucao(raiz, chamado_id, returncode, saida, destino, exigir_hash, cota_bytes, texto):
    """Audita /saida mesmo quando returncode != 0; entrega íntegra vai para resgatados/<id> como parcial."""
    raiz = Path(raiz)
    trazidos, perguntas = [], []
    if returncode == 0:
        if destino is not None:
            confirmados, problemas = confirmar(saida, exigir_hash=exigir_hash, cota_bytes=cota_bytes)
            Path(destino).mkdir(parents=True, exist_ok=True)
            for rel, c in confirmados:
                alvo = Path(destino).joinpath(*rel.parts)
                if alvo.exists() or alvo.is_symlink():
                    problemas.append(f"{rel.as_posix()}: já existe no destino; não foi sobrescrito")
                    continue
                alvo.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(c, alvo)
                trazidos.append(str(alvo))
            perguntas.extend(f"não confirmado: {x}" for x in problemas)
        return comum.saida("parcial" if perguntas else "ok", texto, arquivos_alterados=trazidos, perguntas=perguntas)

    if (Path(saida) / "MANIFESTO.json").is_file():
        confirmados, problemas = confirmar(saida, exigir_hash=exigir_hash, cota_bytes=cota_bytes)
        if confirmados:
            resgate = raiz / "cli/conteiner/estado/resgatados" / str(chamado_id)
            resgate.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(Path(saida) / "MANIFESTO.json", resgate / "MANIFESTO.json")
            salvos = []
            for rel, c in confirmados:
                alvo_r = resgate.joinpath(*rel.parts)
                alvo_r.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(c, alvo_r)
                salvos.append(str(alvo_r))
            perguntas.append(f"chamado encerrou com código {returncode}; entrega preservada em {resgate} (use `promover {chamado_id}`)")
            perguntas.extend(f"não confirmado: {x}" for x in problemas)
            return comum.saida("parcial", texto or f"saída {returncode}", arquivos_alterados=salvos, perguntas=perguntas)
    return comum.saida("erro", texto or f"o bot saiu com {returncode}")


def promover(raiz, chamado_id, destino, exigir_hash=True):
    """Promove uma entrega preservada em estado/resgatados/<id> para o destino final a custo zero."""
    raiz = Path(raiz)
    try:
        if comum.pausado(raiz):
            raise Recusado("AGENTES está PAUSADO")
        comum.checar_projeto(raiz, destino)
        resgate = (raiz / "cli/conteiner/estado/resgatados" / str(chamado_id)).resolve()
        if not resgate.is_dir():
            raise Recusado(f"resgate inexistente: {chamado_id}")
        cfg_arq = raiz / "cli/conteiner/config.json"
        cota_mb = json.loads(cfg_arq.read_text(encoding="utf-8")).get("cota_saida_mb", 64) if cfg_arq.is_file() else 64
        cota_bytes = int(cota_mb) * 1024 * 1024
        confirmados, problemas = confirmar(resgate, exigir_hash=exigir_hash, cota_bytes=cota_bytes)
        if not confirmados:
            raise Recusado("; ".join(problemas) or "nenhum arquivo confirmado para promoção")
        Path(destino).mkdir(parents=True, exist_ok=True)
        gravados = []
        for rel, c in confirmados:
            alvo = Path(destino).joinpath(*rel.parts)
            if alvo.exists() or alvo.is_symlink():
                problemas.append(f"{rel.as_posix()}: já existe no destino; não foi sobrescrito")
                continue
            alvo.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(c, alvo)
            gravados.append(str(alvo))
        return comum.saida("parcial" if problemas else "ok", f"promovido(s) {len(gravados)} arquivo(s) de {chamado_id}",
                           arquivos_alterados=gravados, perguntas=[f"não confirmado: {x}" for x in problemas])
    except Recusado as e:
        return comum.saida("erro", f"Recusado: {e}")


def abrir_porteiro(cfg, porteiro, rede, uso, temp, chave, modelo, preco, teto, timeout_http=660,
                   saida=None, exigir_hash=True):
    """Rede interna do chamado + porteiro ligado a ela (com o nome do Google) e à internet."""
    r = _docker(cfg, "network", "create", "--internal", "--label", ROTULO, rede)
    if r.returncode != 0:
        raise Recusado(f"não criei a rede do chamado: {r.stderr.strip()[:200]}")
    env = temp / "porteiro.env"
    linhas_env = [
        f"PORTEIRO_CHAVE={chave}",
        f"PORTEIRO_MODELO={modelo}",
        f"PORTEIRO_PRECO_ENTRADA_USD_M={preco['entrada']}",
        f"PORTEIRO_PRECO_SAIDA_USD_M={preco['saida']}",
        f"PORTEIRO_CAMBIO={cfg['api']['cambio_brl_por_usd']}",
        f"PORTEIRO_TETO_BRL={teto}",
        f"PORTEIRO_TIMEOUT_S={int(timeout_http)}",
        f"PORTEIRO_EXIGIR_HASH={'1' if exigir_hash else '0'}",
    ]
    if saida is not None:
        linhas_env.append("PORTEIRO_SAIDA=/saida_ro")
    env.write_text("\n".join(linhas_env) + "\n", encoding="utf-8")
    montagens = [
        "--mount", f"type=bind,source={PORTEIRO},target=/porteiro.py,readonly",
        "--mount", f"type=bind,source={uso},target=/uso",
    ]
    if saida is not None:
        montagens += ["--mount", f"type=bind,source={saida},target=/saida_ro,readonly"]
    try:
        r = _docker(cfg, "run", "-d", "--rm", "--init", "--name", porteiro, "--label", ROTULO,
                    "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                    "--user", cfg["usuario"], "--pids-limit", "64", "--memory", "256m", "--network", "bridge",
                    *montagens,
                    "--env-file", env, "--entrypoint", "python", cfg["imagem_porteiro"], "/porteiro.py")
    finally:
        env.unlink(missing_ok=True)  # a chave fica só dentro do porteiro
    if r.returncode != 0:
        raise Recusado(f"o porteiro não abriu: {r.stderr.strip()[:200]}")
    r = _docker(cfg, "network", "connect", "--alias", HOST_API, rede, porteiro)
    if r.returncode != 0:
        raise Recusado(f"o porteiro não entrou na rede do chamado: {r.stderr.strip()[:200]}")
    for _ in range(60):
        if "porteiro pronto" in _docker(cfg, "logs", porteiro).stdout:
            return
        time.sleep(0.25)
    raise Recusado("o porteiro não ficou pronto")


def ler_uso(pasta):
    try:
        return json.loads((Path(pasta) / "uso.json").read_text(encoding="utf-8"))
    except Exception:
        return {"requisicoes": None, "custo_brl": None, "tokens_entrada": None, "tokens_saida": None,
                "teto_atingido": False}


def fechar_porteiro(cfg, nome, perguntas):
    porteiro, rede = f"{nome}-porteiro", f"{nome}-rede"
    _docker(cfg, "rm", "-f", porteiro)
    _docker(cfg, "rm", "-f", nome)  # o bot sai da rede antes de ela ser apagada
    _docker(cfg, "network", "rm", rede)
    if _docker(cfg, "network", "ls", "-q", "--filter", f"name=^{rede}$").stdout.strip():
        perguntas.append(f"a rede {rede} não foi apagada: rode `limpar`")
    if _docker(cfg, "ps", "-a", "-q", "--filter", f"name=^{porteiro}$").stdout.strip():
        perguntas.append(f"o porteiro {porteiro} não foi apagado: rode `limpar`")


def rodar(raiz, bot, pedido, projeto, destino=None, tempo_max_s=None, teto_brl=None,
          empacotar_alvos=None, insumo_telemetria=0):
    raiz = Path(raiz)
    inicio = time.monotonic()
    chamado_composto_bytes = (pedido or "").encode("utf-8")
    bytes_pedido = len(chamado_composto_bytes)
    reg = {"ambiente": "conteiner", "bot": bot, "projeto": str(projeto),
           "pedido_resumo": (pedido or "")[:120] or None, "bytes_entrada": bytes_pedido}
    trava = raiz / "cli/conteiner/estado/trava"
    tenho_trava = False
    temp = None
    nome = None
    ficha = None
    valores = []
    perguntas = []
    trazidos = []
    cfg = None
    resposta = None  # texto inteiro do bot; vai para cli/conteiner/estado/resposta-<bot>.md
    try:
        if comum.pausado(raiz):
            raise Recusado("AGENTES está PAUSADO")
        texto_skill = comum.exigir_skill_sistemas(raiz)
        proj = comum.checar_projeto(raiz, projeto)
        ficha = ler_ficha(raiz, bot)
        cfg = _cfg(raiz)
        if destino is not None and not _dentro(destino, proj):
            try:  # fora do projeto, só numa outra pasta permitida (a versão nova de um projeto)
                comum.checar_projeto(raiz, destino)
            except comum.Recusado:
                raise Recusado("destino fora do projeto e fora das pastas permitidas")
        limite = cfg["timeout_total_s"]
        if tempo_max_s is not None:
            if not 0 < tempo_max_s <= limite:
                raise Recusado(f"tempo máximo {tempo_max_s} s fora de 1..{limite} s")
            limite = tempo_max_s
        env = {}
        do_arquivo = ler_env(raiz)
        for no_bot, n in ficha["segredos"].items():
            v = os.environ.get(n) or do_arquivo.get(n)
            if not v:
                raise Recusado(f"segredo {n} não está definido nesta máquina")
            if "\n" in v or "\r" in v:
                raise Recusado(f"segredo {n} tem quebra de linha")
            env[no_bot] = v
            valores.append(v)
        api = ficha["api"]
        if api:
            reg["modelo"] = api["modelo"]
            preco = cfg["api"]["precos_usd_por_milhao"].get(api["modelo"])
            if not preco:
                raise Recusado(f"modelo sem preço na configuração: {api['modelo']}")
            chave = os.environ.get(api["chave"]) or do_arquivo.get(api["chave"])
            if not chave or "\n" in chave or "\r" in chave:
                raise Recusado(f"segredo {api['chave']} não está definido nesta máquina")
            valores.append(chave)
            gasto = gasto_api(raiz)
            teto_total = cfg["api"]["teto_total_brl"]
            if gasto >= teto_total:
                raise Recusado(f"teto total da API do AGENTES atingido: R$ {gasto:.2f} de R$ {teto_total:.2f}")
            teto_chamado = min(float(teto_brl) if teto_brl else cfg["api"]["teto_por_chamado_brl"], teto_total - gasto)
        _pegar_trava(trava)
        tenho_trava = True
        v = _docker(cfg, "version", "--format", "{{.Server.Version}}")
        reg["versao"] = v.stdout.strip() or None
        if reg["versao"] != cfg["versao_docker_fixada"]:
            raise Recusado(f"versão do Docker {reg['versao']} diferente da fixada {cfg['versao_docker_fixada']}")
        temp = Path(tempfile.mkdtemp(prefix="agentes_chamado_"))
        entrada, saida = temp / "entrada", temp / "saida"
        entrada.mkdir()
        saida.mkdir()
        os.chmod(saida, 0o777)
        (entrada / "pedido.txt").write_text(pedido or "", encoding="utf-8")
        if empacotar_alvos:
            (entrada / "CONTEXTO_ALVO.md").write_text(montar_contexto_alvos(proj, empacotar_alvos), encoding="utf-8")
        if insumo_telemetria:
            (entrada / "telemetria.json").write_text(gerar_insumo_telemetria(raiz, janela=insumo_telemetria),
                                                     encoding="utf-8")
        (entrada / "teoria-sistemas-desenvolvimento.md").write_text(texto_skill, encoding="utf-8")
        chamado_composto = comum.compor_chamado_agente(
            pedido, "/entrada/teoria-sistemas-desenvolvimento.md", texto_skill
        )
        chamado_composto_bytes = chamado_composto.encode("utf-8")
        if comando_com_skill(ficha["comando"]) != ficha["comando"]:
            reg["bytes_entrada"] = len(chamado_composto_bytes)
        (entrada / "chamado_com_skill.txt").write_text(chamado_composto, encoding="utf-8")
        vazio = temp / "vazio"
        vazio.write_text("", encoding="utf-8")
        internos, esconder_pastas = estado_interno(raiz, proj)
        esconder = arquivos_env(proj) + internos
        env_file = None
        if env:
            env_file = temp / "segredos.env"
            env_file.write_text("".join(f"{k}={x}\n" for k, x in env.items()), encoding="utf-8")
        nome = f"{PREFIXO}{bot}-{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
        ambiente = dict(ficha["ambiente"])
        rede_nome = None
        if api:
            uso = temp / "uso"
            uso.mkdir()
            os.chmod(uso, 0o777)
            rede_nome = f"{nome}-rede"
            porteiro = f"{nome}-porteiro"
            abrir_porteiro(cfg, porteiro, rede_nome, uso, temp, chave, api["modelo"], preco, teto_chamado,
                           timeout_http=max(limite + 60, 300), saida=saida, exigir_hash=not sem_terminal(ficha))
            ambiente.update(GEMINI_BASE_URL=f"http://{HOST_API}/v1beta", GEMINI_API_KEY="pelo-porteiro")
        comando = montar(raiz, nome, ficha["imagem"], comando_com_skill(ficha["comando"]), proj, entrada, saida,
                         env_file, ficha["rede"], esconder=esconder, vazio=vazio, ambiente=ambiente,
                         rede_nome=rede_nome, esconder_pastas=esconder_pastas)
        try:
            p = subprocess.run(comando, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=limite)
        except subprocess.TimeoutExpired:
            if nome and cfg:  # encerra o bot antes de ler uso.json, para o porteiro fechar o fluxo e gravar o gasto
                try:
                    _docker(cfg, "rm", "-f", nome)
                    time.sleep(0.25)
                except Exception:
                    pass
            reg["observacao"] = f"tempo estourado ({limite} s)"
            r = comum.saida("erro", f"tempo estourado: passou de {limite} s; contêiner encerrado")
        else:
            texto = (p.stdout or "") + ("\n" + p.stderr if p.stderr.strip() else "")
            resposta = texto
            cota_bytes = int(cfg.get("cota_saida_mb", 64)) * 1024 * 1024
            r = liquidar_saida_pos_execucao(
                raiz, nome, p.returncode, saida, destino,
                exigir_hash=not sem_terminal(ficha), cota_bytes=cota_bytes, texto=texto,
            )
            trazidos = list(r.get("arquivos_alterados") or [])
            perguntas.extend(r.get("perguntas") or [])
            if p.returncode != 0:
                reg["observacao"] = f"saída {p.returncode}"
        if api:
            u = ler_uso(temp / "uso")
            reg.update(custo_brl=u["custo_brl"], tokens_entrada=u["tokens_entrada"], tokens_saida=u["tokens_saida"],
                       requisicoes=u.get("requisicoes"))
            # Tentativas barradas não estragam o chamado (o Hermes sonda caminhos que não usa): ficam no
            # registro e no fim da resposta completa para auditoria do que o bot tentou.
            barrados = [m for m in u.get("barrados") or [] if not m.startswith("teto do chamado")]
            if barrados:
                reg["observacao"] = "; ".join(filter(None, [reg.get("observacao"), "porteiro barrou: " + "; ".join(barrados)]))
                if resposta is not None:
                    resposta += "\n\n---\nO porteiro barrou:\n" + "".join(f"- {m}\n" for m in barrados)
            if u["teto_atingido"] or r["status"] == "erro":
                if u["teto_atingido"]:
                    perguntas.append(f"o porteiro barrou: teto do chamado atingido (R$ {teto_chamado:.4f}); "
                                     f"gasto R$ {u['custo_brl']:.4f}")
                if (u.get("tokens_entrada") or 0) > 0:
                    diag = medicao.diagnosticar_limite_api(
                        raiz, proj, bot, api["modelo"], reg["bytes_entrada"], u, preco,
                        cfg["api"]["cambio_brl_por_usd"], teto_chamado,
                    )
                    perguntas.append(diag)
                    if resposta is not None:
                        resposta += "\n\n---\n" + diag + "\n"
    except Recusado as e:
        reg["observacao"] = f"recusado: {e}"
        r = comum.saida("erro", f"Recusado: {e}")
    finally:
        if nome and cfg and ficha and ficha.get("api"):
            fechar_porteiro(cfg, nome, perguntas)
        if nome and cfg:
            try:
                _docker(cfg, "rm", "-f", nome)
                sobrou = _docker(cfg, "ps", "-a", "-q", "--filter", f"name=^{nome}$").stdout.strip()
            except Exception:
                sobrou = "?"
            if sobrou:
                perguntas.append(f"o contêiner {nome} não foi apagado: rode `limpar`")
        if temp:
            shutil.rmtree(temp, ignore_errors=True)
            if temp.exists():
                perguntas.append(f"a pasta temporária {temp} não foi apagada")
        if tenho_trava:
            trava.unlink(missing_ok=True)
    if perguntas:
        r["perguntas"] = list(r.get("perguntas") or []) + perguntas
        if r["status"] == "ok":
            r["status"] = "parcial"

    def tirar(x):
        if isinstance(x, str):
            for s in valores:
                x = x.replace(s, "***")
        return x

    r = {k: ([tirar(i) for i in x] if isinstance(x, list) else tirar(x)) for k, x in r.items()}
    if resposta is not None:  # um arquivo só por bot, sobrescrito a cada chamado, sem segredo
        arq = raiz / "cli/conteiner/estado" / f"resposta-{bot}.md"
        arq.parent.mkdir(parents=True, exist_ok=True)
        arq.write_text(tirar(resposta), encoding="utf-8")
    reg.update(status=r["status"], arquivos_alterados=trazidos or None,
               duracao_s=round(time.monotonic() - inicio, 1))
    comum.registrar(raiz, **{k: tirar(x) for k, x in reg.items()})
    return r


def _pid_ativo(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if os.name == "nt":
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        try:
            codigo = ctypes.c_ulong()
            return bool(k32.GetExitCodeProcess(h, ctypes.byref(codigo)) and codigo.value == 259)
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _trava_ativa(trava, cfg):
    if not trava.is_file():
        return False
    try:
        idade = time.time() - trava.stat().st_mtime
        if idade > cfg.get("timeout_total_s", 600) + 600:
            return False
        dados = json.loads(trava.read_text(encoding="utf-8"))
        return _pid_ativo(dados.get("pid"))
    except Exception:
        return False


def limpar(raiz, forcar=False):
    """Apaga todo contêiner do AGENTES que tenha sobrado e solta a trava (sem matar chamado ativo)."""
    cfg = _cfg(raiz)
    trava = Path(raiz) / "cli/conteiner/estado/trava"
    if not forcar and _trava_ativa(trava, cfg):
        return comum.saida("erro", "outro chamado em andamento (trava ativa); espere terminar ou rode `destravar`")
    try:
        nomes = _docker(cfg, "ps", "-a", "--filter", f"label={ROTULO}", "--format", "{{.Names}}").stdout.split()
        for n in nomes:
            _docker(cfg, "rm", "-f", n)
        for rede in _docker(cfg, "network", "ls", "--filter", f"label={ROTULO}", "--format", "{{.Name}}").stdout.split():
            _docker(cfg, "network", "rm", rede)
    except Exception:
        nomes = []
    trava.unlink(missing_ok=True)
    return comum.saida("ok", f"apagados: {', '.join(nomes) or 'nenhum'}")


def estimar(raiz, bot, pedido, projeto):
    """Pré-voo gratuito (0 s, sem abrir Docker): estima tokens, custo em 1 volta e em múltiplas voltas."""
    raiz = Path(raiz)
    try:
        texto_skill = comum.exigir_skill_sistemas(raiz)
        proj = comum.checar_projeto(raiz, projeto)
        ficha = ler_ficha(raiz, bot)
        cfg = _cfg(raiz)
        usa_composto = comando_com_skill(ficha["comando"]) != ficha["comando"]
        texto_efetivo = (comum.compor_chamado_agente(pedido, "/entrada/teoria-sistemas-desenvolvimento.md", texto_skill)
                         if usa_composto else (pedido or ""))
        n_bytes = len(texto_efetivo.encode("utf-8"))
        api = ficha.get("api")
        if not api:
            cal = medicao.calibrar(raiz, proj, bot, "sem-api")
            return comum.saida("ok", f"nivel={cal['nivel']} bytes={n_bytes} custo_api=R$ 0.00")
        preco = cfg["api"]["precos_usd_por_milhao"].get(api["modelo"])
        if not preco:
            raise Recusado(f"modelo sem preço na configuração: {api['modelo']}")
        max_turns = 1
        if "--max-turns" in ficha["comando"]:
            idx = ficha["comando"].index("--max-turns")
            if idx + 1 < len(ficha["comando"]):
                max_turns = int(ficha["comando"][idx + 1])
        est = medicao.estimar_chamado_api(raiz, proj, bot, api["modelo"], n_bytes, max_turns, preco,
                                          cfg["api"]["cambio_brl_por_usd"])
        resumo = (f"nivel={est['nivel']} amostras={est['amostras']} tokens_1_volta=~{est['tokens_1_volta']}\n"
                  f"custo_1_volta_com_margem=R$ {est['custo_1_volta_brl']:.2f} | "
                  f"custo_{est['voltas_consideradas']}_voltas_com_margem=R$ {est['custo_multivoltas_brl']:.2f}")
        return comum.saida("ok", resumo)
    except Recusado as e:
        return comum.saida("erro", f"Recusado: {e}")


def destravar(raiz):
    """Força o encerramento de contêineres órfãos do portão e remove a trava."""
    return limpar(raiz, forcar=True)


def main(argv=None):
    raiz = Path(os.environ.get("AGENTES_RAIZ") or RAIZ_PADRAO)
    ap = argparse.ArgumentParser(prog="conteiner.py")
    sub = ap.add_subparsers(dest="acao", required=True)
    r = sub.add_parser("rodar")
    r.add_argument("--bot", required=True)
    r.add_argument("--projeto", required=True)
    r.add_argument("--pedido", required=True)
    r.add_argument("--destino")
    r.add_argument("--tempo-max", type=int)
    r.add_argument("--teto-brl", type=float)
    r.add_argument("--empacotar-alvos", nargs="*")
    r.add_argument("--insumo-telemetria", type=int, default=0)
    pr = sub.add_parser("promover")
    pr.add_argument("chamado_id")
    pr.add_argument("--destino", required=True)
    pr.add_argument("--sem-hash", action="store_true")
    e = sub.add_parser("estimar")
    e.add_argument("--bot", required=True)
    e.add_argument("--projeto", required=True)
    e.add_argument("--pedido", required=True)
    sub.add_parser("limpar")
    sub.add_parser("destravar")
    a = ap.parse_args(argv)
    if a.acao == "rodar":
        res = rodar(raiz, a.bot, a.pedido, a.projeto, destino=a.destino, tempo_max_s=a.tempo_max,
                    teto_brl=a.teto_brl, empacotar_alvos=a.empacotar_alvos,
                    insumo_telemetria=a.insumo_telemetria)
    elif a.acao == "promover":
        res = promover(raiz, a.chamado_id, a.destino, exigir_hash=not a.sem_hash)
    elif a.acao == "estimar":
        res = estimar(raiz, a.bot, a.pedido, a.projeto)
    elif a.acao == "destravar":
        res = destravar(raiz)
    else:
        res = limpar(raiz)
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
