import base64
import json
import os
import re
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from unittest.mock import patch

from studio2 import engines, media
from studio2.app import build_server
from studio2.desktop import DesktopBridge, desktop_profile
from studio2.pipeline import Pipeline, edit_scenes
from studio2.settings import Settings, local, comfy_directories, first_existing
from studio2.storage import Store

# CI Windows test workspace is not necessarily G:. The production guard is
# exercised separately; test fixtures explicitly bypass it for isolated temp.
class Studio2Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.guard=patch("studio2.settings.on_g",side_effect=lambda p:p.resolve())
        self.guard.start()
        self.addCleanup(self.guard.stop)
        self.settings=Settings(self.temp.name)
        self.store=Store(self.settings)

    def project(self,**kwargs):
        return self.store.project({"idea":"Кот у окна","duration":10,**kwargs})

    def scene(self,seconds=5):
        return {"id":uuid.uuid4().hex,"title":"Кадр","prompt":"Cat at window","seconds":seconds,
                "voice":"","character_ids":[],"clip":"","preview":"","voice_file":""}

    def test_existing_install_layout(self):
        root=Path(self.temp.name)/"comfy"
        for name in ("input","output"):
            (root/name).mkdir(parents=True,exist_ok=True)
        self.assertEqual(comfy_directories(root),root)
        for name in ("input","output"):
            (root/"ComfyUI"/name).mkdir(parents=True,exist_ok=True)
        self.assertEqual(comfy_directories(root),root/"ComfyUI")
        first=root/"venv"/"Scripts"/"python.exe"
        second=root/"Scripts"/"python.exe"
        second.parent.mkdir(parents=True)
        second.touch()
        self.assertEqual(first_existing((first,second)),second)

    def test_desktop_profile_and_safe_project_reveal(self):
        project=self.project()
        with patch("studio2.desktop.on_g",side_effect=lambda p:p.resolve()),patch.dict(os.environ),patch("os.startfile",create=True) as reveal:
            profile=desktop_profile(self.settings)
            self.assertEqual(profile,self.settings.home/"cache"/"webview2")
            self.assertEqual(os.environ["WEBVIEW2_USER_DATA_FOLDER"],str(profile))
            self.assertTrue(DesktopBridge(self.settings).open_project_folder(project["id"]))
            self.assertEqual(Path(reveal.call_args.args[0]),self.store.directory("projects",project["id"]))
            with self.assertRaises(ValueError):
                DesktopBridge(self.settings).open_project_folder("../secret")

    def test_local_guard(self):
        for url in ("https://api.openai.com","http://example.com","http://localhost.evil.com","http://user@localhost"):
            with self.assertRaises(ValueError):
                local(url)
        self.assertEqual(local("http://127.0.0.1:1235/v1"),"http://127.0.0.1:1235/v1")

    def test_character_photo_and_voice_consent(self):
        c=self.store.character({"name":"Кот","description":"серый","photo":{"name":"cat.png","data":base64.b64encode(b"fixture").decode()}})
        self.assertTrue(self.store.asset("characters",c["id"],c["photo"]).is_file())
        with self.assertRaises(ValueError):
            self.store.character({"name":"Кот","description":"серый","voice":{"name":"voice.wav","data":"YQ=="}})
        with self.assertRaises(ValueError):
            self.store.asset("characters",c["id"],"../data.json")
        p=self.project(characters=[c["id"]])
        self.assertEqual(p["characters"][0]["photo"],c["photo"])

    def test_queue_is_atomic(self):
        p=self.project()
        job=self.store.enqueue(p["id"],"auto")
        with self.assertRaises(ValueError):
            self.store.enqueue(p["id"],"render")
        self.assertEqual(self.store.claim()["id"],job)
        self.assertIsNone(self.store.claim())
        self.assertEqual(Store(self.settings).jobs()[0]["state"],"interrupted")

    def test_cancel_only_queued(self):
        p=self.project()
        job=self.store.enqueue(p["id"],"render")
        self.store.cancel(job)
        self.assertEqual(self.store.jobs()[0]["state"],"cancelled")
        self.assertIsNone(self.store.claim())
        with self.assertRaises(ValueError):
            self.store.cancel(job)

    def test_local_adapter_payloads(self):
        cfg=self.settings.data["engines"]["wan"]
        with self.assertRaises(ValueError):
            engines.wan_graph(cfg,"test",4,"test")
        graph=engines.ltx_graph("test",4,"file","placeholder.png",False,42)
        self.assertFalse(graph["5014:5506"]["inputs"]["value"])
        self.assertEqual(graph["4852"]["inputs"]["filename_prefix"],"file")
        with self.assertRaises(RuntimeError):
            engines.validate_graph(graph,{})
        with patch("studio2.engines.req",side_effect=[{"data":{"task_id":"test"}},{"data":[{"status":2,"result":"failure"}]}]) as fake:
            with self.assertRaisesRegex(RuntimeError,"ACE-Step"):
                engines.music(self.settings,"original instrumental",10,Path(self.temp.name)/"music.wav")
            self.assertEqual(fake.call_args_list[0].args[1]["lyrics"],"[Instrumental]")
            self.assertEqual(fake.call_args_list[1].args[1]["task_id_list"],["test"])

    def test_scene_invalidation(self):
        p=self.project()
        s=self.scene()
        s.update(clip="clip.mp4",voice_file="voice.wav")
        p["scenes"]=[s]
        self.store.save("projects",p)
        s2={**s,"voice":"Новое"}
        p=edit_scenes(self.store,p["id"],{"scenes":[s2]})
        self.assertEqual(p["scenes"][0]["clip"],"clip.mp4")
        self.assertEqual(p["scenes"][0]["voice_file"],"")
        p=edit_scenes(self.store,p["id"],{"scenes":[{**s2,"prompt":"Different"}]})
        self.assertEqual(p["scenes"][0]["clip"],"")

    def test_character_preview_preserves_original_photo(self):
        character=self.store.character({"name":"Кот","description":"серый","photo":{"name":"cat.png","data":"YQ=="}})
        id=character["id"]
        original=character["photo"]
        with patch("studio2.engines.release_comfy"),patch("studio2.engines.render") as render,patch("studio2.media.preview"):
            Pipeline(self.settings,self.store).execute({"project":id,"action":"portrait"})
            self.assertEqual(render.call_args.args[-1].name,original)
        self.assertEqual(self.store.get("characters",id)["photo"],original)
        with patch("studio2.engines.release_comfy"),patch("studio2.engines.voice") as voice:
            Pipeline(self.settings,self.store).execute({"project":id,"action":"voice_preview"})
            self.assertIn("Это мой голос",voice.call_args.args[1])
        self.assertTrue(self.store.get("characters",id)["voice_preview"].endswith(".wav"))

    def test_export_never_silently_discards_requested_voice(self):
        p=self.project(duration=4)
        s=self.scene(4)
        folder=self.store.directory("projects",p["id"])
        (folder/"clip.mp4").write_bytes(b"fixture")
        s.update(clip="clip.mp4",voice="Привет")
        p["scenes"]=[s]
        self.store.save("projects",p)
        with self.assertRaisesRegex(ValueError,"озвучку"):
            Pipeline(self.settings,self.store).execute({"project":p["id"],"action":"export"})

    def test_qwen_structured_json(self):
        p=self.project()
        payload={"scenes":[{"title":"Кадр","prompt":"A photo realistic cat","character_ids":[],"voice":""}]*2}
        answers=[{"data":[{"id":"Qwen4-35b"}]},{"choices":[{"message":{"content":json.dumps(payload)}}]}]
        with patch("studio2.engines.req",side_effect=answers) as fetch:
            scenes,_=engines.plan(self.settings,p)
            self.assertEqual(sum(s["seconds"] for s in scenes),10)
            self.assertEqual(len(scenes),2)
            self.assertFalse(fetch.call_args.args[1]["chat_template_kwargs"]["enable_thinking"])

    def test_graph_integrity(self):
        ltx=engines.ltx_graph("cat",4,"test","cat.png",True,123)
        self.assertTrue(ltx["5014:5506"]["inputs"]["value"])
        self.assertFalse(any("API" in n["class_type"] for n in ltx.values()))
        wan=engines.wan_graph({"high":"H","low":"L","clip":"C","vae":"V"},"cat",4,"test","cat.png")
        self.assertEqual(wan["10"]["inputs"]["length"],65)
        self.assertEqual(wan["12"]["inputs"]["latent_image"],["11",0])
        for graph in (ltx,wan):
            for node in graph.values():
                for val in node["inputs"].values():
                    if isinstance(val,list) and len(val)==2 and isinstance(val[0],str):
                        self.assertIn(val[0],graph)

    def test_http_real_entrypoint(self):
        server,worker=build_server(self.settings,0)
        t=threading.Thread(target=server.serve_forever,daemon=True)
        t.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base=f"http://127.0.0.1:{server.server_port}"
        direct=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with direct.open(base) as r:
            source=r.read().decode()
        token=re.search(r'name="studio-token" content="([^"]+)"',source)[1]
        with direct.open(base+"/api/state") as r:
            self.assertEqual(json.load(r)["projects"],[])
        body=json.dumps({"idea":"Тест","duration":10}).encode()
        with self.assertRaises(urllib.error.HTTPError) as exc:
            direct.open(urllib.request.Request(base+"/api/projects",data=body))
        self.assertEqual(exc.exception.code,403)
        request=urllib.request.Request(base+"/api/projects",data=body,headers={"X-Studio-Token":token,"Content-Type":"application/json"})
        with direct.open(request) as r:
            self.assertEqual(json.load(r)["idea"],"Тест")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg required")
    def test_real_ffmpeg_export_and_qc(self):
        p=self.project(narration=False)
        folder=self.store.directory("projects",p["id"])
        s1,s2=self.scene(2),self.scene(2)
        for n,s in enumerate((s1,s2)):
            clip=folder/f"clip{n}.mp4"
            media.run(self.settings,"-f","lavfi","-i",f"color={'red' if n else 'blue'}:s=288x512:r=16","-f","lavfi","-i","sine=frequency=400:sample_rate=48000","-t",2,"-c:v","libx264","-c:a","aac",clip)
            s["clip"]=clip.name
        p["scenes"]=[s1,s2]
        final,report=media.export(self.settings,p,folder)
        self.assertTrue(final.is_file())
        self.assertAlmostEqual(report["duration_seconds"],4,delta=.3)
        self.assertEqual(report["full_decode"],"passed")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg required")
    def test_pipeline_real_export_with_mocked_generation(self):
        p=self.project(duration=4,narration=False)
        s=self.scene(4)
        def render(settings,engine,prompt,seconds,dest,ref):
            media.run(settings,"-f","lavfi","-i","color=green:s=288x512:r=16","-t",seconds,"-c:v","libx264",dest)
        with patch("studio2.engines.plan",return_value=([s],"original instrumental")),patch("studio2.engines.release_comfy"),patch("studio2.engines.render",side_effect=render):
            Pipeline(self.settings,self.store).execute({"project":p["id"],"action":"auto"})
        p=self.store.get("projects",p["id"])
        self.assertEqual(p["state"],"completed")
        self.assertEqual(p["qc"]["full_decode"],"passed")
        self.assertTrue((self.store.directory("projects",p["id"])/p["final"]).is_file())


if __name__=="__main__":
    unittest.main()
