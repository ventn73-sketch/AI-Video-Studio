"""Native Windows window powered by WebView2. The inference server stays local."""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import traceback
from pathlib import Path

from .app import build_server
from .settings import Settings, on_g
from .storage import ident


class DesktopBridge:
    """Only reveal the output folder of an existing Studio project."""
    def __init__(self, settings):
        self.settings = settings

    def open_project_folder(self, project_id):
        return self._open_folder("projects", project_id)

    def open_h3_folder(self, project_id):
        return self._open_folder("h3", project_id)

    def open_photo_folder(self, project_id):
        return self._open_folder("photos", project_id)

    def _open_folder(self, group, project_id):
        root = (self.settings.home / group).resolve()
        folder = on_g(root / ident(project_id))
        if folder.parent != root or not (folder / "data.json").is_file():
            raise ValueError("Проект не найден")
        if group=="photos" and json.loads((folder / "data.json").read_text(encoding="utf-8")).get("private"):
            raise PermissionError("Приватные проекты открываются только внутри студии")
        os.startfile(str(folder))
        return True


def desktop_profile(settings):
    profile = on_g(settings.home / "cache" / "webview2")
    profile.mkdir(parents=True, exist_ok=True)
    os.environ.update(settings.env())
    os.environ["WEBVIEW2_USER_DATA_FOLDER"] = str(profile)
    return profile


def start_desktop(settings, port=8788, smoke=False):
    profile = desktop_profile(settings)
    try:
        import webview
    except ImportError as exc:
        raise RuntimeError("Отсутствует pywebview. Повторно запустите Install-Studio3.ps1.") from exc
    server, worker = build_server(settings, port)
    worker.start()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    result = []
    window = None
    try:
        webview.settings["ALLOW_DOWNLOADS"] = False
        webview.settings["ALLOW_FILE_URLS"] = False
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
        url = f"http://127.0.0.1:{server.server_port}/?desktop=1"
        window = webview.create_window(
            "AI Video Studio 3.0", url, js_api=DesktopBridge(settings),
            width=1420, height=920, min_size=(920, 640), resizable=True,
            confirm_close=not smoke, background_color="#0b1019",
        )
        def smoke_check():
            try:
                if not window.events.loaded.wait(30):
                    raise RuntimeError("WebView2 не загрузил локальный интерфейс")
                title = window.evaluate_js("document.title")
                heading = window.evaluate_js("document.querySelector('h1').textContent")
                capable = window.evaluate_js("typeof fetch === 'function' && typeof URLSearchParams === 'function'")
                if title != "AI Video Studio 3.0" or heading != "От идеи до фильма" or not capable:
                    raise RuntimeError(f"Неверная страница: {title!r}, {heading!r}")
                result.append(True)
                print("Native WebView2 smoke passed", flush=True)
            except Exception as exc:
                result.append(exc)
            finally:
                window.destroy()
        webview.start(smoke_check if smoke else None, gui="edgechromium",
                      debug=False, private_mode=False, storage_path=str(profile))
        if smoke and result != [True]:
            raise RuntimeError("Native smoke failed: " + str(result))
    finally:
        worker.shutdown()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def main():
    parser = argparse.ArgumentParser(description="AI Video Studio 3.0 — приложение Windows")
    parser.add_argument("--home")
    parser.add_argument("--port", type=int, default=8788)
    parser.add_argument("--smoke-test", action="store_true", help="Автоматическая проверка нативного окна")
    args = parser.parse_args()
    if os.name != "nt":
        raise SystemExit("Desktop version requires Windows; python -m studio3.app runs the browser interface.")
    settings = None
    try:
        settings = Settings(args.home)
        if sys.stdout is None or sys.stderr is None:
            log = (settings.home / "logs" / "desktop.log").open("a", encoding="utf-8", buffering=1)
            sys.stdout = sys.stderr = log
        start_desktop(settings, args.port, args.smoke_test)
    except Exception as exc:
        if args.smoke_test:
            raise
        if settings:
            with (settings.home / "logs" / "desktop.log").open("a", encoding="utf-8") as log:
                traceback.print_exc(file=log)
        # pythonw has no console; make failures visible instead of disappearing.
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, str(exc), "AI Video Studio 3.0 — ошибка", 0x10)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
