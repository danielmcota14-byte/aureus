"""Integração operacional com Golem Provider usando exclusivamente ExeUnit Wasmtime.

Não implementa protocolo Golem por conta própria e não simula tarefas/ganhos.
A integração depende dos binários oficiais golemsp e ya-provider instalados no host.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

DATA_DIR = Path(os.environ.get("COOKIE_DATA_DIR", "/var/data"))
GOLEM_DIR = DATA_DIR / "golem"
LOG_FILE = GOLEM_DIR / "provider.log"
LOCK = threading.RLock()
_PROCESS = None


def _run(args, timeout=8):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
        return {
            "available": True,
            "returncode": p.returncode,
            "stdout": (p.stdout or "")[-12000:],
            "stderr": (p.stderr or "")[-4000:],
        }
    except FileNotFoundError:
        return {"available": False, "error": f"Executável não encontrado: {args[0]}"}
    except subprocess.TimeoutExpired:
        return {"available": False, "error": f"Tempo limite ao executar {args[0]}"}
    except Exception as exc:
        return {"available": False, "error": str(exc)}


def _exeunit_report():
    binary = shutil.which("ya-provider")
    if not binary:
        return {"available": False, "error": "ya-provider não está instalado."}
    return _run([binary, "exe-unit", "list"])


def _runtime_gate():
    """Fail closed: só inicia quando Wasmtime está listado e VM não está habilitada."""
    report = _exeunit_report()
    if not report.get("available") or report.get("returncode") != 0:
        return False, report, "Não foi possível consultar os ExeUnits oficiais do Provider."
    output = (report.get("stdout") or "").lower()
    if "wasmtime" not in output:
        return False, report, "O ExeUnit oficial 'wasmtime' não está registrado."
    # A presença de ExeUnit VM significa que o Provider poderia ofertar VM também.
    if "\nname:          vm" in output or "name: vm" in output:
        return False, report, "Foi detectado ExeUnit VM. A inicialização foi bloqueada para respeitar o modo WASM-only."
    return True, report, "Runtime Wasmtime encontrado; nenhum ExeUnit VM foi detectado na listagem."


def _platform_report():
    import platform
    return {
        "system": platform.system(),
        "machine": platform.machine(),
        "render": bool(os.environ.get("RENDER")),
        "kvm_device": Path("/dev/kvm").exists(),
    }


def status():
    import psutil
    with LOCK:
        running = _PROCESS is not None and _PROCESS.poll() is None
    golemsp = shutil.which("golemsp")
    runtime_ok, runtime_report, runtime_message = _runtime_gate()
    platform_info = _platform_report()
    log_tail = ""
    try:
        if LOG_FILE.exists():
            log_tail = "\n".join(LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-80:])
    except OSError:
        pass

    enabled = os.environ.get("GOLEM_PROVIDER_ENABLED", "false").lower() in ("1", "true", "yes")
    linux_x86 = platform_info["system"] == "Linux" and platform_info["machine"].lower() in ("x86_64", "amd64")
    if not linux_x86:
        state = "unsupported_host"
        message = "O Provider WASM oficial precisa ser validado em host Linux x86-64; este host não corresponde a essa plataforma."
    elif not enabled:
        state = "disabled"
        message = "Provider desativado por configuração. Nenhuma tarefa ou ganho é simulado."
    elif not platform_info["kvm_device"]:
        state = "missing_kvm"
        message = "O host não expõe /dev/kvm. A documentação oficial exige KVM para o Provider; selecionar Wasmtime não remove esse requisito geral. O painel continua disponível, mas o Provider não será iniciado neste host."
    elif not golemsp:
        state = "missing_golemsp"
        message = "Instale os componentes oficiais Golem Provider antes de habilitar o serviço."
    elif not runtime_ok:
        state = "wasm_runtime_unavailable"
        message = runtime_message
    elif running:
        state = "running"
        message = "Processo golemsp iniciado. Isso não confirma, por si só, tarefas ativas ou pagamentos."
    else:
        state = "ready"
        message = "Componentes detectados. O Provider ainda não foi iniciado."

    return {
        "state": state,
        "message": message,
        "provider_enabled": enabled,
        "process_running": running,
        "golemsp_found": bool(golemsp),
        "wasmtime_registered": runtime_ok,
        "runtime_message": runtime_message,
        "runtime_report": runtime_report,
        "platform": platform_info,
        "cpu_percent": psutil.cpu_percent(interval=0.15),
        "memory_percent": psutil.virtual_memory().percent,
        "logs": log_tail,
        "provider_status": _run([golemsp, "status"], timeout=12) if golemsp else {"available": False, "error": "golemsp ausente"},
        "glm_earnings": None,
        "glm_earnings_note": "Consulte o bloco provider_status; valores não são estimados nem simulados.",
        "tasks": None,
        "tasks_note": "Consulte o bloco provider_status; tarefas não são inferidas a partir da existência do processo.",
    }


def start():
    global _PROCESS
    with LOCK:
        if os.environ.get("GOLEM_PROVIDER_ENABLED", "false").lower() not in ("1", "true", "yes"):
            return {"success": False, "error": "GOLEM_PROVIDER_ENABLED não está habilitado."}
        current = status()
        if current["state"] == "unsupported_host":
            return {"success": False, "error": current["message"]}
        if current["state"] == "missing_kvm":
            return {"success": False, "error": current["message"], "platform": current["platform"]}
        if not shutil.which("golemsp"):
            return {"success": False, "error": "golemsp não está instalado."}
        ok, report, message = _runtime_gate()
        if not ok:
            return {"success": False, "error": message, "runtime_report": report}
        if _PROCESS is not None and _PROCESS.poll() is None:
            return {"success": True, "message": "Provider já está em execução."}

        GOLEM_DIR.mkdir(parents=True, exist_ok=True)
        log = LOG_FILE.open("a", encoding="utf-8")
        log.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] Iniciando golemsp run --no-interactive\n")
        log.flush()
        try:
            _PROCESS = subprocess.Popen(
                [shutil.which("golemsp"), "run", "--no-interactive"],
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                cwd=str(GOLEM_DIR), start_new_session=True,
            )
        except Exception as exc:
            log.close()
            return {"success": False, "error": f"Falha ao iniciar golemsp: {exc}"}
        return {"success": True, "message": "Comando oficial golemsp iniciado.", "pid": _PROCESS.pid}


def stop():
    global _PROCESS
    with LOCK:
        if _PROCESS is None or _PROCESS.poll() is not None:
            _PROCESS = None
            return {"success": True, "message": "Nenhum processo iniciado por este painel está ativo."}
        _PROCESS.terminate()
        try:
            _PROCESS.wait(timeout=10)
        except subprocess.TimeoutExpired:
            _PROCESS.kill()
            _PROCESS.wait(timeout=5)
        pid = _PROCESS.pid
        _PROCESS = None
        return {"success": True, "message": "Processo golemsp encerrado.", "pid": pid}
