"""Optional browser smoke test; run on a development or CI machine with Playwright."""
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.request

from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as temp:
    # App enforces G: on Windows; browser smoke is run on CI Linux.
    args=[sys.executable,"-m","studio2.app","--home",temp,"--port","8792","--no-browser"]
    proc=subprocess.Popen(args,cwd=ROOT)
    try:
        for retry in range(50):
            try:
                with urllib.request.urlopen("http://127.0.0.1:8792/",timeout=.25) as response:
                    if response.status==200: break
            except OSError:
                time.sleep(.1)
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=True)
            page=browser.new_page(viewport={"width":1440,"height":900})
            errors=[]
            page.on("pageerror",lambda error:errors.append(str(error)))
            page.goto("http://127.0.0.1:8792/")
            page.get_by_role("heading",name="От идеи до фильма").wait_for()
            page.locator('[data-page="characters"]').click()
            page.locator('#characterForm input[name="name"]').fill("Кот Василий")
            page.locator('#characterForm textarea[name="description"]').fill("Пушистый серый кот")
            page.get_by_role("button",name="Сохранить персонажа").click()
            page.get_by_role("heading",name="Кот Василий").wait_for()
            page.locator('[data-page="project"]').click()
            page.locator('#createProject textarea[name="idea"]').fill("Кот смотрит на город")
            page.get_by_role("button",name="Создать раскадровку").click()
            page.locator("#projectInfo h2").get_by_text("Кот смотрит на город").wait_for()
            page.locator('[data-page="queue"]').click()
            page.get_by_text("Раскадровка",exact=True).wait_for()
            assert not errors, errors
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=15)
