"""Integração do CookieScript com o Provider oficial Golem usando oferta WASM/Wasmtime.

O trabalho computacional é executado pelo ExeUnit Wasmtime do Provider oficial.
Este módulo não cria tarefas, não minera blocos e não inventa saldos.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

DATA_DIR = Path(os.environ.get("COOKIE_DATA_DIR", "/var/data"))
GOLEM_DIR = DATA_DIR / "golem"
LOG_FILE = GOLEM_DIR / "provider.log"
INSTALL_LOG = GOLEM_DIR / "install.log"
PID_FILE = GOLEM_DIR / "provider.pid"
LOCK = threading.RLock()
_PROCESS = None
_INSTALL_PROCESS = None


def _path_env():
    home = Path(os.environ.get("HOME", str(GOLEM_DIR / "home")))
    return home, f"{home / '.local' / 'bin'}:{os.environ.get('PATH', '')}"


def _run(args, timeout=12):
    home, path = _path_env()
    env = os.environ.copy()
    env.update({"HOME": str(home), "PATH": path, "YA_PAYMENT_NETWORK_GROUP": "mainnet"})
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False, env=env)
        return {"available": True, "returncode": p.returncode,
                "stdout": (p.stdout or "")[-16000:], "stderr": (p.stderr or "")[-6000:]}
    except FileNotFoundError:
        return {"available": False, "error": f"Executável não encontrado: {args[0]}"}
    except subprocess.TimeoutExpired:
        return {"available": False, "error": f"Tempo limite ao executar {args[0]}"}
    except Exception as exc:
        return {"available": False, "error": str(exc)}


def _binary(name):
    home, path = _path_env()
    return shutil.which(name, path=path)


def _exeunit_report():
    binary = _binary("ya-provider")
    if not binary:
        return {"available": False, "error": "ya-provider ainda não foi instalado. Use Instalar Provider WASM."}
    return _run([binary, "exe-unit", "list"])


def _preset_report():
    binary = _binary("ya-provider")
    if not binary:
        return {"available": False, "error": "ya-provider não está instalado."}
    return {"list": _run([binary, "preset", "list"]),
            "active": _run([binary, "preset", "active"])}


def _wasm_offer_gate():
    report = _exeunit_report()
    if not report.get("available") or report.get("returncode") != 0:
        return False, report, "Não foi possível consultar os ExeUnits oficiais do Provider."
    if "wasmtime" not in (report.get("stdout") or "").lower():
        return False, report, "O ExeUnit oficial Wasmtime não está instalado/registrado. Execute a instalação WASM."
    presets = _preset_report()
    listing = presets.get("list", {})
    active = presets.get("active", {})
    if listing.get("returncode") != 0 or active.get("returncode") != 0:
        return False, {"exeunits": report, "presets": presets}, "Não foi possível validar as ofertas WASM ativas."
    list_text = listing.get("stdout") or ""
    active_text = active.get("stdout") or ""
    entries = []
    current_name = None
    for line in list_text.splitlines():
        match = re.match(r"\s*Name:\s*(.+?)\s*$", line, re.I)
        if match:
            current_name = match.group(1).strip()
            continue
        match = re.match(r"\s*ExeUnit:\s*(.+?)\s*$", line, re.I)
        if match and current_name:
            entries.append((current_name, match.group(1).strip()))
            current_name = None
    active_names = set()
    for name, exe in entries:
        if exe.lower() == "wasmtime" and re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", active_text, re.I):
            active_names.add(name)
    if not active_names:
        return False, {"exeunits": report, "presets": presets}, "O runtime existe, mas não há preset Wasmtime ativo no marketplace."
    return True, {"exeunits": report, "presets": presets, "active_wasm_presets": sorted(active_names)}, "Preset Wasmtime ativo e ExeUnit registrado."


def _provider_process():
    global _PROCESS
    if _PROCESS is not None and _PROCESS.poll() is None:
        return _PROCESS
    try:
        import psutil
        for proc in psutil.process_iter(["pid", "cmdline"]):
            cmd = " ".join(proc.info.get("cmdline") or []).lower()
            if "golemsp" in cmd and "run" in cmd:
                return proc
    except Exception:
        pass
    return None


def _logs(path=LOG_FILE, lines=100):
    try:
        return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])
    except OSError:
        return ""



def _wallet_from_settings():
    binary = _binary("golemsp")
    if not binary:
        return None
    result = _run([binary, "settings", "show"], timeout=15)
    if result.get("returncode") != 0:
        return None
    text = (result.get("stdout") or "") + "\n" + (result.get("stderr") or "")
    match = re.search(r"(?:account|wallet(?: address)?)\s*[:=]\s*(0x[0-9a-fA-F]{40})", text, re.I)
    return match.group(1) if match else None


def configure_wallet(address):
    """Configura somente o endereço público de recebimento via CLI oficial."""
    if not isinstance(address, str) or not re.fullmatch(r"0x[0-9a-fA-F]{40}", address.strip()):
        return {"success": False, "error": "Informe um endereço público Ethereum válido (0x + 40 caracteres hexadecimais)."}
    binary = _binary("golemsp")
    if not binary:
        return {"success": False, "error": "Instale o Provider oficial antes de configurar a carteira."}
    address = address.strip()
    was_running = _provider_process() is not None
    if was_running:
        stopped = stop()
        if not stopped.get("success"):
            return stopped
    result = _run([binary, "settings", "set", "--account", address], timeout=30)
    if result.get("returncode") != 0:
        return {"success": False, "error": "A CLI do Golem não conseguiu salvar o endereço.", "details": result}
    saved = _wallet_from_settings()
    if saved and saved.lower() != address.lower():
        return {"success": False, "error": "A CLI não confirmou o endereço configurado."}
    restarted = None
    if was_running:
        restarted = start()
        if not restarted.get("success"):
            return {"success": False, "error": "Endereço salvo, mas não foi possível reiniciar o Provider.", "wallet_address": saved or address, "restart": restarted}
    return {"success": True, "message": "Endereço público de recebimento configurado pela CLI oficial do Golem.",
            "wallet_address": saved or address, "restarted": was_running, "restart": restarted}

def status():
    import psutil
    golemsp = _binary("golemsp")
    ya_provider = _binary("ya-provider")
    proc = _provider_process()
    running = proc is not None and (not hasattr(proc, "poll") or proc.poll() is None)
    exeunit = _exeunit_report()
    wasm_registered = exeunit.get("available") and exeunit.get("returncode") == 0 and "wasmtime" in (exeunit.get("stdout") or "").lower()
    preset_ok, offer_report, offer_message = _wasm_offer_gate() if wasm_registered else (False, {}, "Wasmtime ainda não está registrado.")
    install_running = _INSTALL_PROCESS is not None and _INSTALL_PROCESS.poll() is None
    enabled = os.environ.get("GOLEM_PROVIDER_ENABLED", "true").lower() in ("1", "true", "yes")
    if install_running:
        state, message = "installing", "Instalando e configurando o Provider oficial com oferta Wasmtime."
    elif not enabled:
        state, message = "disabled", "Provider desativado pela configuração."
    elif not golemsp or not ya_provider:
        state, message = "not_installed", "O Provider oficial ainda não está instalado. Use Instalar Provider WASM."
    elif not wasm_registered:
        state, message = "wasm_runtime_missing", "Provider instalado, mas o ExeUnit Wasmtime não foi validado."
    elif not preset_ok:
        state, message = "wasm_offer_not_active", offer_message
    elif running:
        state, message = "running", "Provider oficial em execução com preset Wasmtime ativo. Consulte os logs para confirmar tarefas e pagamentos."
    else:
        state, message = "ready", "Wasmtime registrado e oferta WASM ativa. O Provider está pronto para iniciar."
    try:
        platform_info = {"system": __import__("platform").system(), "machine": __import__("platform").machine()}
        cpu = psutil.cpu_percent(interval=0.1)
        memory = psutil.virtual_memory().percent
    except Exception:
        platform_info, cpu, memory = {}, None, None
    provider_status = _run([golemsp, "status"], timeout=15) if golemsp else {"available": False, "error": "golemsp ausente"}
    status_text = (provider_status.get("stdout") or "") + "\n" + (provider_status.get("stderr") or "")
    balance_match = re.search(r"amount\s*\(total\)\s+([0-9]+(?:\.[0-9]+)?)\s*GLM", status_text, re.I)
    active_tasks_match = re.search(r"last\s+1h\s+in\s+progress\s+([0-9]+)", status_text, re.I)
    processed_match = re.search(r"total\s+processed\s+([0-9]+)", status_text, re.I)
    glm_balance = float(balance_match.group(1)) if balance_match else None
    tasks_active = int(active_tasks_match.group(1)) if active_tasks_match else None
    tasks_processed = int(processed_match.group(1)) if processed_match else None
    return {"state": state, "message": message, "provider_enabled": enabled,
            "process_running": bool(running), "install_running": install_running,
            "golemsp_found": bool(golemsp), "ya_provider_found": bool(ya_provider),
            "wasmtime_registered": bool(wasm_registered), "wasm_offer_active": bool(preset_ok),
            "runtime_message": offer_message, "runtime_report": offer_report or exeunit,
            "platform": platform_info, "cpu_percent": cpu, "memory_percent": memory,
            "logs": _logs(), "install_logs": _logs(INSTALL_LOG, 80),
            "provider_status": provider_status,
            "glm_earnings": glm_balance, "glm_earnings_note": "Saldo total real informado por golemsp status; N/D quando a CLI não fornece o campo.",
            "wallet_address": _wallet_from_settings(),
            "tasks": tasks_active, "tasks_processed": tasks_processed,
            "tasks_note": "Tarefas em andamento na última hora, conforme golemsp status; N/D quando indisponível."}


def install():
    """Executa o instalador oficial; nunca baixa um Provider de terceiros."""
    global _INSTALL_PROCESS
    with LOCK:
        if _INSTALL_PROCESS is not None and _INSTALL_PROCESS.poll() is None:
            return {"success": True, "message": "A instalação já está em andamento."}
        GOLEM_DIR.mkdir(parents=True, exist_ok=True)
        script = Path(__file__).with_name("install_golem_wasm.sh")
        if not script.exists():
            return {"success": False, "error": "Arquivo install_golem_wasm.sh não encontrado."}
        log = INSTALL_LOG.open("a", encoding="utf-8")
        log.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] Iniciando instalação oficial Golem WASM.\n")
        log.flush()
        home, path = _path_env()
        home.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env.update({"HOME": str(home), "PATH": path, "COOKIE_DATA_DIR": str(DATA_DIR),
                    "YA_PAYMENT_NETWORK_GROUP": "mainnet", "GOLEM_WASM_ONLY": "1"})
        try:
            _INSTALL_PROCESS = subprocess.Popen(["bash", str(script)], stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT, cwd=str(GOLEM_DIR), env=env,
                start_new_session=True)
        except Exception as exc:
            log.close()
            return {"success": False, "error": f"Não foi possível iniciar a instalação: {exc}"}
        return {"success": True, "message": "Instalação oficial iniciada. Acompanhe o log de instalação no painel.", "pid": _INSTALL_PROCESS.pid}


def start():
    global _PROCESS
    with LOCK:
        if os.environ.get("GOLEM_PROVIDER_ENABLED", "true").lower() not in ("1", "true", "yes"):
            return {"success": False, "error": "GOLEM_PROVIDER_ENABLED está desabilitado."}
        current = status()
        if current["state"] == "installing":
            return {"success": False, "error": "A instalação ainda está em andamento."}
        if not _binary("golemsp"):
            return {"success": False, "error": "Provider oficial não instalado. Execute Instalar Provider WASM."}
        ok, report, message = _wasm_offer_gate()
        if not ok:
            return {"success": False, "error": message, "runtime_report": report}
        running = _provider_process()
        if running:
            return {"success": True, "message": "Provider já está em execução."}
        GOLEM_DIR.mkdir(parents=True, exist_ok=True)
        log = LOG_FILE.open("a", encoding="utf-8")
        log.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] Iniciando Provider Golem com preset Wasmtime.\n")
        log.flush()
        home, path = _path_env()
        env = os.environ.copy()
        env.update({"HOME": str(home), "PATH": path, "YA_PAYMENT_NETWORK_GROUP": "mainnet"})
        try:
            _PROCESS = subprocess.Popen([_binary("golemsp"), "run", "--no-interactive"],
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                cwd=str(GOLEM_DIR), env=env, start_new_session=True)
        except Exception as exc:
            log.close()
            return {"success": False, "error": f"Falha ao iniciar Provider: {exc}"}
        return {"success": True, "message": "Provider oficial iniciado com oferta Wasmtime.", "pid": _PROCESS.pid}


def stop():
    global _PROCESS
    with LOCK:
        proc = _provider_process()
        if proc is None:
            return {"success": True, "message": "Nenhum Provider ativo foi encontrado."}
        try:
            golemsp = _binary("golemsp")
            if golemsp:
                _run([golemsp, "stop"], timeout=20)
            if hasattr(proc, "is_running") and proc.is_running():
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except Exception:
                    proc.kill()
            elif hasattr(proc, "poll") and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except Exception:
                    proc.kill()
            _PROCESS = None
            return {"success": True, "message": "Comando oficial de parada enviado ao Provider."}
        except Exception as exc:
            return {"success": False, "error": f"Falha ao parar Provider: {exc}"}
