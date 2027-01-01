"""Exercise the real local HTTP API and the Studio 3 screens. No GPU jobs."""
from pathlib import Path
import sys
import tempfile
import threading
import subprocess
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from playwright.sync_api import sync_playwright
from studio3.app import build_server
from studio3.settings import Settings

with tempfile.TemporaryDirectory() as root, patch("studio3.settings.on_g",side_effect=lambda p:p.resolve()):
    settings=Settings(root)
    server,worker=build_server(settings,0)
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    try:
        import os
        with sync_playwright() as p:
            options={"headless":True}
            if os.getenv("STUDIO3_CHROMIUM"):
                options["executable_path"]=os.environ["STUDIO3_CHROMIUM"]
            browser=p.chromium.launch(**options)
            page=browser.new_page(viewport={"width":1300,"height":840})
            errors=[]
            page.on("pageerror",lambda ex:errors.append(str(ex)))
            page.goto("http://127.0.0.1:"+str(server.server_port)+"/")
            page.get_by_role("button",name="Фото",exact=False).first.click()
            page.locator("#photoForm textarea").fill("Studio photo smoke")
            page.locator('#photoForm input[name="private"]').check()
            page.locator("#photoForm button.primary").click()
            page.get_by_text("Задача добавлена в очередь.").wait_for()
            assert not page.get_by_role("heading",name="Studio photo smoke").is_visible()
            page.locator("#revealPrivate").click()
            page.get_by_role("heading",name="Studio photo smoke").wait_for()
            page.locator("#revealPrivate").click()
            assert not page.get_by_role("heading",name="Studio photo smoke").is_visible()
            page.locator('[data-page="project"]').click()
            page.locator("#manualMode").click()
            page.locator("#manualVideo textarea").fill("Camera pans along a quiet street")
            page.locator("#manualVideo button.primary").click()
            page.get_by_role("heading",name="Camera pans along a quiet street").wait_for()
            page.locator('[data-page="videoEdits"]').click()
            page.locator('#videoEditForm select[name="mode"]').select_option("night")
            assert not page.locator("#editReferenceLabel").is_visible()
            source=Path(root)/"smoke.mp4"
            subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-f","lavfi","-i","color=blue:s=96x64:r=24:d=3","-c:v","libx264","-pix_fmt","yuv420p",str(source)],check=True)
            page.locator('#videoEditForm input[name="video"]').set_input_files(str(source))
            page.locator('#videoEditForm input[name="authorized"]').check()
            page.locator('#videoEditForm button.primary').click()
            page.get_by_role("heading",name="День → ночь").wait_for()
            page.locator('[data-page="queue"]').click()
            page.get_by_text("Проект фото").wait_for()
            assert not errors,errors
            browser.close()
            assert {job["action"] for job in worker.store.jobs()}=={"photo_render","render","video_edit"}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
print("Studio 3 UI and queue smoke passed")
