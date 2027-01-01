import base64
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from studio3.settings import Settings
from studio3.storage import Store
from studio3.pipeline import Pipeline
from studio3 import photos


class Studio3Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        guard=patch("studio3.settings.on_g",side_effect=lambda p:p.resolve())
        guard.start(); self.addCleanup(guard.stop)
        self.cfg=Settings(tmp.name)
        self.store=Store(self.cfg)
        self.pipe=Pipeline(self.cfg,self.store)
        self.img=dict(name="input.png",data=base64.b64encode(b"fixture").decode())

    def test_photo_manual_and_variants(self):
        p=photos.create(self.store,dict(prompt="edit jacket",refs=[self.img],seed=9,private=True))
        self.assertTrue(p["private"])
        self.assertEqual(p["seed"],9)
        ref=self.store.asset("photos",p["id"],p["refs"][0])
        def fake(settings,prompt,dest,refs,size,seed):
            self.assertEqual(prompt,"edit jacket")
            self.assertEqual(refs,[ref])
            dest.write_bytes(b"edited")
        with patch("studio3.keyframes.available",return_value=True),patch("studio3.engines.release_comfy"),patch("studio3.keyframes.generate",side_effect=fake):
            for i in range(2):
                job=self.store.enqueue(p["id"],"photo_render")
                self.pipe.execute(self.store.claim())
                self.store.finish(job,"completed")
        final=self.store.get("photos",p["id"])
        self.assertEqual(len(final["results"]),2)
        self.assertEqual(final["results"][0]["seed"],9)
        self.assertNotEqual(final["results"][0]["file"],final["results"][1]["file"])
        self.assertEqual(ref.read_bytes(),b"fixture")
        self.assertEqual(final["state"],"completed")

    def test_photo_reuses_authorized_character_and_snapshots_refs(self):
        c=self.store.character(dict(name="Fictional explorer",description="Raincoat",photo=self.img,angle=self.img))
        data=dict(prompt="Portrait in a mountain landscape",character_id=c["id"],refs=[self.img])
        with self.assertRaises(ValueError):
            photos.create(self.store,data)
        p=photos.create(self.store,dict(data,reference_authorized=True))
        self.assertEqual(p["character_id"],c["id"])
        self.assertEqual(len(p["refs"]),3)
        self.assertEqual(len(set(p["refs"])),3)
        self.assertEqual(self.store.asset("photos",p["id"],p["refs"][0]).read_bytes(),b"fixture")
        self.store.asset("characters",c["id"],c["photo"]).write_bytes(b"changed")
        self.assertEqual(self.store.asset("photos",p["id"],p["refs"][0]).read_bytes(),b"fixture")
        with self.assertRaises(ValueError):
            photos.create(self.store,dict(data,reference_authorized=True,refs=[self.img]*3))

    def test_photo_rejects_bad_inputs(self):
        for data in (dict(prompt=""),dict(prompt="a",refs=[self.img]*5),dict(prompt="a",seed=-1),
                     dict(prompt="a",engine="unknown"),dict(prompt="a",refs=[dict(name="evil.wav",data="YQ==")])):
            with self.assertRaises(ValueError):
                photos.create(self.store,data)

    def test_manual_video_skips_qwen(self):
        p=photos.manual_video(self.store,dict(prompt="slowly looks at camera",reference=self.img,duration=2,engine="wan"))
        ref=self.store.asset("projects",p["id"],p["scenes"][0]["keyframe"])
        with patch("studio3.engines.plan") as qwen,patch("studio3.engines.release_comfy"),patch("studio3.engines.render") as render,patch("studio3.media.preview"):
            self.pipe.render_shot(p,p["scenes"][0],self.store.directory("projects",p["id"]))
            self.assertEqual(render.call_args.args[5],ref)
            qwen.assert_not_called()
        self.assertEqual(p["duration"],2)
        self.assertEqual(p["scenes"][0]["engine"] if "engine" in p["scenes"][0] else p["engine"],"wan")

    def test_private_storage_group(self):
        p=photos.create(self.store,dict(prompt="test"))
        with self.assertRaises(ValueError):
            self.store.asset("photos",p["id"],"../secret")
        self.assertEqual(self.store.list("projects"),[])
        self.assertEqual(self.store.list("photos")[0]["id"],p["id"])
