"""Sonda: imprime em JSON o que a máquina tem (SPEC §13.7). Roda na VM do Colab ou localmente."""
import json
import os
import platform
import shutil
import subprocess
import sys


def gpu():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=30).stdout.strip()
        if out:
            nome, mem = out.splitlines()[0].rsplit(",", 1)
            return nome.strip(), round(float(mem) / 1024, 1)
    except Exception:
        pass
    return None, None


def ram_gb():
    try:
        with open("/proc/meminfo") as f:
            return round(int(f.readline().split()[1]) / 1024 / 1024, 1)
    except Exception:
        pass
    try:
        import ctypes

        class M(ctypes.Structure):
            _fields_ = [("l", ctypes.c_ulong), ("p", ctypes.c_ulong), ("t", ctypes.c_ulonglong)] + \
                       [(f"x{i}", ctypes.c_ulonglong) for i in range(6)]
        m = M()
        m.l = ctypes.sizeof(M)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return round(m.t / 1024 ** 3, 1)
    except Exception:
        return 0


def cpu_modelo():
    try:
        with open("/proc/cpuinfo") as f:
            for l in f:
                if l.startswith("model name"):
                    return l.split(":", 1)[1].strip()
    except Exception:
        pass
    return platform.processor() or platform.machine()


nome, mem = gpu()
pasta = "/content" if os.path.isdir("/content") else os.getcwd()
print(json.dumps({
    "gpu": nome, "gpu_memoria_gb": mem, "vcpus": os.cpu_count() or 1, "cpu_modelo": cpu_modelo(),
    "ram_gb": ram_gb(), "disco_livre_gb": round(shutil.disk_usage(pasta).free / 1024 ** 3, 1),
    "python": sys.version.split()[0],
}, ensure_ascii=False))
