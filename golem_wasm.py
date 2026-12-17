"""Integração do CookieScript com o Provider oficial Golem usando oferta WASM/Wasmtime.

O trabalho computacional é executado pelo ExeUnit Wasmtime do Provider oficial.
Este módulo não cria tarefas, não minera blocos e não inventa saldos.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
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
_LAST_ERROR = None  # encerramento inesperado do Provider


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


def _has_wasmtime(report):
    return bool(report.get("available") and report.get("returncode") == 0
                and re.search(r"^\s*Name:\s*wasmtime\s*$", report.get("stdout") or "", re.I | re.M))


def _wasm_offer_gate():
    report = _exeunit_report()
    if not report.get("available") or report.get("returncode") != 0:
        return False, report, "Não foi possível consultar os ExeUnits oficiais do Provider."
    if not _has_wasmtime(report):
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


def _golem_processes():
    """Processos `run` do Golem deste usuário: {nome: [psutil.Process]}."""
    found = {"golemsp": [], "ya-provider": [], "yagna": []}
    try:
        import psutil
        uid = os.getuid() if hasattr(os, "getuid") else None
        for proc in psutil.process_iter(["cmdline", "status", "uids"]):
            cmd = proc.info.get("cmdline") or []
            if not cmd or proc.info.get("status") == psutil.STATUS_ZOMBIE:
                continue
            uids = proc.info.get("uids")
            if uid is not None and uids and uids.real != uid:
                continue
            name = os.path.basename(cmd[0])
            if name in found and "run" in cmd[1:]:
                found[name].append(proc)
    except Exception:
        pass
    return found


def _kvm_available():
    return os.access("/dev/kvm", os.R_OK | os.W_OK)


def _disable_vm_without_kvm():
    """Sem KVM, o teste do runtime VM falha e o ya-provider encerra, levando o Wasmtime junto.

    Desativa só o VM (renomeia o descritor; é reversível) e suas ofertas."""
    home, _ = _path_env()
    descriptor = home / ".local" / "lib" / "yagna" / "plugins" / "ya-runtime-vm.json"
    disabled = descriptor.with_name(descriptor.name + ".disabled")
    if _kvm_available():
        if disabled.exists() and not descriptor.exists():
            disabled.rename(descriptor)
        return
    binary = _binary("ya-provider")
    listing = _run([binary, "preset", "list"]).get("stdout") or ""
    active = (_run([binary, "preset", "active"]).get("stdout") or "").split()
    for name, exe in re.findall(r"^Name:\s*(\S+)\s*\nExeUnit:\s*(\S+)", listing, re.M):
        if exe.lower().startswith("vm") and name in active:
            _run([binary, "preset", "deactivate", name])
    if descriptor.exists():
        descriptor.replace(disabled)


def _provider_process():
    global _PROCESS, _LAST_ERROR
    if _PROCESS is not None:
        code = _PROCESS.poll()
        if code is None:
            return _PROCESS
        _LAST_ERROR = f"O Provider encerrou inesperadamente (código {code}). Veja os logs e tente novamente."
        _PROCESS = None
    running = _golem_processes()["golemsp"]
    return running[0] if running else None


def _kill_group(popen):
    """Encerra um subprocesso iniciado com start_new_session e todos os filhos do grupo."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(popen.pid, sig)
        except (OSError, AttributeError):
            break
        try:
            popen.wait(timeout=5)
        except subprocess.TimeoutExpired:
            continue


def _stop_processes():
    """Encerra golemsp, ya-provider e yagna (o yagna usa outro grupo de processos)."""
    import psutil
    procs = [p for group in _golem_processes().values() for p in group]
    for p in list(procs):
        try:
            procs += p.children(recursive=True)
        except psutil.Error:
            pass
    procs = list({p.pid: p for p in procs}.values())
    for p in procs:
        try:
            p.terminate()
        except psutil.Error:
            pass
    _, alive = psutil.wait_procs(procs, timeout=10)
    for p in alive:
        try:
            p.kill()
        except psutil.Error:
            pass
    _, alive = psutil.wait_procs(alive, timeout=5)
    if _PROCESS is not None:
        _PROCESS.poll()
    return [p.pid for p in alive]


def _logs(path=LOG_FILE, lines=100):
    try:
        return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])
    except OSError:
        return ""



def _wallet_from_settings():
    """Lê o endereço que a CLI oficial grava em ya-provider/globals.json.

    `golemsp settings show` (0.18.2) não exibe a carteira."""
    home, _ = _path_env()
    data_home = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    try:
        account = json.loads((data_home / "ya-provider" / "globals.json").read_text(encoding="utf-8")).get("account")
    except (OSError, ValueError, AttributeError):
        return None
    return account if isinstance(account, str) and re.fullmatch(r"0x[0-9a-fA-F]{40}", account) else None


def configure_wallet(address):
    """Configura somente o endereço público de recebimento via CLI oficial."""
    if not isinstance(address, str) or not re.fullmatch(r"0x[0-9a-fA-F]{40}", address.strip()) or int(address.strip(), 16) == 0:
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
    if not saved or saved.lower() != address.lower():
        return {"success": False, "error": "A CLI não confirmou o endereço configurado."}
    restarted = None
    if was_running:
        restarted = start()
        if not restarted.get("success"):
            return {"success": False, "error": "Endereço salvo, mas não foi possível reiniciar o Provider.", "wallet_address": saved, "restart": restarted}
    return {"success": True, "message": "Endereço público de recebimento configurado pela CLI oficial do Golem.",
            "wallet_address": saved, "restarted": was_running, "restart": restarted}

def _network_status(running):
    """Consulta `yagna net status`. Só afirma conexão com endereço público ou sessão ativa."""
    unknown = {"connected": None, "label": "N/D", "detail": "Disponível apenas com o Provider em execução."}
    yagna = _binary("yagna")
    if not running or not yagna:
        return unknown
    result = _run([yagna, "--json", "net", "status"], timeout=8)
    text = result.get("stdout") or ""
    match = re.search(r"^\{.*^\}", text, re.S | re.M) or re.search(r"\{.*\}", text, re.S)
    try:
        data = json.loads(match.group(0))
        sessions = int(data.get("sessions") or 0)
    except (AttributeError, ValueError, TypeError):
        return {**unknown, "detail": (result.get("stderr") or result.get("error") or text or "Sem resposta.")[-500:]}
    connected = bool(data.get("publicAddress")) or sessions > 0
    return {"connected": connected, "label": "Conectado" if connected else "Não confirmada",
            "detail": f"Sessões: {sessions} · Endereço público: {data.get('publicAddress') or 'N/D'}"}


def status():
    import psutil
    golemsp = _binary("golemsp")
    ya_provider = _binary("ya-provider")
    installed = bool(golemsp and ya_provider)
    proc = _provider_process()
    running = proc is not None
    exeunit = _exeunit_report()
    wasm_registered = _has_wasmtime(exeunit)
    preset_ok, offer_report, offer_message = _wasm_offer_gate() if wasm_registered else (False, {}, "ExeUnit Wasmtime não está registrado.")
    install_code = _INSTALL_PROCESS.poll() if _INSTALL_PROCESS is not None else None
    install_running = _INSTALL_PROCESS is not None and install_code is None
    enabled = os.environ.get("GOLEM_PROVIDER_ENABLED", "true").lower() in ("1", "true", "yes")
    # O estado vem dos componentes reais; o processo do instalador só conta
    # enquanto os binários ainda não existem.
    if running:
        if _golem_processes()["ya-provider"]:
            state, message = "running", "Processos golemsp e ya-provider em execução. A conexão com a rede é verificada separadamente."
        else:
            state, message = "starting", "golemsp iniciado; aguardando o ya-provider subir. Acompanhe os logs."
    elif not enabled:
        state, message = "disabled", "Provider desativado por GOLEM_PROVIDER_ENABLED."
    elif not installed and install_running:
        state, message = "installing", "Instalador oficial em execução; os binários ainda não estão disponíveis."
    elif not installed and install_code not in (None, 0):
        state, message = "install_failed", f"A instalação falhou (código {install_code}). Veja o log de instalação."
    elif not installed:
        missing = ", ".join(n for n, found in (("golemsp", golemsp), ("ya-provider", ya_provider)) if not found)
        state, message = "not_installed", f"Binários ausentes: {missing}. Use Instalar / configurar WASM."
    elif not wasm_registered:
        state, message = "wasm_runtime_missing", "Provider instalado, mas o runtime Wasmtime não está registrado (o VM Runtime não o substitui). Use Instalar / configurar WASM."
    elif not preset_ok:
        state, message = "wasm_offer_not_active", offer_message + " Use Instalar / configurar WASM."
    elif _LAST_ERROR:
        state, message = "error", _LAST_ERROR
    else:
        state, message = "ready", "Binários, Wasmtime e preset validados. O Provider está pronto para iniciar."
    try:
        import platform
        platform_info = {"system": platform.system(), "machine": platform.machine()}
        cpu = psutil.cpu_percent(interval=0.1)
        memory = psutil.virtual_memory().percent
    except Exception:
        platform_info, cpu, memory = {}, None, None
    provider_status = _run([golemsp, "status"], timeout=15) if golemsp else {"available": False, "error": "golemsp ausente"}
    for key in ("stdout", "stderr"):
        if key in provider_status:
            provider_status[key] = re.sub(r"\x1b\[[0-9;]*m", "", provider_status[key])
    status_text = (provider_status.get("stdout") or "") + "\n" + (provider_status.get("stderr") or "")
    balance_match = re.search(r"amount\s*\(total\)\s+([0-9]+(?:\.[0-9]+)?)\s*t?GLM", status_text, re.I)
    active_tasks_match = re.search(r"last\s+1h\s+in\s+progress\s+([0-9]+)", status_text, re.I)
    processed_match = re.search(r"total\s+processed\s+([0-9]+)", status_text, re.I)
    return {"state": state, "message": message, "provider_enabled": enabled,
            "process_running": running, "install_running": install_running,
            "golemsp_found": bool(golemsp), "ya_provider_found": bool(ya_provider),
            "wasmtime_registered": wasm_registered, "wasm_offer_active": bool(preset_ok),
            "runtime_message": offer_message, "runtime_report": offer_report or exeunit,
            "platform": platform_info, "cpu_percent": cpu, "memory_percent": memory,
            "network": _network_status(state == "running"),
            "logs": _logs(), "install_logs": _logs(INSTALL_LOG, 80),
            "provider_status": provider_status,
            "glm_earnings": float(balance_match.group(1)) if balance_match else None,
            "glm_earnings_note": "Saldo informado por golemsp status; N/D quando a CLI não fornece o campo.",
            "wallet_address": _wallet_from_settings(),
            "tasks": int(active_tasks_match.group(1)) if active_tasks_match else None,
            "tasks_processed": int(processed_match.group(1)) if processed_match else None,
            "tasks_note": "Tarefas em andamento na última hora, conforme golemsp status; N/D quando indisponível."}


def install():
    """Executa o instalador oficial; nunca baixa um Provider de terceiros."""
    global _INSTALL_PROCESS
    with LOCK:
        if _INSTALL_PROCESS is not None and _INSTALL_PROCESS.poll() is None:
            if not (_binary("golemsp") and _binary("ya-provider")):
                return {"success": True, "message": "A instalação já está em andamento."}
            _kill_group(_INSTALL_PROCESS)  # instalador preso após copiar os binários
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
        log.close()
        return {"success": True, "message": "Instalação oficial iniciada. Acompanhe o log de instalação no painel.", "pid": _INSTALL_PROCESS.pid}


def start():
    global _PROCESS, _LAST_ERROR
    with LOCK:
        if os.environ.get("GOLEM_PROVIDER_ENABLED", "true").lower() not in ("1", "true", "yes"):
            return {"success": False, "error": "GOLEM_PROVIDER_ENABLED está desabilitado."}
        if _provider_process() is not None:
            return {"success": True, "message": "O processo do Provider já está em execução."}
        # 1. binários oficiais
        missing = [n for n in ("golemsp", "ya-provider", "yagna") if not _binary(n)]
        if missing:
            return {"success": False, "error": "Binários ausentes: " + ", ".join(missing) + ". Use Instalar / configurar WASM."}
        golemsp = _binary("golemsp")
        # 2. configuração
        settings = _run([golemsp, "settings", "show"], timeout=20)
        if settings.get("returncode") != 0:
            detail = settings.get("stderr") or settings.get("stdout") or settings.get("error") or ""
            return {"success": False, "error": "Configuração do Provider inválida: " + detail[-600:]}
        # 3 e 4. Wasmtime e preset
        _disable_vm_without_kvm()
        ok, report, message = _wasm_offer_gate()
        if not ok:
            return {"success": False, "error": message, "runtime_report": report}
        if _INSTALL_PROCESS is not None and _INSTALL_PROCESS.poll() is None:
            _kill_group(_INSTALL_PROCESS)
        _stop_processes()  # remove yagna/ya-provider órfãos de uma execução anterior
        # 5 e 6. iniciar e conferir o resultado real
        GOLEM_DIR.mkdir(parents=True, exist_ok=True)
        home, path = _path_env()
        env = os.environ.copy()
        env.update({"HOME": str(home), "PATH": path, "YA_PAYMENT_NETWORK_GROUP": "mainnet"})
        _LAST_ERROR = None
        try:
            with LOG_FILE.open("a", encoding="utf-8") as log:
                log.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] Iniciando Provider Golem com preset Wasmtime.\n")
                log.flush()
                _PROCESS = subprocess.Popen([golemsp, "run", "--no-interactive"],
                    stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                    cwd=str(GOLEM_DIR), env=env, start_new_session=True)
        except Exception as exc:
            return {"success": False, "error": f"Falha ao iniciar Provider: {exc}"}
        try:
            code = _PROCESS.wait(timeout=5)
        except subprocess.TimeoutExpired:
            return {"success": True, "pid": _PROCESS.pid,
                    "message": "Processo golemsp iniciado. Aguarde o estado 'running' e confira a conexão com a rede."}
        _PROCESS = None
        _LAST_ERROR = f"O Provider encerrou logo após iniciar (código {code}). " + _error_lines()
        _stop_processes()
        return {"success": False, "error": _LAST_ERROR}


def _error_lines():
    """Linhas do último início que explicam a falha, e não só o desligamento."""
    last_run = _logs(lines=2000).split("Iniciando Provider Golem")[-1].splitlines()
    wanted = [l for l in last_run if re.search(r"ERROR|test failed|Could not|^error", l, re.I)]
    return "\n".join((wanted or last_run)[:8])


def stop():
    global _PROCESS, _LAST_ERROR
    with LOCK:
        if _PROCESS is None and not any(_golem_processes().values()):
            return {"success": True, "message": "Nenhum Provider ativo foi encontrado."}
        try:
            golemsp = _binary("golemsp")
            if golemsp:
                _run([golemsp, "stop"], timeout=20)
            alive = _stop_processes()
            if _PROCESS is not None:
                try:
                    _PROCESS.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    _kill_group(_PROCESS)
            _PROCESS = _LAST_ERROR = None
            if alive:
                return {"success": False, "error": f"Processos ainda ativos: {alive}"}
            return {"success": True, "message": "Provider interrompido."}
        except Exception as exc:
            return {"success": False, "error": f"Falha ao parar Provider: {exc}"}
