"""Regras comuns a todos os CLIs do AGENTES (SPEC §7.3, §7.4, §9.3, §9.4)."""
import json
from datetime import datetime
from pathlib import Path

STATUS = ("ok", "parcial", "erro", "precisa_decisao")
CAMPOS_SAIDA = ("status", "resumo", "proposta", "arquivos_alterados", "perguntas", "proximo_passo")
CAMPOS_REGISTRO = (
    "data", "ambiente", "bot", "projeto", "tempo", "pedido_resumo", "comando", "versao",
    "modelo", "duracao_s", "status", "arquivos_alterados", "cota_antes", "cota_depois", "taxa_hora", "aceito",
    "minutos_poupados", "observacao", "custo_brl", "tokens_entrada", "tokens_saida",
    "bytes_entrada", "requisicoes",
)
OBRIGATORIOS = ("ambiente", "bot", "projeto", "status")
CREDENCIAIS = (".ssh", ".claude", ".gemini", ".config/colab-cli", ".aws", ".azure")
MAX_RESUMO_BYTES = 4096
SKILL_SISTEMAS_REL = Path("bots/google/plugin/skills/teoria-sistemas-desenvolvimento/SKILL.md")
MARCAS_SKILL_SISTEMAS = (
    "Etapa 1", "Etapa 2", "Etapa 3", "Etapa 4", "Etapa 5",
    "Snowden", "Meadows", "Ashby", "Klein", "Goodhart",
)


def exigir_skill_sistemas(raiz):
    """Garante que o protocolo operacional de engenharia sistêmica existe e está íntegro antes de abrir portão (D-025)."""
    arq = Path(raiz) / SKILL_SISTEMAS_REL
    if not arq.is_file():
        raise Recusado(f"protocolo obrigatório ausente: {SKILL_SISTEMAS_REL.as_posix()}")
    texto = arq.read_text(encoding="utf-8").strip()
    faltando = [m for m in MARCAS_SKILL_SISTEMAS if m not in texto]
    if faltando:
        raise Recusado(f"protocolo {SKILL_SISTEMAS_REL.as_posix()} incompleto; faltam: {', '.join(faltando)}")
    return texto


def compor_chamado_agente(pedido, caminho_skill_ambiente, texto_skill):
    """Injeta obrigatoriamente o protocolo de engenharia sistêmica antes da tarefa entregue ao bot agente."""
    return (
        f"[PROTOCOLO OPERACIONAL OBRIGATÓRIO — cópia somente leitura em {caminho_skill_ambiente}]\n"
        "Aplique obrigatoriamente as 5 etapas abaixo durante o trabalho, respeitando estritamente o formato de "
        "resposta ou entrega exigido na seção TAREFA A EXECUTAR ao final.\n\n"
        f"{texto_skill}\n\n"
        "=== TAREFA A EXECUTAR ===\n"
        f"{pedido or ''}"
    )


class Recusado(Exception):
    pass


def pausado(raiz):
    return (Path(raiz) / "PAUSADO").exists()


def _dentro(filho, pai):
    try:
        filho.relative_to(pai)
        return True
    except ValueError:
        return False


def checar_projeto(raiz, caminho):
    alvo = Path(caminho).resolve()
    casa = Path.home().resolve()
    for c in CREDENCIAIS:
        if _dentro(alvo, (casa / c).resolve()):
            raise Recusado(f"pasta de credenciais: {alvo}")
    dados = json.loads((Path(raiz) / "cli" / "projetos.json").read_text(encoding="utf-8"))
    for ex in dados.get("excluidos", []):
        if _dentro(alvo, Path(ex).resolve()):
            raise Recusado(f"projeto excluído: {alvo}")
    if not any(_dentro(alvo, Path(p).resolve()) for p in dados.get("permitidos", [])):
        raise Recusado(f"projeto fora da lista de permitidos: {alvo}")
    return alvo


def validar_saida(d):
    erros = []
    if not isinstance(d, dict):
        return ["saída não é um objeto"]
    if set(d) != set(CAMPOS_SAIDA):
        erros.append(f"campos esperados {CAMPOS_SAIDA}, veio {sorted(d)}")
    if d.get("status") not in STATUS:
        erros.append(f"status inválido: {d.get('status')!r}")
    for k in ("resumo", "proposta", "proximo_passo"):
        if k in d and not isinstance(d[k], str):
            erros.append(f"{k} deve ser texto")
    if isinstance(d.get("resumo"), str) and len(d["resumo"].splitlines()) > 5:
        erros.append("resumo com mais de 5 linhas")
    if isinstance(d.get("resumo"), str) and len(d["resumo"].encode("utf-8")) > MAX_RESUMO_BYTES:
        erros.append(f"resumo com mais de {MAX_RESUMO_BYTES} bytes")
    for k in ("arquivos_alterados", "perguntas"):
        if k in d and not (isinstance(d[k], list) and all(isinstance(x, str) for x in d[k])):
            erros.append(f"{k} deve ser lista de textos")
    return erros


def _cortar_utf8(texto, limite_bytes):
    b = texto.encode("utf-8")
    if len(b) <= limite_bytes:
        return texto
    return b[-limite_bytes:].decode("utf-8", errors="ignore")


def saida(status, resumo, proposta="", arquivos_alterados=(), perguntas=(), proximo_passo=""):
    linhas = [l for l in str(resumo).splitlines() if l.strip()][-5:]
    texto = _cortar_utf8("\n".join(linhas), MAX_RESUMO_BYTES)
    return {
        "status": status,
        "resumo": texto,
        "proposta": proposta,
        "arquivos_alterados": list(arquivos_alterados),
        "perguntas": list(perguntas),
        "proximo_passo": proximo_passo,
    }


def registrar(raiz, **campos):
    desconhecidos = set(campos) - set(CAMPOS_REGISTRO)
    if desconhecidos:
        raise ValueError(f"campos desconhecidos no registro: {sorted(desconhecidos)}")
    faltam = [c for c in OBRIGATORIOS if not campos.get(c)]
    if faltam:
        raise ValueError(f"campos obrigatórios faltando: {faltam}")
    linha = {c: campos.get(c) for c in CAMPOS_REGISTRO}
    linha["data"] = linha["data"] or datetime.now().astimezone().isoformat(timespec="seconds")
    if linha["pedido_resumo"]:
        linha["pedido_resumo"] = str(linha["pedido_resumo"])[:120]
    caminho = Path(raiz) / "cli" / "registro.jsonl"
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with open(caminho, "a", encoding="utf-8") as f:
        f.write(json.dumps(linha, ensure_ascii=False) + "\n")
    return linha
