"""Medição contínua em 3 níveis, trava pré-voo e diagnóstico acionável (SPEC §7.3, D-025).

Aprende continuamente a partir dos trabalhos reais gravados em `cli/registro.jsonl` (custo zero de IA):
1. Nível 1 (`projeto+bot`, margem 1.20): métrica específica medida no próprio projeto e perfil de trabalho;
2. Nível 2 (`bot_geral`, margem 1.30): aprendizado herdado do mesmo perfil de trabalho/modelo em projetos anteriores;
3. Nível 3 (`fisico_base`, margem 1.35): limites físicos de fábrica do modelo e da placa aceleradora.

Impede execuções inviáveis em 0 segundos (como ligar GPU remota para pedido que excede a janela de contexto do modelo)
e prescreve, quando um limite é atingido, o orçamento necessário com margem para concluir 100% do trabalho sem reduzi-lo.
"""
import json
import re
from pathlib import Path
from statistics import median

import comum
from comum import Recusado

LIMITES_MODELOS = {
    "gemini-3.5-flash-lite": {"max_entrada": 1_000_000, "max_saida": 65_535, "tokens_por_byte": 0.28, "saida_base": 4_000},
    "gemini-4-hydrogen": {"max_entrada": 1_000_000, "max_saida": 65_535, "tokens_por_byte": 0.28, "saida_base": 8_500},
    "gemini-4-carbon": {"max_entrada": 1_000_000, "max_saida": 65_535, "tokens_por_byte": 0.28, "saida_base": 16_000},
    "Qwen/Qwen2.5-Coder-32B-Instruct-AWQ": {
        "max_contexto": 32_768, "reserva_saida": 4_096, "tokens_por_byte": 0.29, "preparo_s": 540, "tokens_s": 35,
        "vram_min_gb": 24.0,
    },
    "Qwen/Qwen2.5-14B-Instruct-AWQ": {
        "max_contexto": 32_768, "reserva_saida": 4_096, "tokens_por_byte": 0.29, "preparo_s": 420, "tokens_s": 55,
        "vram_min_gb": 22.0,
    },
}
MODELO_ABERTO_PADRAO = {
    "max_contexto": 32_768, "reserva_saida": 4_096, "tokens_por_byte": 0.29, "preparo_s": 540, "tokens_s": 30,
    "vram_min_gb": 24.0,
}
MODELO_API_PADRAO = {"max_entrada": 1_000_000, "max_saida": 65_535, "tokens_por_byte": 0.28, "saida_base": 8_000}
TAXA_PLACA_BASE = {"T4": 1.96, "L4": 2.73, "A100": 6.80, "G4": 8.50, "H100": 11.80}
VRAM_PLACA_GB = {"T4": 14.5, "L4": 22.1, "G4": 24.0, "A100": 39.2, "H100": 78.0}
PESOS_MODELO_GB = {
    "Qwen/Qwen2.5-14B-Instruct-AWQ": 10.8,
    "Qwen/Qwen2.5-Coder-32B-Instruct-AWQ": 18.2,
}


def estimar_vram_runtime_gb(modelo, max_model_len=16384, max_num_seqs=2):
    """Equação física de VRAM: pesos + KV cache(contexto, seqs) + ativação + 1,0 GB CUDA."""
    base = LIMITES_MODELOS.get(modelo, MODELO_ABERTO_PADRAO)
    pesos = PESOS_MODELO_GB.get(modelo, float(base.get("vram_min_gb", 22.0)) * 0.8)
    kv_gb = (max_model_len / 16384.0) * (1.4 + 0.35 * max(1, int(max_num_seqs)))
    ativacao_gb = 0.5 + 0.25 * max(1, int(max_num_seqs))
    return round(pesos + kv_gb + ativacao_gb + 1.0, 2)


def _linhas_registro(raiz):
    arq = Path(raiz) / "cli/registro.jsonl"
    if not arq.is_file():
        return []
    out = []
    for l in arq.read_text(encoding="utf-8").splitlines():
        if not l.strip():
            continue
        try:
            out.append(json.loads(l))
        except Exception:
            continue
    return out


def _mesmo_caminho(a, b):
    try:
        return Path(a).resolve() == Path(b).resolve()
    except Exception:
        return str(a) == str(b)


def _extrair_amostras(linhas):
    tpb, saidas, voltas = [], [], []
    for d in linhas:
        te = d.get("tokens_entrada")
        ts = d.get("tokens_saida")
        be = d.get("bytes_entrada")
        req = max(1, int(d.get("requisicoes") or 1))
        if isinstance(te, (int, float)) and te > 0:
            voltas.append(req)
            if isinstance(be, (int, float)) and be > 0:
                razao = float(te) / (float(be) * req)
                if 0.05 <= razao <= 1.20:
                    tpb.append(razao)
        if isinstance(ts, (int, float)) and ts > 0 and d.get("status") in ("ok", "parcial"):
            saidas.append(float(ts))
    return tpb, saidas, voltas


def calibrar(raiz, projeto, bot, modelo):
    """Retorna a métrica calibrada em 3 níveis (projeto+bot -> bot_geral -> fisico_base)."""
    base = LIMITES_MODELOS.get(modelo) or (MODELO_API_PADRAO if str(modelo).startswith("gemini") else MODELO_ABERTO_PADRAO)
    linhas = _linhas_registro(raiz)

    do_modelo_bot = [d for d in linhas if d.get("bot") == bot and d.get("modelo") == modelo
                     and (d.get("tokens_entrada") or 0) > 0]
    do_projeto = [d for d in do_modelo_bot if _mesmo_caminho(d.get("projeto", ""), projeto)]

    tpb1, sa1, vo1 = _extrair_amostras(do_projeto)
    if tpb1 or sa1:
        return {
            "nivel": "projeto+bot",
            "amostras": len(do_projeto),
            "margem": 1.20,
            "tokens_por_byte": round(median(tpb1), 4) if tpb1 else base["tokens_por_byte"],
            "saida_estimada_tokens": int(median(sa1)) if sa1 else base.get("saida_base", 6_000),
            "voltas_tipicas": int(round(median(vo1))) if vo1 else 1,
        }

    tpb2, sa2, vo2 = _extrair_amostras(do_modelo_bot)
    if tpb2 or sa2:
        return {
            "nivel": "bot_geral",
            "amostras": len(do_modelo_bot),
            "margem": 1.30,
            "tokens_por_byte": round(median(tpb2), 4) if tpb2 else base["tokens_por_byte"],
            "saida_estimada_tokens": int(median(sa2)) if sa2 else base.get("saida_base", 6_000),
            "voltas_tipicas": int(round(median(vo2))) if vo2 else 1,
        }

    return {
        "nivel": "fisico_base",
        "amostras": 0,
        "margem": 1.35,
        "tokens_por_byte": base["tokens_por_byte"],
        "saida_estimada_tokens": base.get("saida_base", 6_000),
        "voltas_tipicas": 1,
    }


def taxa_hora_placa(raiz, gpu):
    """Usa taxa real medida no registro quando disponível, ou a referência física da placa."""
    if not gpu:
        return 0.08
    taxas = [float(d["taxa_hora"]) for d in _linhas_registro(raiz)
             if d.get("ambiente") == "colab" and d.get("taxa_hora")]
    if gpu == "L4" and taxas:
        l4 = [t for t in taxas if 2.0 <= t <= 3.5]
        if l4:
            return round(median(l4), 2)
    return TAXA_PLACA_BASE.get(gpu, 8.50)


def validar_viabilidade_colab(raiz, projeto, tarefas, modelo, gpu="G4", unidades_restantes=None):
    """Trava pré-voo em 0 segundos antes de ligar qualquer máquina no Colab."""
    lim = LIMITES_MODELOS.get(modelo, MODELO_ABERTO_PADRAO)
    cal = calibrar(raiz, projeto, "hermes-colab", modelo)
    max_ctx = lim.get("max_contexto", 32_768)
    reserva = lim.get("reserva_saida", 4_096)
    limite_entrada = max_ctx - reserva

    segundos_exec = 0.0
    for t in tarefas:
        tid = str(t.get("id", "?"))
        bytes_t = len(str(t.get("pedido", "")).encode("utf-8"))
        tokens_est = int(bytes_t * cal["tokens_por_byte"])
        if tokens_est > limite_entrada:
            raise Recusado(
                f"inviável na GPU do Colab antes de ligar: a tarefa '{tid}' estima ~{tokens_est} tokens de entrada, "
                f"acima da janela útil do modelo '{modelo}' ({limite_entrada} de {max_ctx} tokens). "
                "Divida a entrada por partes ou execute em modelo de janela ampla sem gastar boot de GPU"
            )
        segundos_exec += (tokens_est / 4000.0 * 8.0) + (reserva / max(1, lim.get("tokens_s", 30)))

    taxa = taxa_hora_placa(raiz, gpu)
    segundos_totais = lim.get("preparo_s", 540) + segundos_exec
    unidades_minimas = (lim.get("preparo_s", 540) + 120) / 3600.0 * taxa
    unidades_estimadas = round(segundos_totais / 3600.0 * taxa * cal["margem"], 2)

    if unidades_restantes is not None and unidades_restantes < unidades_minimas:
        raise Recusado(
            f"inviável na GPU {gpu} antes de ligar: restam {unidades_restantes:.2f} unidades no teto do projeto, "
            f"abaixo do mínimo de {unidades_minimas:.2f} unidades exigido só para preparo e 1 entrega "
            f"(estimativa com margem da fila: {unidades_estimadas:.2f} unidades)"
        )
    return {"unidades_estimadas": unidades_estimadas, "taxa_hora_prevista": taxa, "nivel": cal["nivel"]}


def ordenar_gpus_viaveis(raiz, projeto, tarefas, modelo="Qwen/Qwen2.5-Coder-32B-Instruct-AWQ", gpu_preferida=None,
                         candidatas=("A100", "G4", "L4", "T4"), unidades_restantes=None,
                         max_model_len=16384, max_num_seqs=2):
    """Retorna lista finita e determinística de GPUs compatíveis por VRAM utilizável, preferência e menor custo."""
    if gpu_preferida in ("auto", ""):
        gpu_preferida = None
    base = LIMITES_MODELOS.get(modelo, MODELO_ABERTO_PADRAO)
    vram_min = max(float(base.get("vram_min_gb", 24.0)),
                   estimar_vram_runtime_gb(modelo, max_model_len=max_model_len, max_num_seqs=max_num_seqs))

    avaliar = []
    for g in list(candidatas) + ([gpu_preferida] if gpu_preferida and gpu_preferida in VRAM_PLACA_GB else []):
        if g and g not in avaliar:
            avaliar.append(g)

    viaveis = []
    ultimo_erro = None
    for g in avaliar:
        if VRAM_PLACA_GB.get(g, 0.0) < vram_min:
            continue
        try:
            est = validar_viabilidade_colab(
                raiz, projeto, tarefas, modelo=modelo, gpu=g, unidades_restantes=unidades_restantes
            )
            viaveis.append((0 if g == gpu_preferida else 1, est["unidades_estimadas"], -VRAM_PLACA_GB.get(g, 0.0), g))
        except Recusado as e:
            ultimo_erro = str(e)
            if "janela" in ultimo_erro.lower():
                raise

    if not viaveis:
        raise Recusado(ultimo_erro or f"nenhuma GPU viável para '{modelo}' (VRAM mínima {vram_min:.0f} GB)")
    viaveis.sort()
    return [item[3] for item in viaveis]


def custo_tokens_brl(tokens_e, tokens_s, preco_usd_m, cambio):
    usd = (tokens_e * preco_usd_m["entrada"] + tokens_s * preco_usd_m["saida"]) / 1_000_000.0
    return round(usd * cambio, 4)


def estimar_chamado_api(raiz, projeto, bot, modelo, bytes_entrada, max_turns, preco_usd_m, cambio):
    """Estima custo em 1 volta direta e em múltiplas voltas sem abrir Docker nem gastar API."""
    lim = LIMITES_MODELOS.get(modelo, MODELO_API_PADRAO)
    cal = calibrar(raiz, projeto, bot, modelo)
    tokens_1_volta = int(bytes_entrada * cal["tokens_por_byte"])
    if tokens_1_volta > lim.get("max_entrada", 1_000_000):
        raise Recusado(f"entrada estimada (~{tokens_1_volta} tokens) excede janela máxima de {modelo}")
    saida_est = cal["saida_estimada_tokens"]
    voltas_mult = min(max(2, cal["voltas_tipicas"]), max(1, int(max_turns)))
    custo_1 = round(custo_tokens_brl(tokens_1_volta, saida_est, preco_usd_m, cambio) * cal["margem"], 2)
    custo_n = round(custo_tokens_brl(tokens_1_volta * voltas_mult, saida_est, preco_usd_m, cambio) * cal["margem"], 2)
    return {
        "nivel": cal["nivel"],
        "amostras": cal["amostras"],
        "margem": cal["margem"],
        "tokens_1_volta": tokens_1_volta,
        "saida_estimada": saida_est,
        "custo_1_volta_brl": max(0.01, custo_1),
        "voltas_consideradas": voltas_mult,
        "custo_multivoltas_brl": max(0.01, custo_n),
    }


def diagnosticar_limite_api(raiz, projeto, bot, modelo, bytes_entrada, uso, preco_usd_m, cambio, teto_atual_brl):
    """Gera prescrição acionável a partir da medida real quando um chamado para em teto ou tempo,
    sem sugerir reduzir o escopo/conteúdo do trabalho."""
    cal = calibrar(raiz, projeto, bot, modelo)
    req = max(1, int(uso.get("requisicoes") or 1))
    te_real = int(uso.get("tokens_entrada") or 0)
    tokens_por_volta = int(te_real / req) if te_real > 0 else int(bytes_entrada * cal["tokens_por_byte"])
    saida_necessaria = max(cal["saida_estimada_tokens"], int(uso.get("tokens_saida") or 0) + 6_000)
    margem = 1.25

    teto_1_volta = round(max(0.05, custo_tokens_brl(tokens_por_volta, saida_necessaria, preco_usd_m, cambio) * margem), 2)
    voltas_mult = max(2, req + (1 if uso.get("tokens_saida", 0) < 2_000 else 0))
    teto_mult = round(max(teto_1_volta + 0.10,
                          custo_tokens_brl(tokens_por_volta * voltas_mult, saida_necessaria, preco_usd_m, cambio) * margem), 2)

    lim_gpu = MODELO_ABERTO_PADRAO["max_contexto"] - MODELO_ABERTO_PADRAO["reserva_saida"]
    if tokens_por_volta <= lim_gpu:
        nota_colab = f"Colab GPU viável em fila (~{tokens_por_volta} tokens <= {lim_gpu} úteis do modelo aberto)."
    else:
        nota_colab = (f"Colab GPU inviável neste volume único (~{tokens_por_volta} tokens/volta > {lim_gpu} úteis "
                      "do modelo aberto 32k; exigiria particionar a entrada em blocos sem descartar conteúdo).")

    return (
        f"diagnóstico pela medição real (base {cal['nivel']}, {req} volta(s), ~{tokens_por_volta} tokens/volta, "
        f"teto atual R$ {teto_atual_brl:.2f}): para concluir 100% deste trabalho sem reduzir o conteúdo -> "
        f"[teto_1_volta=R$ {teto_1_volta:.2f}] em 1 volta direta (sem reabrir arquivos, com margem +25%) | "
        f"[teto_multivoltas=R$ {teto_mult:.2f}] mantendo {voltas_mult} voltas (com margem +25%) | {nota_colab}"
    )


def extrair_valores_diagnostico(texto):
    m1 = re.search(r"\[teto_1_volta=R\$\s*([\d.]+)\]", texto)
    mn = re.search(r"\[teto_multivoltas=R\$\s*([\d.]+)\]", texto)
    return {
        "teto_1_volta_brl": float(m1.group(1)) if m1 else 0.0,
        "teto_multivoltas_brl": float(mn.group(1)) if mn else 0.0,
    }
