"""Executor reutilizável do Hermes na GPU do Colab (SPEC §10, §13.3, D-012, D-021).

Permite rodar o Hermes Agent com modelo aberto (vLLM) numa máquina com GPU do Colab (ex.: G4, A100, H100, L4),
sem gastar R$ da API paga e sem consumir tokens do Antigravity ou do Claude, para qualquer projeto permitido:
1. Empacota o projeto permitido em modo leitura, cobrindo todo `.env` com arquivo vazio e escondendo estado interno;
2. Gera o script da VM do Colab com pulso por minuto (`/content/saida/PULSO`), `/content/projeto` somente leitura,
   servidor local vLLM (`127.0.0.1:8000/v1`), Hermes no commit oficial fixado (`750c82d8`, `-t file`), respeito a
   `AGENTES_PRAZO_S`, checagem determinística externa a cada tarefa (Anti-Goodhart) e gravação incremental de
   `/content/saida/MANIFESTO.json` com `sha256`;
3. Aciona exclusivamente o portão `cli/colab/colab.py` (nunca o `colab` direto) e extrai a entrega confirmada sem
   sobrescrever arquivos existentes nem permitir fuga de pasta.
"""
import base64
import io
import json
import os
import secrets
import shutil
import sys
import tarfile
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import comum  # noqa: E402
import medicao  # noqa: E402
from comum import Recusado  # noqa: E402
from colab import colab as portao_colab  # noqa: E402

PULAR_PASTAS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache"}
ESTADO_AGENTES = {Path("cli/registro.jsonl"), Path("cli/colab/estado"), Path("cli/conteiner/estado")}
COMMIT_HERMES_FIXADO = "750c82d8"
MODELO_PADRAO_GPU = "Qwen/Qwen2.5-Coder-32B-Instruct-AWQ"


def _eh_estado_interno(raiz, proj, caminho):
    if Path(proj).resolve() != Path(raiz).resolve():
        return False
    rel = Path(caminho).resolve().relative_to(Path(proj).resolve())
    return any(rel == e or e in rel.parents for e in ESTADO_AGENTES)


def empacotar_projeto(raiz, projeto, incluir_pastas=None, max_arquivo_bytes=512_000, max_total_bytes=8_000_000,
                      incluir_caminhos=None):
    """Empacota os arquivos permitidos de `projeto` em tar.gz base64 para montar em `/content/projeto` (só leitura)."""
    proj = comum.checar_projeto(raiz, projeto)
    permitidas = {p.strip("/\\") for p in incluir_pastas} if incluir_pastas else None
    caminhos = [str(p).strip("/\\").replace("\\", "/") for p in incluir_caminhos] if incluir_caminhos else None
    nomes = []
    soma = 0
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for pasta, subpastas, arquivos in os.walk(proj):
            subpastas[:] = sorted(s for s in subpastas if s not in PULAR_PASTAS)
            pasta_p = Path(pasta)
            if _eh_estado_interno(raiz, proj, pasta_p):
                subpastas[:] = []
                continue
            for arq in sorted(arquivos):
                p = pasta_p / arq
                if p.is_symlink() or not p.resolve().is_relative_to(proj) or _eh_estado_interno(raiz, proj, p):
                    continue
                rel = p.resolve().relative_to(proj).as_posix()
                if caminhos is not None and not any(rel == c or rel.startswith(c + "/") for c in caminhos):
                    continue
                if permitidas and rel.split("/", 1)[0] not in permitidas and "/" in rel:
                    continue
                eh_env = arq == ".env" or arq.startswith(".env.")
                dados = b"" if eh_env else p.read_bytes()
                if not eh_env and len(dados) > max_arquivo_bytes:
                    continue
                if soma + len(dados) > max_total_bytes:
                    raise Recusado(f"pacote do projeto excede a cota ({max_total_bytes} bytes): filtre com incluir_pastas")
                ti = tarfile.TarInfo(name=rel)
                ti.size = len(dados)
                ti.mode = 0o444
                tf.addfile(ti, io.BytesIO(dados))
                soma += len(dados)
                nomes.append(rel)
    return base64.b64encode(buf.getvalue()).decode("ascii"), nomes


MOLDE_SCRIPT_VM = r'''"""Runner gerado por cli/colab/hermes_colab.py — roda dentro da VM Linux descartável do Colab."""
import base64
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
from pathlib import Path

PACOTE_B64 = __PACOTE_B64__
TAREFAS = __TAREFAS__
MODELO = __MODELO__
COMMIT_HERMES = __COMMIT_HERMES__
MAX_TURNS = __MAX_TURNS__
TEXTO_SKILL = __TEXTO_SKILL__

INICIO = time.time()
PRAZO_S = int(os.environ.get("AGENTES_PRAZO_S") or 3600)
SAIDA = Path("/content/saida")
ARVORE = SAIDA / "arvore"
PROJETO = Path("/content/projeto")
SKILL_VM = Path("/content/agentes/teoria-sistemas-desenvolvimento.md")
SAIDA.mkdir(parents=True, exist_ok=True)
ARVORE.mkdir(parents=True, exist_ok=True)
SKILL_VM.parent.mkdir(parents=True, exist_ok=True)
SKILL_VM.write_text(TEXTO_SKILL, encoding="utf-8")
os.chmod(SKILL_VM, 0o444)

parar_pulso = threading.Event()


def autodesalocar_vm_colab(motivo, log_path="/content/saida/etapa.log"):
    addr = os.environ.get("TBE_RUNTIME_ADDR")
    try:
        with open(log_path, "a", encoding="utf-8") as lf:
            lf.write(f"\\n[WATCHDOG] Autodesalocando VM ({motivo}). TBE_RUNTIME_ADDR={bool(addr)}\\n")
            lf.flush()
    except Exception:
        pass
    if addr:
        try:
            req = urllib.request.Request(f"http://{addr}/unassign", method="POST")
            urllib.request.urlopen(req, timeout=5)
        except Exception:
            pass


def pulsar(vllm_proc_ref=None):
    stamp = Path("/content/saida/host_vivo.stamp")
    while not parar_pulso.is_set():
        agora = time.time()
        Path("/content/saida/PULSO").write_text(str(int(agora)), encoding="utf-8")
        print(f"[agentes-pulso] {int(agora - INICIO)}s / prazo {PRAZO_S}s", flush=True)
        if agora - INICIO >= PRAZO_S:
            autodesalocar_vm_colab("timeout_absoluto")
            break
        if stamp.is_file():
            try:
                ult_host = float(stamp.read_text(encoding="utf-8").strip())
                if agora - ult_host > 600:
                    autodesalocar_vm_colab("lease_host_expirado_600s")
                    break
            except Exception:
                pass
        parar_pulso.wait(60)


def sha256(arq):
    h = hashlib.sha256()
    with open(arq, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def gravar_manifesto(relatorio, fim=False):
    entrega = SAIDA / "entrega.tar.gz"
    with tarfile.open(entrega, "w:gz") as tf:
        for arq in sorted(ARVORE.rglob("*")):
            if arq.is_file() and not arq.is_symlink():
                tf.add(arq, arcname=arq.relative_to(ARVORE).as_posix())
    rel_arq = SAIDA / "relatorio_rodada.json"
    rel_arq.write_text(json.dumps(relatorio, ensure_ascii=False, indent=2), encoding="utf-8")
    etapa_log = SAIDA / "etapa.log"
    if not etapa_log.exists():
        etapa_log.write_text("", encoding="utf-8")
    itens = []
    for a in (entrega, rel_arq, etapa_log):
        itens.append({"caminho": f"/content/saida/{a.name}", "bytes": a.stat().st_size, "sha256": sha256(a)})
    (SAIDA / "MANIFESTO.json").write_text(
        json.dumps({"fim": bool(fim), "arquivos": itens}, ensure_ascii=False), encoding="utf-8"
    )


def preparar_projeto():
    if PROJETO.exists():
        shutil.rmtree(PROJETO, ignore_errors=True)
    PROJETO.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(base64.b64decode(PACOTE_B64)), mode="r:gz") as tf:
        for m in tf.getmembers():
            if m.isfile() and ".." not in Path(m.name).parts and not Path(m.name).is_absolute():
                alvo = PROJETO / m.name
                alvo.parent.mkdir(parents=True, exist_ok=True)
                alvo.write_bytes(tf.extractfile(m).read())
    subprocess.run(["chmod", "-R", "a-w", str(PROJETO)], check=True)


def _vram_disponivel_mib():
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=15,
        ).stdout.strip()
        if out:
            return int(float(out.splitlines()[0].strip()))
    except Exception:
        pass
    return 24576


def _ler_cauda_log(caminho="/content/saida/etapa.log", limite=2000):
    try:
        return Path(caminho).read_text(encoding="utf-8", errors="replace")[-limite:]
    except Exception:
        return ""


def _rodar_etapa(cmd, **kw):
    with open(SAIDA / "etapa.log", "a", encoding="utf-8") as lf:
        lf.write(f"\\n$ {' '.join(map(str, cmd))}\\n")
        lf.flush()
        return subprocess.run(cmd, stdout=lf, stderr=subprocess.STDOUT, **kw)


def instalar_e_subir_vllm(relatorio):
    relatorio["etapa"] = "pip_vllm_uv"
    gravar_manifesto(relatorio)
    _rodar_etapa([sys.executable, "-m", "pip", "install", "-q", "vllm", "uv"], check=True)
    if not Path("/opt/hermes-colab/.venv/bin/hermes").exists():
        relatorio["etapa"] = "uv_sync_hermes"
        gravar_manifesto(relatorio)
        if not Path("/opt/hermes-colab").exists():
            _rodar_etapa(["git", "clone", "--quiet", "https://github.com/NousResearch/hermes-agent.git",
                          "/opt/hermes-colab"], check=True)
            _rodar_etapa(["git", "-C", "/opt/hermes-colab", "checkout", COMMIT_HERMES], check=True)
        uv_bin = shutil.which("uv") or str(Path(sys.executable).resolve().parent / "uv")
        _rodar_etapa([uv_bin, "python", "install", "3.14"], check=True)
        _rodar_etapa([uv_bin, "sync", "--frozen", "--no-dev", "--python", "3.14"], cwd="/opt/hermes-colab", check=True)
    relatorio["etapa"] = "vllm_boot"
    gravar_manifesto(relatorio)
    vram_mib = _vram_disponivel_mib()
    max_len = "32768" if vram_mib >= 26000 else "16384"
    cmd_vllm = [sys.executable, "-m", "vllm.entrypoints.openai.api_server",
                "--host", "127.0.0.1", "--port", "8000", "--model", MODELO,
                "--max-model-len", max_len, "--max-num-seqs", "2", "--gpu-memory-utilization", "0.90",
                "--enable-auto-tool-choice", "--tool-call-parser", "hermes"]
    if vram_mib < 26000:
        cmd_vllm.append("--enforce-eager")
    log_fp = open(SAIDA / "etapa.log", "a", encoding="utf-8")
    proc = subprocess.Popen(cmd_vllm, stdout=log_fp, stderr=subprocess.STDOUT)
    for _ in range(180):
        if proc.poll() is not None:
            log_fp.close()
            cauda = _ler_cauda_log("/content/saida/etapa.log", 2000)
            raise RuntimeError(f"vLLM encerrou prematuramente (codigo {proc.returncode}): {cauda}")
        try:
            with urllib.request.urlopen("http://127.0.0.1:8000/v1/models", timeout=5) as r:
                if r.status == 200:
                    return proc
        except Exception:
            time.sleep(5)
    proc.terminate()
    log_fp.close()
    cauda = _ler_cauda_log("/content/saida/etapa.log", 2000)
    raise RuntimeError(f"vLLM não ficou pronto em http://127.0.0.1:8000/v1: {cauda}")


def main():
    t_pulso = threading.Thread(target=pulsar, daemon=True)
    t_pulso.start()
    relatorio = {"modelo": MODELO, "commit_hermes": COMMIT_HERMES, "etapa": "preparar_projeto", "resultados": []}
    vllm_proc = None
    try:
        gravar_manifesto(relatorio)
        preparar_projeto()
        vllm_proc = instalar_e_subir_vllm(relatorio)
        for t in TAREFAS:
            if time.time() - INICIO > max(60, PRAZO_S - 600):
                relatorio["parou_por_prazo"] = True
                break
            tid = str(t["id"])
            relatorio["etapa"] = f"tarefa:{tid}"
            gravar_manifesto(relatorio)
            arq_pedido = Path(f"/tmp/pedido_{tid}.txt")
            pedido_composto = (
                f"[PROTOCOLO OPERACIONAL OBRIGATÓRIO — cópia somente leitura em {SKILL_VM.as_posix()}]\n"
                "Aplique obrigatoriamente as 5 etapas abaixo durante o trabalho, respeitando estritamente o formato de "
                "resposta ou entrega exigido na seção TAREFA A EXECUTAR ao final.\n\n"
                f"{TEXTO_SKILL}\n\n=== TAREFA A EXECUTAR ===\n{t['pedido']}"
            )
            arq_pedido.write_text(pedido_composto, encoding="utf-8")
            amb = {
                "PATH": os.environ.get("PATH", ""),
                "HOME": f"/tmp/hermes_{tid}",
                "HERMES_HOME": f"/tmp/hermes_{tid}/.hermes",
                "HERMES_WRITE_SAFE_ROOT": str(ARVORE),
                "OPENAI_BASE_URL": "http://127.0.0.1:8000/v1",
                "OPENAI_API_KEY": "vllm-local",
            }
            Path(amb["HOME"]).mkdir(parents=True, exist_ok=True)
            hermes_bin = "/opt/hermes-colab/.venv/bin/hermes"
            cmd = [hermes_bin, "chat", "--query-file", str(arq_pedido), "--oneshot", "-Q",
                   "--provider", "openai", "-m", MODELO, "-t", "file",
                   "--max-turns", str(MAX_TURNS), "--ignore-user-config"]
            p = subprocess.run(cmd, cwd=str(PROJETO), env=amb, capture_output=True, text=True)
            ok = p.returncode == 0
            detalhe_checagem = None
            if ok and t.get("checagem"):
                chk = subprocess.run(t["checagem"], cwd=str(PROJETO), capture_output=True, text=True)
                ok = chk.returncode == 0
                detalhe_checagem = (chk.stdout + "\n" + chk.stderr).strip()[-1000:]
            saida_combinada = ((p.stdout or "") + "\n" + (p.stderr or "")).strip()
            if p.returncode != 0:
                cauda_vllm = _ler_cauda_log("/content/saida/etapa.log", 800)
                if cauda_vllm:
                    saida_combinada = (saida_combinada + "\n[etapa.log]\n" + cauda_vllm).strip()
            relatorio["resultados"].append({
                "id": tid,
                "ok": ok,
                "saida_codigo": p.returncode,
                "resumo": saida_combinada[-1500:],
                "checagem": detalhe_checagem,
            })
            shutil.rmtree(amb["HOME"], ignore_errors=True)
            arq_pedido.unlink(missing_ok=True)
            gravar_manifesto(relatorio)
            if not ok:
                break
        relatorio["etapa"] = "concluido"
        gravar_manifesto(relatorio, fim=True)
    except Exception as exc:
        relatorio["erro_fatal"] = str(exc)[-2000:]
        try:
            gravar_manifesto(relatorio, fim=True)
        except Exception:
            pass
        raise
    finally:
        parar_pulso.set()
        if vllm_proc is not None:
            vllm_proc.terminate()


if __name__ == "__main__":
    main()
'''


def gerar_script_vm(pacote_b64, tarefas, modelo=MODELO_PADRAO_GPU, commit_hermes=COMMIT_HERMES_FIXADO, max_turns=12,
                    texto_skill=None):
    if not tarefas or not isinstance(tarefas, list):
        raise Recusado("tarefas deve ser uma lista não vazia")
    if not texto_skill:
        texto_skill = comum.exigir_skill_sistemas(Path(__file__).resolve().parent.parent.parent)
    codigo = MOLDE_SCRIPT_VM
    trocas = {
        "__PACOTE_B64__": repr(str(pacote_b64)),
        "__TAREFAS__": repr(tarefas),
        "__MODELO__": repr(str(modelo)),
        "__COMMIT_HERMES__": repr(str(commit_hermes)),
        "__MAX_TURNS__": repr(int(max_turns)),
        "__TEXTO_SKILL__": repr(str(texto_skill)),
    }
    for k, v in trocas.items():
        codigo = codigo.replace(k, v)
    return codigo


def extrair_entrega(tar_caminho, destino):
    """Extrai `entrega.tar.gz` em `destino` bloqueando `..`/atalhos e sem sobrescrever arquivos existentes."""
    dest = Path(destino).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    gravados, recusados = [], []
    with tarfile.open(tar_caminho, mode="r:gz") as tf:
        for m in tf.getmembers():
            if not m.isfile():
                continue
            rel = PurePosixPath(m.name)
            if not rel.parts or ".." in rel.parts or rel.is_absolute() or "\\" in m.name or ":" in m.name:
                recusados.append(f"{m.name}: fora do destino")
                continue
            alvo = dest.joinpath(*rel.parts)
            if not alvo.resolve().is_relative_to(dest):
                recusados.append(f"{m.name}: fuga do destino")
                continue
            if alvo.exists() or alvo.is_symlink():
                recusados.append(f"{rel.as_posix()}: já existe; não sobrescrito")
                continue
            alvo.parent.mkdir(parents=True, exist_ok=True)
            alvo.write_bytes(tf.extractfile(m).read())
            gravados.append(str(alvo))
    return gravados, recusados


def indisponivel_para_fallback(resposta):
    """True somente quando o Colab recusou ou esgotou o tempo antes de entregar a máquina."""
    resumo_low = str((resposta or {}).get("resumo") or "").lower()
    return (resposta or {}).get("status") == "erro" and (
        "o colab não entregou a máquina" in resumo_low
        or "tempo esgotado ao alocar máquina" in resumo_low
    )


def avaliar_relatorio_rodada(arq_relatorio, tarefas_esperadas=None):
    """Validação sistemática e universal de relatorio_rodada.json para qualquer projeto.
    Devolve (status, problemas), onde status é 'ok', 'parcial' ou 'erro'."""
    arq = Path(arq_relatorio)
    if not arq.is_file():
        return "erro", ["relatorio_rodada.json não chegou da VM"]
    try:
        dados = json.loads(arq.read_text(encoding="utf-8"))
    except Exception as e:
        return "erro", [f"relatorio_rodada.json ilegível: {e}"]
    if not isinstance(dados, dict):
        return "erro", ["relatorio_rodada.json inválido"]
    problemas = []
    if dados.get("erro_fatal"):
        problemas.append(f"erro_fatal na VM: {str(dados['erro_fatal'])[:500]}")
    resultados = dados.get("resultados")
    if not isinstance(resultados, list) or not resultados:
        problemas.append("relatorio_rodada.json sem resultados de tarefas executadas")
        return "erro", problemas
    aprovadas = 0
    for item in resultados:
        if not isinstance(item, dict):
            problemas.append("item inválido em resultados")
            continue
        tid = str(item.get("id") or "?")
        if item.get("ok") is True:
            aprovadas += 1
        else:
            detalhe = str(item.get("checagem") or item.get("resumo") or f"saida_codigo={item.get('saida_codigo')}")
            problemas.append(f"tarefa {tid} falhou (código {item.get('saida_codigo')}): {detalhe[:400]}")
    if dados.get("parou_por_prazo"):
        problemas.append("execução interrompida preventivamente pelo prazo (AGENTES_PRAZO_S)")
    if tarefas_esperadas is not None and len(resultados) < int(tarefas_esperadas):
        problemas.append(f"executadas {len(resultados)} de {int(tarefas_esperadas)} tarefa(s) prevista(s)")
    if not problemas:
        return "ok", []
    if aprovadas > 0 and not dados.get("erro_fatal"):
        return "parcial", problemas
    return "erro", problemas


def executar_no_colab(raiz, projeto, destino, tarefas, gpu="G4", aprovado=False, incluir_pastas=None,
                      modelo=MODELO_PADRAO_GPU, max_turns=12, tempo_max_s=None, bot="hermes-colab",
                      incluir_caminhos=None):
    """Empacota `projeto`, chama o portão `colab.py` e extrai os arquivos confirmados em `destino`."""
    raiz = Path(raiz)
    try:
        texto_skill = comum.exigir_skill_sistemas(raiz)
        proj = comum.checar_projeto(raiz, projeto)
        if not Path(destino).resolve().is_relative_to(proj):
            comum.checar_projeto(raiz, destino)
        if gpu and not aprovado:
            raise Recusado("GPU, TPU ou high-mem exigem autorização explícita (--aprovado)")
        cfg_colab = json.loads((raiz / "cli/colab/config.json").read_text(encoding="utf-8"))
        restante = None
        if cfg_colab.get("teto_unidades_por_projeto"):
            restante = cfg_colab["teto_unidades_por_projeto"] - portao_colab.unidades_gastas(raiz, proj)
        tarefas_compostas = [
            {**t, "pedido": comum.compor_chamado_agente(
                t.get("pedido", ""), "/content/agentes/teoria-sistemas-desenvolvimento.md", texto_skill
            )}
            for t in (tarefas or [])
        ]
        if gpu is None:
            medicao.validar_viabilidade_colab(raiz, proj, tarefas_compostas, modelo=modelo, gpu=None,
                                              unidades_restantes=restante)
            fila_gpus = [None]
        else:
            fila_gpus = medicao.ordenar_gpus_viaveis(
                raiz, proj, tarefas_compostas, modelo=modelo,
                gpu_preferida=None if gpu == "auto" else gpu,
                unidades_restantes=restante,
            )
        b64, _ = empacotar_projeto(raiz, proj, incluir_pastas=incluir_pastas, incluir_caminhos=incluir_caminhos)
        codigo = gerar_script_vm(b64, tarefas, modelo=modelo, max_turns=max_turns, texto_skill=texto_skill)
    except Recusado as e:
        return comum.saida("erro", f"Recusado: {e}")

    # O portão colab.py exige que o script esteja dentro do projeto permitido; criamos e apagamos no fim.
    script_temp = proj / f"_agentes_hermes_colab_{secrets.token_hex(4)}.py"
    estagio = Path(destino) / f"_pacote_{secrets.token_hex(3)}"
    try:
        script_temp.write_text(codigo, encoding="utf-8")
        r = comum.saida("erro", "nenhuma GPU elegível respondeu")
        for gpu_atual in fila_gpus:
            r = portao_colab.rodar(
                raiz,
                bot=bot,
                projeto=proj,
                script=script_temp,
                gpu=gpu_atual,
                aprovado=aprovado,
                trazer=("/content/saida/entrega.tar.gz", "/content/saida/relatorio_rodada.json", "/content/saida/etapa.log"),
                destino=estagio,
                pedido=f"Hermes Colab ({modelo}): {len(tarefas)} tarefa(s)",
                tempo_max_s=tempo_max_s,
                assincrono=True,
            )
            if not indisponivel_para_fallback(r):
                break
        tar_local = estagio / "entrega.tar.gz"
        rel_local = estagio / "relatorio_rodada.json"
        if r.get("status") in ("ok", "parcial", "precisa_decisao"):
            st_rel, prob_rel = avaliar_relatorio_rodada(rel_local, tarefas_esperadas=len(tarefas))
            if tar_local.is_file() and st_rel in ("ok", "parcial"):
                gravados, recusados = extrair_entrega(tar_local, destino)
                tar_local.unlink(missing_ok=True)
                r["arquivos_alterados"] = gravados
                if recusados:
                    prob_rel = list(prob_rel) + list(recusados)
                    if st_rel == "ok":
                        st_rel = "parcial"
            else:
                r["arquivos_alterados"] = []
            if prob_rel:
                r["perguntas"] = list(r.get("perguntas") or []) + prob_rel
                r["resumo"] = ((r.get("resumo") or "").strip() + "\n" + "\n".join(prob_rel)).strip()
            if st_rel == "erro":
                r["status"] = "erro"
            elif st_rel == "parcial" and r.get("status") == "ok":
                r["status"] = "parcial"
        return r
    finally:
        script_temp.unlink(missing_ok=True)
        if estagio.exists() and not any(estagio.iterdir()):
            estagio.rmdir()
