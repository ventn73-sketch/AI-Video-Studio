import base64
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from studio3 import media, video_edits, wangp_worker
from studio3.pipeline import Pipeline
from studio3.settings import Settings
from studio3.storage import Store


class EditorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        guard = patch("studio3.settings.on_g", side_effect=lambda p: p.resolve())
        guard.start()
        self.addCleanup(guard.stop)
        self.settings = Settings(self.temp.name)
        self.store = Store(self.settings)
        self.pipe = Pipeline(self.settings, self.store)
        self.vid = {"name": "clip.mp4", "data": base64.b64encode(b"fixture_source").decode()}
        self.img = {"name": "garment.png", "data": base64.b64encode(b"fixture_ref").decode()}
        self.info = {"format": {"duration": "4"}, "streams": [{"codec_type": "video", "width": 832, "height": 480}]}

    def create(self, **kw):
        body = dict(mode="wardrobe", video=self.vid, reference=self.img, authorized=True, private=True)
        body.update(kw)
        with patch("studio3.media.probe", return_value=self.info):
            return video_edits.create(self.store, body)

    def test_guard_and_queue(self):
        for opts in ({"authorized": False}, {"mode": "actor"}, {"mode": "unknown"},
                     {"reference": None}):
            with self.assertRaises(ValueError):
                self.create(**opts)
        self.assertEqual(self.store.list("edits"), [])
        p = self.create()
        self.assertTrue(p["private"])
        jid = self.store.enqueue(p["id"], "video_edit")
        with self.assertRaises(ValueError):
            self.store.enqueue(p["id"], "video_edit")
        self.assertEqual(self.store.claim()["id"], jid)
        self.assertEqual(self.store.asset("edits", p["id"], p["source"]).read_bytes(), b"fixture_source")

    def test_missing_backend_explicit(self):
        p = self.create()
        self.store.enqueue(p["id"], "video_edit")
        with patch("studio3.video_edits.config", side_effect=FileNotFoundError("WanGP missing")):
            with self.assertRaises(FileNotFoundError):
                self.pipe.execute(self.store.claim())
        q = self.store.get("edits", p["id"])
        self.assertEqual(q["state"], "failed")
        self.assertIn("WanGP missing", q["error"])
        self.assertEqual(q["results"], [])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_real_export_with_simulated_gpu(self):
        input_file = Path(self.temp.name) / "input.mp4"
        media.run(self.settings, "-f", "lavfi", "-i", "color=blue:s=96x64:r=24:d=3",
                  "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-shortest",
                  "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", input_file)
        self.vid = {"name": "clip.mp4", "data": base64.b64encode(input_file.read_bytes()).decode()}
        p = video_edits.create(self.store, dict(mode="night", video=self.vid, authorized=True))
        source = self.store.asset("edits", p["id"], p["source"])
        original = source.read_bytes()
        def fake_run(args, **kwargs):
            request = json.loads(Path(args[-2]).read_text(encoding="utf-8"))
            out = Path(request["output"]) / "result.mp4"
            shutil.copyfile(source, out)
            Path(args[-1]).write_text(json.dumps({"ok": True, "file": str(out),
                                                  "model": "test_model", "seed": 42}), encoding="utf-8")
            return SimpleNamespace(returncode=0)
        # Only worker subprocess simulated; FFmpeg must remain real.
        original_run = subprocess.run
        def dispatch(args, **kwargs):
            return fake_run(args, **kwargs) if len(args)>2 and args[1]=="-I" else original_run(args, **kwargs)
        with patch("studio3.video_edits.config", return_value=(Path(self.temp.name), Path(sys.executable))), patch("subprocess.run", side_effect=dispatch):
            self.store.enqueue(p["id"], "video_edit")
            self.pipe.execute(self.store.claim())
        q = self.store.get("edits", p["id"])
        self.assertEqual(q["state"], "completed")
        self.assertEqual(q["results"][0]["visual_review"], "required")
        self.assertEqual(source.read_bytes(), original)
        final = self.store.asset("edits", p["id"], q["results"][0]["file"])
        info = media.probe(self.settings, final)
        self.assertTrue(any(s["codec_type"]=="audio" for s in info["streams"]))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_trim_preserves_original_and_audio(self):
        path = Path(self.temp.name) / "long.mp4"
        media.run(self.settings, "-f", "lavfi", "-i", "testsrc2=s=96x64:r=24:d=8",
                  "-f", "lavfi", "-i", "sine=frequency=440:duration=8", "-shortest",
                  "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", path)
        video={"name":"long.mp4","data":base64.b64encode(path.read_bytes()).decode()}
        body=dict(mode="night",video=video,authorized=True)
        for segment in (None,dict(start=7,length=4),dict(start=-1,length=3),dict(start=0,length=6)):
            with self.assertRaises(ValueError):
                video_edits.create(self.store,dict(body,segment=segment))
        p=video_edits.create(self.store,dict(body,segment=dict(start=2,length=3)))
        original=self.store.asset("edits",p["id"],p["source"])
        clip=self.store.asset("edits",p["id"],p["clip"])
        self.assertNotEqual(original,clip)
        self.assertEqual(original.read_bytes(),path.read_bytes())
        self.assertAlmostEqual(media.duration(self.settings,clip),3,delta=.15)
        self.assertTrue(any(s["codec_type"]=="audio" for s in media.probe(self.settings,clip)["streams"]))

    def test_worker_uses_local_template_and_checks_availability(self):
        root = Path(self.temp.name)
        work = root / "project" / "run"
        work.mkdir(parents=True)
        source = work.parent / "source.mp4"
        reference = work.parent / "ref.png"
        source.write_bytes(b"source")
        reference.write_bytes(b"ref")
        for mode, (rel, model, prompt) in wangp_worker.RECIPES.items():
            tpl = root / "shared" / "deepy" / "settings" / rel
            tpl.parent.mkdir(parents=True, exist_ok=True)
            tpl.write_text(json.dumps({"model_type": model, "video_prompt_type": "sample", "type": "label"}), encoding="utf-8")
            request = dict(mode=mode, source=str(source), reference=str(reference),
                           seconds=4, root=str(root), output=str(work), portrait=True)
            session = Mock()
            session.get_model_schema.return_value = {"metadata": {"fps": 24, "frames_minimum": 1, "frames_steps": 4, "frames_maximum": 200}}
            session.get_model_availability.return_value = {"available": False}
            with self.assertRaisesRegex(RuntimeError, "Модель не установлена"):
                wangp_worker.run(request, Mock(return_value=session))
            session.submit_task.assert_not_called()
            session.close.assert_called_once()
            candidate = work / "generated.mp4"
            candidate.write_bytes(b"result")
            session.get_model_availability.return_value = {"available": True}
            session.submit_task.return_value.result.return_value = SimpleNamespace(success=True, generated_files=[str(candidate)])
            result = wangp_worker.run(request, Mock(return_value=session))
            self.assertEqual(result["model"], model)
            task = session.submit_task.call_args.args[0]
            self.assertEqual(task["video_guide"], str(source))
            self.assertEqual(task["resolution"], "480x832")
            self.assertNotIn("type", task)
            self.assertEqual(task["video_length"], 97)
            if mode != "night":
                self.assertEqual(task["image_refs"], [str(reference)])
