import base64
import json
import shutil
import sqlite3
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from studio3 import continuity as cont, engines, media
from studio3.pipeline import Pipeline, edit_scenes
from studio3.storage import Store
from studio3.settings import Settings


def photo(n):
    return {"name": "test.png", "data": base64.b64encode(str(n).encode()).decode()}


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        guard = patch("studio3.settings.on_g", side_effect=lambda p: p.resolve())
        guard.start()
        self.addCleanup(guard.stop)
        self.cfg = Settings(tmp.name)
        self.store = Store(self.cfg)
        self.pipe = Pipeline(self.cfg, self.store)
        self.actors = [self.store.character(dict(name=name, description="denim",
                       photo=photo(name), angle=photo(name+"A"), profile=photo(name+"P")))
                       for name in ("A", "B", "C", "D", "E")]
        self.ids = [c["id"] for c in self.actors]
        self.p = self.store.project(dict(idea="rain", cinema=True, duration=4, narration=False,
            continuity="blue car", characters=self.ids, set_photo=photo("street")))
        self.pid = self.p["id"]
        self.folder = self.store.directory("projects", self.pid)
        self.s = dict(id=uuid.uuid4().hex, title="Shot", prompt="blink", keyframe_prompt="face",
                      voice="", character_ids=self.ids[:1], seconds=4, clip="", preview="",
                      keyframe="", voice_file="", blocking="A left", fps=24)
        self.p["scenes"] = [self.s]
        self.store.save("projects", self.p)

    def scene(self):
        return self.store.get("projects", self.pid)["scenes"][0]

    def job(self, action):
        key = self.store.enqueue(self.pid, action, self.s["id"])
        job = self.store.claim()
        try:
            self.pipe.execute(job)
        finally:
            self.store.finish(key, "completed")

    def select(self, kind, index):
        field = "keyframe" if kind == "frames" else "clip"
        return cont.choose(self.store, dict(id=self.pid, scene=self.s["id"], kind=kind,
                            index=index, file=self.scene()[kind][index][field]))

    def test_reference_order_and_prompts(self):
        prompt, refs, roles = cont.key_inputs(self.store,self.p,self.s)
        self.assertEqual([p.read_text() for p in refs], ["A","street","AA","AP"])
        self.assertIn("blue car", prompt)
        self.assertIn("A left", prompt)
        self.assertEqual(len(roles),4)
        self.s["character_ids"] = self.ids[1::-1]
        _, refs, _ = cont.key_inputs(self.store,self.p,self.s)
        self.assertEqual([p.read_text() for p in refs], ["B","A","street","BA"])
        self.s["use_set"] = False
        _, refs, _ = cont.key_inputs(self.store,self.p,self.s)
        self.assertEqual([p.read_text() for p in refs], ["B","A","BA","AA"])

    def test_no_silent_overflow_or_gpu_start(self):
        self.s["character_ids"] = self.ids[:4]
        with patch.object(self.pipe.services, "ensure") as start:
            with self.assertRaisesRegex(ValueError, "четырёх"):
                self.pipe.prepare_keyframes(self.p, self.folder, lambda x: None)
            start.assert_not_called()
        self.s["use_set"] = False
        self.assertEqual(len(cont.key_inputs(self.store,self.p,self.s)[1]),4)
        self.s["character_ids"] = self.ids
        with self.assertRaises(ValueError):
            cont.key_inputs(self.store,self.p,self.s)

    def test_snapshot_and_primary_replacement(self):
        c = self.store.character(dict(id=self.ids[0],name="A",description="new",photo=photo("new")))
        self.assertNotIn("angle",c)
        self.assertNotIn("profile",c)
        self.assertEqual(cont.key_inputs(self.store,self.p,self.s)[1][-1].read_text(),"AP")
        with self.assertRaises(ValueError):
            self.store.character(dict(name="B",description="desc",angle=photo("A")))

    def test_guard_invalid_job_or_selection(self):
        for key in ("take","frame"):
            with self.assertRaises(ValueError):
                self.store.enqueue(self.pid,key,uuid.uuid4().hex)
        with self.assertRaises(ValueError):
            self.store.enqueue(self.pid,"take",self.s["id"])
        with self.assertRaises(ValueError):
            cont.choose(self.store,dict(id=self.pid,scene=self.s["id"],kind="takes",index=-1))
        self.store.enqueue(self.pid,"frame",self.s["id"])
        with self.assertRaises(ValueError):
            cont.choose(self.store,dict(id=self.pid))

    def test_legacy_queue(self):
        with sqlite3.connect(self.store.db) as db:
            db.execute("ALTER TABLE jobs DROP COLUMN scene")
        store=Store(self.cfg)
        store.enqueue(self.pid,"plan")
        self.assertEqual(store.claim()["scene"],"")

    def test_native_fps_graph(self):
        g = engines.ltx_graph("blink",4,"file","ref.png",True,77,fps=24)
        self.assertEqual(g["5511"]["inputs"]["value"],24)
        self.assertEqual(g["5518:4849"]["inputs"]["fps"],["5014:5017",0])
        self.assertEqual(g["5516:4832"]["inputs"]["noise_seed"],77)
        self.assertEqual(g["5014:5561"]["inputs"]["values.a"],["5014:5017",0])
        with self.assertRaises(ValueError):
            engines.ltx_graph("a",4,"file","ref.png",True,77,fps=60)

    def test_selection_roundtrip_and_invalidation(self):
        def frame(settings, prompt, dest, refs, size, **kwargs):
            dest.write_bytes(b"frame")
        def render(settings, engine, prompt, seconds, dest, ref, **kwargs):
            self.assertEqual(ref.name, self.scene()["keyframe"])
            self.assertNotIn("denim", prompt)
            self.assertEqual(kwargs["fps"],24)
            dest.write_bytes(b"clip")
        with patch("studio3.keyframes.available",return_value=True), patch("studio3.keyframes.generate",side_effect=frame), \
             patch("studio3.engines.release_comfy"), patch("studio3.engines.render",side_effect=render), patch("studio3.media.preview"):
            self.job("frame")
            self.job("take")
            original = self.scene()
            self.job("frame")
            self.job("take")
            self.assertEqual(self.scene()["clip"],original["clip"])
            self.assertEqual(self.scene()["keyframe"],original["keyframe"])
            self.select("takes",1)
            new = self.scene()
            self.assertNotEqual(new["clip"],original["clip"])
            self.select("frames",1)
            self.assertFalse(self.scene()["clip"])
            self.job("take")
            self.select("frames",0)
            self.assertEqual(self.scene()["clip"],new["clip"])
            self.assertEqual(len(self.scene()["takes"]),2)
        edit_scenes(self.store,self.pid,{"scenes":[dict(self.scene(),fps=16)]})
        self.assertFalse(self.scene()["takes"])
        self.assertEqual(len(self.scene()["frames"]),2)
        edit_scenes(self.store,self.pid,{"scenes":[dict(self.scene(),blocking="right")]})
        self.assertFalse(self.scene()["frames"])
        self.assertFalse(self.scene()["keyframe"])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg")
    def test_real_export_of_selected_take(self):
        frames=[]
        for color in ("red","blue"):
            file=self.folder/(color+".mp4")
            media.run(self.cfg,"-f","lavfi","-i",f"color={color}:s=144x256:r=24","-t",4,"-c:v","libx264",file)
            frames.append(dict(clip=file.name,preview="",fps=24))
        self.s.update(clip="red.mp4",takes=frames)
        self.store.save("projects",self.p)
        self.select("takes",1)
        self.pipe.execute({"project":self.pid,"action":"export"})
        report=json.loads((self.folder/"qc.json").read_text())
        self.assertEqual(report["full_decode"],"passed")
        import subprocess
        rgb=subprocess.check_output([self.cfg.executable("ffmpeg"),"-v","error","-i",str(self.folder/"final.mp4"),
                                     "-vf","scale=1:1","-frames:v","1","-pix_fmt","rgb24","-f","rawvideo","-"])
        self.assertGreater(rgb[2],rgb[0]+150)
