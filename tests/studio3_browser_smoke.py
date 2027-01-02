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
            screenshot_dir=os.getenv("STUDIO3_SCREENSHOTS")
            if screenshot_dir:
                screenshots=Path(screenshot_dir)
                screenshots.mkdir(parents=True,exist_ok=True)
                page.wait_for_load_state("networkidle")
                page.locator('#createProject input[name="cinema"]').check()
                page.screenshot(path=str(screenshots/"01-video.png"),full_page=True)
                page.locator('#createProject input[name="cinema"]').uncheck()
                for tab,filename in (("photos","02-photo.png"),("characters","03-characters.png"),("videoEdits","04-editor.png"),("h3","05-h3.png"),("gallery","06-gallery.png")):
                    page.locator('[data-page="'+tab+'"]').click()
                    if tab=="videoEdits":
                        page.locator("#editTrim summary").click()
                    page.screenshot(path=str(screenshots/filename),full_page=True)
            # Exercise director before any actual rendering job is queued.
            page.locator('[data-page="h3"]').click()
            field=page.locator('#h3Form textarea[name="prompt"]')
            field.fill("A cat on a skateboard")
            page.locator("#h3Director summary").click()
            import json
            structured={"identity":"Same exact cat","environment":"Russian street",
                "camera":"Continuous low tracking shot","physics":"Wheels remain on asphalt",
                "timeline":[{"start":0,"end":5,"action":"Skates downhill unharmed"}],
                "sound":"Wheels and wind","music":"None","avoid":"No flicker"}
            with patch("studio3.director.engines.req",side_effect=[
                    {"data":[{"id":"Qwen4-local"}]},
                    {"choices":[{"message":{"content":json.dumps(structured)}}]}]):
                page.get_by_role("button",name="Улучшить через Qwen4",exact=True).click()
                page.get_by_text("Готово: Qwen4-local.",exact=False).wait_for()
            assert field.input_value()=="A cat on a skateboard"
            page.get_by_role("button",name="Применить к видео",exact=True).click()
            assert "subject_definitions:" in field.input_value()
            page.get_by_role("button",name="Сохранить в библиотеку",exact=True).click()
            page.get_by_text("Промпт сохранён локально.").wait_for()
            page.get_by_role("button",name="Сохранить оценку",exact=True).click()
            page.get_by_text("Оценка сохранена.",exact=False).wait_for()
            assert not worker.store.jobs()
            page.get_by_role("button",name="Фото",exact=False).first.click()
            page.locator("#revealPrivate").click()
            page.locator('#libraryForm input[name="pin"]').fill("123456")
            page.locator('#libraryForm input[name="confirm"]').fill("123456")
            page.locator("#libraryForm button.primary").click()
            page.get_by_text("Библиотека разблокирована.").wait_for()
            page.locator("#photoForm textarea").fill("Studio photo smoke")
            page.locator('#photoForm input[name="private"]').check()
            page.locator("#photoForm button.primary").click()
            page.get_by_text("Задача добавлена в очередь.").wait_for()
            page.get_by_role("heading",name="Studio photo smoke").wait_for()
            page.locator("#revealPrivate").click()
            page.get_by_role("heading",name="Studio photo smoke").wait_for(state="hidden")
            page.locator("#revealPrivate").click()
            page.locator('#libraryForm input[name="pin"]').fill("123456")
            page.locator("#libraryForm button.primary").click()
            page.get_by_role("heading",name="Studio photo smoke").wait_for()
            page.locator("#revealPrivate").click()
            page.get_by_role("heading",name="Studio photo smoke").wait_for(state="hidden")
            page.locator('[data-page="project"]').click()
            page.locator("#manualMode").click()
            page.locator('#manualVideo textarea[name="prompt"]').fill("Camera pans along a quiet street")
            page.locator('#manualVideo button[type="submit"].primary').click()
            page.get_by_role("heading",name="Camera pans along a quiet street").wait_for()
            page.locator('[data-page="videoEdits"]').click()
            page.locator('#videoEditForm select[name="mode"]').select_option("night")
            assert not page.locator("#editReferenceLabel").is_visible()
            source=Path(root)/"smoke.mp4"
            subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-f","lavfi","-i","color=blue:s=96x64:r=24:d=7","-c:v","libx264","-pix_fmt","yuv420p",str(source)],check=True)
            page.locator('#videoEditForm input[name="video"]').set_input_files(str(source))
            if not page.locator("#editTrim").evaluate("(e)=>e.open"):
                page.locator("#editTrim summary").click()
            page.locator('#videoEditForm input[name="trim"]').check()
            page.locator('#videoEditForm input[name="trimStart"]').fill("2")
            page.locator('#videoEditForm input[name="trimLength"]').fill("3")
            page.locator('#videoEditForm input[name="authorized"]').check()
            page.locator('#videoEditForm button.primary').click()
            page.get_by_role("heading",name="День → ночь").wait_for()
            page.locator('[data-page="h3"]').click()
            page.locator('#h3Form textarea[name="prompt"]').fill("A lantern at a fictional railway station")
            page.locator('#h3Form input[name="synthetic_notice"]').check()
            page.locator('#h3Form button[type=submit].primary').click()
            page.get_by_role("heading",name="MiniMax H3 FL2VA 33B (INT8)").wait_for()
            # Add a verified real MP4 to the explicit import library and test gallery controls.
            from studio3.gallery import import_file
            with patch("studio3.gallery.on_g",side_effect=lambda p:p.resolve()):
                import_file(worker.store,source,"Проверка галереи")
            page.locator('[data-page="gallery"]').click()
            page.get_by_role("heading",name="Проверка галереи").wait_for()
            assert page.locator("#galleryList video").count()==1
            page.locator("#gallerySearch").fill("не существует")
            assert page.locator("#galleryList video").count()==0
            page.locator("#gallerySearch").fill("")
            page.locator("#galleryEngine").select_option("Импорт")
            assert page.locator("#galleryList video").count()==1
            assert page.get_by_role("link",name="Скачать MP4").count()==1
            page.locator('[data-page="loras"]').click()
            page.get_by_role("heading",name="Библиотека LoRA").wait_for()
            page.get_by_role("heading",name="Повседневная фотография").wait_for()
            page.locator("#loraFamily").select_option("SDXL")
            assert page.locator("#loraList article").count()==1
            page.locator('[data-page="photos"]').click()
            page.locator('#photoForm select[name="engine"]').select_option("sdxl")
            assert page.locator("#sdxlPhoto").is_visible()
            assert page.locator('#photoForm input[name="refs"]').is_disabled()
            page.locator('#photoForm select[name="engine"]').select_option("flux2")
            assert not page.locator("#sdxlPhoto").is_visible()
            page.locator('[data-page="queue"]').click()
            page.get_by_text("Проект видеоредактора").wait_for()
            assert worker.store.list("edits")[0]["segment"]=={"start":2,"length":3}
            assert not errors,errors
            browser.close()
            assert {job["action"] for job in worker.store.jobs()}=={"photo_render","render","video_edit","h3_render"}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
print("Studio 3 UI and queue smoke passed")
