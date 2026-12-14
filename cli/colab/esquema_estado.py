"""Esquema tipado e parser total do estado de execução do Colab (D-033, D-034).

Espelha 1:1 o contrato `EstadoExecucao` validado no kernel Lean 4 (`ContratoPrincipio.lean`).
"""
from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from comum import Recusado  # noqa: E402


@dataclass(frozen=True, slots=True)
class EstadoExecucao:
    vm_ativa: bool
    trava_ativa: bool
    manifesto_ok: bool
    erro_fatal: bool
    tarefas_esperadas: int
    tarefas_ok: int
    vram_placa_gb: int
    vram_min_gb: int
    restante_unidades: int
    timeout_total_s: int
    cabe_s: int
    status: str

    def para_dict_lean(self):
        return {
            "vmAtiva": bool(self.vm_ativa),
            "travaAtiva": bool(self.trava_ativa),
            "manifestoOk": bool(self.manifesto_ok),
            "erroFatal": bool(self.erro_fatal),
            "tarefasEsperadas": int(self.tarefas_esperadas),
            "tarefasOk": int(self.tarefas_ok),
            "vramPlacaGb": int(self.vram_placa_gb),
            "vramMinGb": int(self.vram_min_gb),
            "restanteUnidades": int(self.restante_unidades),
            "timeoutTotalS": int(self.timeout_total_s),
            "cabeS": int(self.cabe_s),
            "status": str(self.status),
        }


def ler_epoca_opcional(v):
    """Converte número, string ISO-8601 ou None/vazio em epoch float ou None (sem TypeError)."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return None
        try:
            return float(s)
        except ValueError:
            try:
                return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
            except ValueError:
                return None
    return None


def gravar_json_atomico(caminho, dados):
    arq = Path(caminho)
    arq.parent.mkdir(parents=True, exist_ok=True)
    tmp = arq.with_name(arq.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fp:
        json.dump(dados, fp, ensure_ascii=False)
        fp.flush()
        os.fsync(fp.fileno())
    os.replace(tmp, arq)


def exigir_pode_liberar_trava(estado: EstadoExecucao, forcar=False):
    if estado.vm_ativa and not forcar:
        raise Recusado("não é permitido liberar trava enquanto vmAtiva=True")
