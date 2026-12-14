"""Verificador formal Lean 4 + Std do AGENTES (Princípio e Conclusão, offline e sem rede).

Opera em contêiner Docker isolado (--network none, --read-only, usuário não-root):
- validar-principio: compila o contrato no kernel Lean 4, proíbe sorry/native_decide/axiomas
  customizados via `#print axioms`, exige testemunha_positiva e testemunha_negativa, e
  congela o sha256 do contrato em `principio_lean.json`.
- verificar-conclusao: confere o sha256 congelado do contrato e executa o oráculo Lean
  (`verificarJson`) sobre os artefatos estruturados entregues em /saida.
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
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import comum  # noqa: E402
from comum import Recusado  # noqa: E402

RAIZ_PADRAO = Path(__file__).resolve().parent.parent
AXIOMAS_PADRAO = {"propext", "Quot.sound", "Classical.choice"}


def _cfg(raiz):
    return json.loads((Path(raiz) / "cli/conteiner/config.json").read_text(encoding="utf-8"))


def _sha256(caminho):
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def _dentro(filho, pai):
    try:
        Path(filho).resolve().relative_to(Path(pai).resolve())
        return True
    except ValueError:
        return False


def _imagem_lean(cfg):
    img = str(cfg.get("imagem_lean") or "")
    if not (img.startswith("sha256:") and len(img) == 71 and all(c in "0123456789abcdef" for c in img[7:])):
        raise Recusado(f"imagem_lean sem digest sha256 fixado: {img!r}")
    return img


def _rodar_docker_lean(cfg, img, pasta_trabalho, script_sh, timeout_s=120):
    uid = cfg["usuario"].split(":")[0]
    mb = cfg.get("tmpfs_mb", 512)
    nome = f"ag-lean-{secrets.token_hex(4)}"
    cmd = [
        *cfg["docker"], "run", "--rm", "--init", "--name", nome, "--label", "agentes=1",
        "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--network", "none",
        "--pids-limit", str(cfg["pids"]), "--memory", cfg["memoria"], "--cpus", str(cfg["cpus"]),
        "--user", cfg["usuario"],
        "--tmpfs", f"/tmp:rw,size={mb}m,uid={uid}",
        "-e", "HOME=/tmp",
        "-e", "LEAN_PATH=/tmp",
        "--mount", f"type=bind,source={Path(pasta_trabalho).resolve()},target=/trabalho,readonly",
        "--entrypoint", "sh", img, "-c", script_sh,
    ]
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout_s)


def _extrair_declaracoes(texto_lean):
    nomes = re.findall(r"^\s*(?:private\s+|protected\s+)?(?:theorem|lemma|def)\s+([A-Za-z_][A-Za-z0-9_']*)",
                       texto_lean, re.M)
    vistos, unicos = set(), []
    for n in nomes:
        if n not in vistos:
            vistos.add(n)
            unicos.append(n)
    return unicos


def _axiomas_invalidos(saida_lean):
    problemas = []
    if re.search(r"\bsorryAx\b|declaration uses ['\"]sorry['\"]", saida_lean):
        problemas.append("uso proibido de sorry / sorryAx")
    if "ofReduceBool" in saida_lean or "trustCompiler" in saida_lean:
        problemas.append("uso proibido de native_decide (expande base confiável)")
    for m in re.finditer(r"depends on axioms:\s*\[([^\]]*)\]", saida_lean):
        itens = [x.strip() for x in m.group(1).split(",") if x.strip()]
        extras = [x for x in itens if x not in AXIOMAS_PADRAO]
        if extras:
            problemas.append(f"axioma(s) não padrão detectado(s): {', '.join(extras)}")
    return problemas


def validar_principio(raiz, projeto, contrato, saida_manifesto=None):
    """Compila `contrato` no kernel Lean 4 offline, proíbe atalhos e congela sha256."""
    raiz = Path(raiz)
    try:
        if comum.pausado(raiz):
            raise Recusado("AGENTES está PAUSADO")
        proj = comum.checar_projeto(raiz, projeto)
        arq = Path(contrato).resolve()
        if not arq.is_file() or arq.suffix != ".lean":
            raise Recusado(f"contrato .lean inválido: {arq}")
        if not _dentro(arq, proj):
            raise Recusado("contrato fora do projeto permitido")
        manifesto_dest = Path(saida_manifesto).resolve() if saida_manifesto else (proj / "principio_lean.json")
        if not _dentro(manifesto_dest, proj):
            raise Recusado("manifesto fora do projeto permitido")
        cfg = _cfg(raiz)
        img = _imagem_lean(cfg)
        texto = arq.read_text(encoding="utf-8")
        if re.search(r"^\s*axiom\b", texto, re.M):
            raise Recusado("declaração `axiom` customizada é proibida no contrato")
        decls = _extrair_declaracoes(texto)
        audit_linhas = [
            "import ContratoPrincipio",
            "#check @testemunha_positiva",
            "#check @testemunha_negativa",
            *(f"#print axioms {n}" for n in decls),
        ]
        temp = Path(tempfile.mkdtemp(prefix="agentes_lean_p_"))
        try:
            (temp / "ContratoPrincipio.lean").write_text(texto, encoding="utf-8")
            (temp / "AuditPrincipio.lean").write_text("\n".join(audit_linhas) + "\n", encoding="utf-8")
            sh = "lean -o /tmp/ContratoPrincipio.olean /trabalho/ContratoPrincipio.lean && lean /trabalho/AuditPrincipio.lean"
            p = _rodar_docker_lean(cfg, img, temp, sh)
        finally:
            shutil.rmtree(temp, ignore_errors=True)
        saida_comb = (p.stdout + "\n" + p.stderr).strip()
        if p.returncode != 0:
            return comum.saida("erro", f"falha no kernel Lean 4:\n{saida_comb[-1200:]}")
        probs = _axiomas_invalidos(saida_comb)
        if probs:
            return comum.saida("erro", "; ".join(probs))
        digest = _sha256(arq)
        manifesto_dest.parent.mkdir(parents=True, exist_ok=True)
        manifesto_dest.write_text(
            json.dumps({"contrato": str(arq), "sha256": digest, "imagem_lean": img}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return comum.saida("ok", f"contrato Lean validado no kernel (sha256={digest[:12]})",
                           arquivos_alterados=[str(manifesto_dest)])
    except Recusado as e:
        return comum.saida("erro", f"Recusado: {e}")


def verificar_conclusao(raiz, projeto, manifesto, artefatos):
    """Confere sha256 congelado do princípio e executa o oráculo Lean (`verificarJson`) nos artefatos."""
    raiz = Path(raiz)
    try:
        if comum.pausado(raiz):
            raise Recusado("AGENTES está PAUSADO")
        proj = comum.checar_projeto(raiz, projeto)
        man_arq = Path(manifesto).resolve()
        if not man_arq.is_file() or not _dentro(man_arq, proj):
            raise Recusado(f"manifesto inválido ou fora do projeto: {man_arq}")
        dados = json.loads(man_arq.read_text(encoding="utf-8"))
        contrato = Path(dados["contrato"]).resolve()
        if not contrato.is_file() or not _dentro(contrato, proj):
            raise Recusado("contrato do manifesto ausente ou fora do projeto")
        if _sha256(contrato) != dados.get("sha256"):
            return comum.saida("erro", "contrato alterado após o princípio: sha256 não confere")
        if not artefatos:
            raise Recusado("informe ao menos um artefato para verificar")
        caminhos = []
        for a in artefatos:
            pa = Path(a).resolve()
            if not pa.is_file() or not _dentro(pa, proj):
                raise Recusado(f"artefato inválido ou fora do projeto: {pa}")
            caminhos.append(pa)
        cfg = _cfg(raiz)
        img = _imagem_lean(cfg)
        temp = Path(tempfile.mkdtemp(prefix="agentes_lean_c_"))
        try:
            (temp / "ContratoPrincipio.lean").write_text(contrato.read_text(encoding="utf-8"), encoding="utf-8")
            (temp / "artefatos").mkdir()
            itens_driver = []
            for idx, pa in enumerate(caminhos):
                copia = temp / "artefatos" / f"{idx}_{pa.name}"
                copia.write_bytes(pa.read_bytes())
                itens_driver.append(f'({json.dumps(pa.name)}, "/trabalho/artefatos/{copia.name}")')
            driver = (
                "import ContratoPrincipio\n"
                "def main : IO UInt32 := do\n"
                f"  let itens : List (String × String) := [{', '.join(itens_driver)}]\n"
                "  let mut falhas : Nat := 0\n"
                "  for (nome, cam) in itens do\n"
                "    let txt ← IO.FS.readFile cam\n"
                "    if verificarJson txt then\n"
                "      IO.println s!\"PASS:{nome}\"\n"
                "    else\n"
                "      IO.println s!\"FAIL:{nome}\"\n"
                "      falhas := falhas + 1\n"
                "  return if falhas == 0 then 0 else 1\n"
            )
            (temp / "OraculoExec.lean").write_text(driver, encoding="utf-8")
            sh = "lean -o /tmp/ContratoPrincipio.olean /trabalho/ContratoPrincipio.lean && lean --run /trabalho/OraculoExec.lean"
            p = _rodar_docker_lean(cfg, img, temp, sh)
        finally:
            shutil.rmtree(temp, ignore_errors=True)
        saida_comb = (p.stdout + "\n" + p.stderr).strip()
        if p.returncode != 0:
            reprovados = [l.split(":", 1)[1] for l in p.stdout.splitlines() if l.startswith("FAIL:")]
            detalhe = f"reprovado pelo oráculo Lean: {', '.join(reprovados)}" if reprovados else saida_comb[-1200:]
            return comum.saida("erro", detalhe)
        return comum.saida("ok", f"{len(caminhos)} artefato(s) verificados pelo oráculo Lean")
    except Recusado as e:
        return comum.saida("erro", f"Recusado: {e}")


def main(argv=None):
    raiz = Path(os.environ.get("AGENTES_RAIZ") or RAIZ_PADRAO)
    ap = argparse.ArgumentParser(prog="lean_verificador.py")
    sub = ap.add_subparsers(dest="acao", required=True)
    vp = sub.add_parser("validar-principio")
    vp.add_argument("--projeto", required=True)
    vp.add_argument("--contrato", required=True)
    vp.add_argument("--saida-manifesto")
    vc = sub.add_parser("verificar-conclusao")
    vc.add_argument("--projeto", required=True)
    vc.add_argument("--manifesto", required=True)
    vc.add_argument("--artefato", action="append", required=True)
    a = ap.parse_args(argv)
    if a.acao == "validar-principio":
        res = validar_principio(raiz, a.projeto, a.contrato, saida_manifesto=a.saida_manifesto)
    else:
        res = verificar_conclusao(raiz, a.projeto, a.manifesto, a.artefato)
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
