"""Radiografia determinística de projetos e conferência de completude (SPEC §7.4, D-027).

Módulo universal de pré-desenvolvimento em Python puro (custo zero de IA e de GPU):
- `mapear`: fotografa 100% do disco real de qualquer projeto permitido (código, testes, esquemas,
  documentação, pastas paralelas, marcadores `TODO`/`FIXME`/`[ABERTO]` e pendências de `RETOMAR.md`),
  sempre ignorando `.git` e arquivos `.env*`;
- `conferir`: cruza um pacote já reunido contra 100% do disco real do projeto-alvo, revelando
  exatamente o que ficou fora da reunião (código, testes, frentes paralelas, pendências abertas e
  caminhos citados que não existem mais);
- `lotes`: fatia os insumos de um projeto parado em blocos <= `max_lote_bytes` compatíveis com a
  janela de contexto da GPU remota (`cli/colab/hermes_colab.py`).
"""
import argparse
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

RAIZ_PADRAO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import comum  # noqa: E402
from comum import Recusado  # noqa: E402

PULAR_PASTAS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", "dist", "build", ".next", ".nuxt",
}
ESTADO_AGENTES = {Path("cli/registro.jsonl"), Path("cli/colab/estado"), Path("cli/conteiner/estado")}

EXT_CODIGO = {".py", ".go", ".js", ".ts", ".tsx", ".jsx", ".rs", ".java", ".cs", ".rb", ".php", ".sh", ".ps1", ".sql", ".dart"}
EXT_DOC = {".md", ".txt", ".rst", ".adoc"}
EXT_TEXTO_REUNIDO = {".md", ".txt", ".json", ".yaml", ".yml"}
EXT_TEXTO_MARCADOR = EXT_CODIGO | EXT_DOC | {".json", ".yaml", ".yml", ".toml"}

RE_MARCADOR = re.compile(r"\b(TODO|FIXME|XXX)\b|\[ABERTO\]", re.IGNORECASE)
RE_CAMINHO_CITADO = re.compile(
    r"(?<![A-Za-z0-9_./-])([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+\.(?:py|go|js|ts|tsx|json|md|yml|yaml|ps1|sh|sql|dart|html|css))"
)


def _eh_env(nome: str) -> bool:
    return nome == ".env" or nome.startswith(".env.")


def _eh_estado_interno(raiz: Path, proj: Path, caminho: Path) -> bool:
    try:
        if proj.resolve() != raiz.resolve():
            return False
        rel = caminho.resolve().relative_to(proj.resolve())
        return any(rel == e or e in rel.parents for e in ESTADO_AGENTES)
    except Exception:
        return False


def _classificar_arquivo(rel_posix: str) -> str:
    p = Path(rel_posix)
    nome = p.name.lower()
    partes = [s.lower() for s in p.parts[:-1]]
    suf = p.suffix.lower()
    if nome.endswith(".schema.json"):
        return "esquema"
    if (any(pt in ("testes", "tests", "test", "__tests__") for pt in partes)
            or nome.startswith("test_") or nome.endswith("_test.py") or nome.endswith("_test.go")
            or nome.endswith(".spec.ts") or nome.endswith(".test.ts")):
        return "teste"
    if suf in EXT_CODIGO:
        return "codigo"
    if suf in EXT_DOC:
        return "doc"
    if suf in {".json", ".jsonl", ".yaml", ".yml", ".toml", ".csv", ".tsv"}:
        return "dados"
    return "outro"


def _extrair_itens_retomar(proj: Path) -> list[str]:
    arq = proj / "RETOMAR.md"
    if not arq.is_file():
        return []
    linhas = arq.read_text(encoding="utf-8", errors="replace").splitlines()
    itens = []
    em_aberto = False
    for linha in linhas:
        t = linha.strip()
        if re.match(r"^#{1,3}\s+", t):
            em_aberto = "aberto" in t.lower() or "pend" in t.lower() or "backlog" in t.lower()
            continue
        if em_aberto and re.match(r"^[-*]\s+", t):
            itens.append(re.sub(r"^[-*]\s+", "", t))
    return itens


def radiografar(raiz, projeto, max_bytes_marcador=200_000) -> dict:
    """Varre 100% do disco real de `projeto` sem acionar IA e sem ler `.env*`."""
    raiz = Path(raiz)
    if comum.pausado(raiz):
        raise Recusado("AGENTES está PAUSADO")
    proj = comum.checar_projeto(raiz, projeto)

    arquivos = []
    marcadores = []
    contagem = Counter()
    pastas_raiz = Counter()

    for pasta, subpastas, nomes in os.walk(proj):
        subpastas[:] = sorted(s for s in subpastas if s not in PULAR_PASTAS)
        pasta_p = Path(pasta)
        if _eh_estado_interno(raiz, proj, pasta_p):
            subpastas[:] = []
            continue
        for nome in sorted(nomes):
            if _eh_env(nome):
                continue
            p = pasta_p / nome
            if p.is_symlink():
                continue
            try:
                rp = p.resolve()
                if not rp.is_relative_to(proj) or _eh_estado_interno(raiz, proj, rp):
                    continue
                rel = rp.relative_to(proj).as_posix()
                tam = rp.stat().st_size
            except OSError:
                continue

            cat = _classificar_arquivo(rel)
            contagem[cat] += 1
            if "/" in rel:
                pastas_raiz[rel.split("/", 1)[0]] += 1
            arquivos.append({"caminho": rel, "categoria": cat, "bytes": tam})

            if tam <= max_bytes_marcador and p.suffix.lower() in EXT_TEXTO_MARCADOR and len(marcadores) < 400:
                try:
                    texto = rp.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                for num, linha in enumerate(texto.splitlines(), 1):
                    m = RE_MARCADOR.search(linha)
                    if m:
                        marcadores.append({
                            "caminho": rel,
                            "linha": num,
                            "tipo": m.group(0).upper(),
                            "trecho": linha.strip()[:160],
                        })
                        if len(marcadores) >= 400:
                            break

    itens_retomar = _extrair_itens_retomar(proj)
    return {
        "projeto": str(proj),
        "total_arquivos": len(arquivos),
        "contagem_por_categoria": dict(sorted(contagem.items())),
        "pastas_raiz": dict(sorted(pastas_raiz.items())),
        "arquivos": arquivos,
        "marcadores": marcadores,
        "itens_retomar": itens_retomar,
    }


def _ler_texto_reunido(caminho: Path, max_bytes_arquivo=1_500_000) -> str:
    if caminho.is_file():
        if _eh_env(caminho.name):
            return ""
        return caminho.read_text(encoding="utf-8", errors="replace")
    partes = []
    for pasta, subpastas, nomes in os.walk(caminho):
        subpastas[:] = sorted(s for s in subpastas if s not in PULAR_PASTAS)
        for nome in sorted(nomes):
            if _eh_env(nome):
                continue
            p = Path(pasta) / nome
            if p.is_symlink() or p.suffix.lower() not in EXT_TEXTO_REUNIDO:
                continue
            try:
                if p.stat().st_size > max_bytes_arquivo:
                    continue
                partes.append(p.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
    return "\n".join(partes)


def _eh_caminho_coberto(rel: str, texto_norm: str) -> bool:
    rel_l = rel.lower()
    if rel_l in texto_norm:
        return True
    nome = Path(rel).name.lower()
    if len(nome) >= 6 and nome not in {"readme.md", "index.py", "__init__.py", "main.py", "config.json"}:
        if nome in texto_norm:
            return True
    return False


def conferir(raiz, projeto, reunido) -> dict:
    """Cruza material já reunido (arquivo ou pasta permitida) contra 100% do disco real."""
    raiz = Path(raiz)
    mapa = radiografar(raiz, projeto)
    reunido_p = comum.checar_projeto(raiz, reunido)
    texto = _ler_texto_reunido(reunido_p)
    texto_norm = texto.replace("\\", "/").lower()

    reais = {a["caminho"]: a for a in mapa["arquivos"]}
    reais_lower = {k.lower() for k in reais}
    cobertos = []
    nao_cobertos_codigo = []
    nao_cobertos_testes = []
    nao_cobertos_esquemas = []
    nao_cobertos_docs = []
    pastas_com_cobertura = set()

    for a in mapa["arquivos"]:
        rel = a["caminho"]
        if _eh_caminho_coberto(rel, texto_norm):
            cobertos.append(rel)
            if "/" in rel:
                pastas_com_cobertura.add(rel.split("/", 1)[0])
        else:
            cat = a["categoria"]
            if cat == "codigo":
                nao_cobertos_codigo.append(rel)
            elif cat == "teste":
                nao_cobertos_testes.append(rel)
            elif cat == "esquema":
                nao_cobertos_esquemas.append(rel)
            elif cat == "doc":
                nao_cobertos_docs.append(rel)

    pastas_sem_cobertura = sorted(
        p for p in mapa["pastas_raiz"]
        if p not in pastas_com_cobertura and p.lower() not in texto_norm
    )

    citados_inexistentes = []
    for m in RE_CAMINHO_CITADO.finditer(texto.replace("\\", "/")):
        cand = m.group(1).lstrip("./")
        if cand.startswith(("http", "www", "content/", "saida/", "projeto/", "entrada/")):
            continue
        if cand.lower() not in reais_lower and cand not in citados_inexistentes:
            # Ignora caminhos internos do proprio pacote reunido quando ele vive em pasta separada
            if reunido_p.is_dir() and (reunido_p / cand).exists():
                continue
            citados_inexistentes.append(cand)

    pendencias_nao_cobertas = []
    for item in mapa["itens_retomar"]:
        chaves = re.findall(r"\b(?:K-\d{3}[a-z]?|AM-\d{4}|D-\d{3}|Sprint\s+\d+|[a-z0-9_]+\.py)\b", item, re.IGNORECASE)
        if chaves:
            if not any(c.lower() in texto_norm for c in chaves):
                pendencias_nao_cobertas.append(item)
        else:
            palavras = [w.lower() for w in re.findall(r"[A-Za-zÀ-ÿ0-9_-]{6,}", item)[:4]]
            if palavras and not all(w in texto_norm for w in palavras):
                pendencias_nao_cobertas.append(item)

    return {
        "projeto": mapa["projeto"],
        "reunido": str(reunido_p),
        "total_arquivos": mapa["total_arquivos"],
        "contagem_por_categoria": mapa["contagem_por_categoria"],
        "cobertos": cobertos,
        "nao_cobertos_codigo": nao_cobertos_codigo,
        "nao_cobertos_testes": nao_cobertos_testes,
        "nao_cobertos_esquemas": nao_cobertos_esquemas,
        "nao_cobertos_docs": nao_cobertos_docs,
        "pastas_sem_cobertura": pastas_sem_cobertura,
        "citados_inexistentes": citados_inexistentes[:100],
        "itens_retomar_total": len(mapa["itens_retomar"]),
        "pendencias_retomar_nao_cobertas": pendencias_nao_cobertas,
        "marcadores_total": len(mapa["marcadores"]),
        "marcadores_amostra": mapa["marcadores"][:30],
    }


def montar_lotes(raiz, projeto, max_lote_bytes=18_000, categorias=("codigo", "teste", "esquema", "doc")) -> list[dict]:
    """Fatia os arquivos relevantes de um projeto parado em lotes <= `max_lote_bytes` para a GPU."""
    if max_lote_bytes < 1024:
        raise Recusado("max_lote_bytes deve ser >= 1024")
    mapa = radiografar(raiz, projeto)
    proj = Path(mapa["projeto"])
    lotes = []
    atual = {"lote": 1, "bytes": 0, "itens": []}

    for a in mapa["arquivos"]:
        if a["categoria"] not in categorias:
            continue
        p = proj / a["caminho"]
        try:
            raw = p.read_bytes()
        except OSError:
            continue
        if len(raw) <= max_lote_bytes:
            if atual["itens"] and atual["bytes"] + len(raw) > max_lote_bytes:
                lotes.append(atual)
                atual = {"lote": len(lotes) + 1, "bytes": 0, "itens": []}
            atual["itens"].append({"caminho": a["caminho"], "categoria": a["categoria"], "parte": 1, "bytes": len(raw)})
            atual["bytes"] += len(raw)
        else:
            for idx, off in enumerate(range(0, len(raw), max_lote_bytes), 1):
                tam = min(max_lote_bytes, len(raw) - off)
                if atual["itens"]:
                    lotes.append(atual)
                    atual = {"lote": len(lotes) + 1, "bytes": 0, "itens": []}
                atual["itens"].append({
                    "caminho": a["caminho"], "categoria": a["categoria"],
                    "parte": idx, "offset": off, "bytes": tam,
                })
                atual["bytes"] = tam
                lotes.append(atual)
                atual = {"lote": len(lotes) + 1, "bytes": 0, "itens": []}

    if atual["itens"]:
        lotes.append(atual)
    return lotes


def main(argv=None):
    raiz = Path(os.environ.get("AGENTES_RAIZ") or RAIZ_PADRAO)
    ap = argparse.ArgumentParser(prog="radiografia.py")
    sub = ap.add_subparsers(dest="acao", required=True)

    m = sub.add_parser("mapear")
    m.add_argument("--projeto", required=True)
    m.add_argument("--json-saida")

    c = sub.add_parser("conferir")
    c.add_argument("--projeto", required=True)
    c.add_argument("--reunido", required=True)
    c.add_argument("--json-saida")

    l = sub.add_parser("lotes")
    l.add_argument("--projeto", required=True)
    l.add_argument("--max-bytes", type=int, default=18_000)
    l.add_argument("--json-saida")

    a = ap.parse_args(argv)
    try:
        alterados = []
        if a.acao == "mapear":
            dados = radiografar(raiz, a.projeto)
            cat = dados["contagem_por_categoria"]
            resumo = (
                f"arquivos={dados['total_arquivos']} codigo={cat.get('codigo', 0)} teste={cat.get('teste', 0)} "
                f"esquema={cat.get('esquema', 0)} doc={cat.get('doc', 0)}\n"
                f"pastas_raiz={len(dados['pastas_raiz'])} marcadores={len(dados['marcadores'])} "
                f"itens_retomar={len(dados['itens_retomar'])}"
            )
        elif a.acao == "conferir":
            dados = conferir(raiz, a.projeto, a.reunido)
            resumo = (
                f"cobertos={len(dados['cobertos'])}/{dados['total_arquivos']} | "
                f"fora_codigo={len(dados['nao_cobertos_codigo'])} fora_testes={len(dados['nao_cobertos_testes'])}\n"
                f"pastas_sem_cobertura={len(dados['pastas_sem_cobertura'])} "
                f"pendencias_retomar_fora={len(dados['pendencias_retomar_nao_cobertas'])} "
                f"citados_inexistentes={len(dados['citados_inexistentes'])}"
            )
        else:
            dados = {"lotes": montar_lotes(raiz, a.projeto, max_lote_bytes=a.max_bytes)}
            resumo = f"lotes={len(dados['lotes'])} max_bytes={a.max_bytes}"

        if a.json_saida:
            destino = comum.checar_projeto(raiz, Path(a.json_saida).parent) / Path(a.json_saida).name
            if destino.exists():
                raise Recusado(f"arquivo de saída já existe e não será sobrescrito: {destino}")
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
            alterados.append(str(destino))

        r = comum.saida("ok", resumo, arquivos_alterados=alterados)
    except Recusado as e:
        r = comum.saida("erro", f"Recusado: {e}")

    print(json.dumps(r, ensure_ascii=False))
    return 0 if r["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
