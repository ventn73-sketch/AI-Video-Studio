from __future__ import annotations

import os
import socket
import subprocess
import threading
import time
from pathlib import Path

from . import engines
from .settings import on_g

# These are the existing local installations for the supported Windows layout.
# No executable or arbitrary argument is accepted from an idea, project or HTTP request.
class ManagedServices:
    def __init__(self, settings):
        self.settings = settings
        self.owned = {}
        self.lock = threading.RLock()
        self.closed = threading.Event()

    def enabled(self):
        return os.name == "nt" and self.settings.data.get("managed_services", False) is True

    def specification(self, name):
        root = Path(r"G:\OpenUltron")
        base = root / "models" / "Qwen4" / "UD-Q6_K" / "Qwen4-35B-A3B-UD-Q6_K-00001-of-00002.gguf"
        engram = root / "models" / "Qwen4" / "engram" / "Qwen4-35B-A3B-engram-Q8_0.gguf_file"
        if name == "qwen":
            exe = root / "engines" / "llama.cpp" / "runtime" / "llama-server.exe"
            return (exe, root, 1235, "/health", [str(base), str(engram)],
                    ["-m",str(base),"--ple",str(engram),"--host","127.0.0.1","--port","1235",
                     "--cpu-moe","-ngl","999","-c","4096","--jinja","--lazy-mode","on","--load-mode","mmap"], {})
        if name in ("ltx", "wan"):
            root = Path(r"G:\ComfyUI_Sonder_Test" if name == "ltx" else r"G:\ComfyUI_Wan")
            exe = root / "python_embeded" / "python.exe"
            main = root / "ComfyUI" / "main.py"
            port = 8190 if name == "ltx" else 8188
            return (exe, root, port, "/system_stats", [str(main)],
                    ["-s",str(main),"--listen","127.0.0.1","--port",str(port),
                     "--windows-standalone-build","--disable-auto-launch","--lowvram"], {})
        if name == "ace":
            root = Path(r"G:\автовидео\tools\acestep\repo")
            exe = root / ".venv" / "Scripts" / "python.exe"
            checkpoint = Path(r"G:\автовидео\models\ACE-Step-1.5")
            return (exe, root, 8001, "/health", [str(checkpoint)],
                    ["-c","from acestep.api_server import main; main()","--host","127.0.0.1","--port","8001"],
                    {"ACESTEP_INIT_LLM":"false","ACESTEP_CHECKPOINTS_DIR":str(checkpoint),"ACESTEP_DEVICE":"cuda"})
        raise ValueError("Неизвестный локальный движок")

    def url(self, name):
        d = self.settings.data
        return d["qwen_url"].removesuffix("/v1") if name == "qwen" else d["ace_url"] if name == "ace" else d["engines"][name]["url"]

    def ready(self, url):
        try:
            response = engines.req(url, timeout=3)
            if isinstance(response, dict) and response.get("status") == "loading":
                return False
            return bool(response)
        except Exception:
            return False

    def ensure(self, name):
        if not self.enabled():
            return
        if self.closed.is_set():
            raise RuntimeError('Студия закрывается')
        exe, root, port, endpoint, required, args, extra = self.specification(name)
        url = self.url(name)
        if url not in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
            raise ValueError("Автозапуск поддерживает штатный локальный порт; для другого адреса отключите автозапуск")
        self.stop_except(name)
        if self.ready(url + endpoint):
            return  # Never adopt or terminate an independently running service.
        if name in self.owned:
            self.stop_one(name)
        with socket.socket() as sock:
            sock.settimeout(0.4)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                raise RuntimeError(f"Порт {port} уже занят. Запустите имеющийся сервис вручную или дождитесь готовности")
        for path in [exe, root, *map(Path,required)]:
            if not on_g(path).exists():
                raise FileNotFoundError(f"Не найден установленный компонент: {path}")
        env = self.settings.env()
        env.update(extra)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        log = self.settings.home / "logs" / f"managed-{name}.log"
        with self.lock:
            if self.closed.is_set():
                raise RuntimeError('Студия закрывается')
            with log.open("ab") as out:
                proc = subprocess.Popen([str(exe), *args], cwd=str(root), env=env,
                                        stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            self.owned[name] = proc
        try:
            deadline = time.monotonic() + 420
            while time.monotonic() < deadline:
                if self.closed.is_set():
                    raise RuntimeError('Студия закрывается')
                if proc.poll() is not None:
                    raise RuntimeError(f"{name} завершился при запуске. Журнал: {log}")
                if self.ready(url + endpoint):
                    return
                time.sleep(3)
            raise TimeoutError(f"{name} не запустился. Журнал: {log}")
        except BaseException:
            self.stop_one(name)
            raise

    def stop_one(self, name):
        with self.lock:
            proc = self.owned.pop(name, None)
        if proc is None or proc.poll() is not None:
            return
        # The exact PID belongs to this app's still-live Popen; /T includes venv launcher children.
        if os.name == "nt":
            subprocess.run(["taskkill","/PID",str(proc.pid),"/T","/F"], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),
                           timeout=15, check=False)
        else:
            proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)

    def stop_except(self, name=None):
        with self.lock:
            keys = list(self.owned)
        for key in keys:
            if key != name:
                self.stop_one(key)

    def close(self):
        self.closed.set()
        self.stop_except()
