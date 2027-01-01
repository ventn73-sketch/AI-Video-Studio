import base64
import json
import tempfile
import shutil
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from studio3 import h3, h3_worker, media
from studio3.settings import Settings
from studio3.storage import Store
from studio3.pipeline import Pipeline


class FakeSession:
    def __init__(self):
        self.data=None
        self.closed=False
    def get_default_settings(self, model):
        return {"model_type":model,"num_inference_steps":50,"image_prompt_type":"T","video_prompt_type":""}
    def get_model_def(self, model):
        return {"system_configs":{"_id":"text_encoder","nvfp4_awq":{}},
                "system_configs2":{"_id":"video_vae","int8_convrot":{}}}
    def submit_task(self,data):
        self.data=data
        return SimpleNamespace(result=lambda:SimpleNamespace(success=True,generated_files=[str(self.output/"test.mp4")]))
    def close(self):
        self.closed=True


class H3Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        guard=patch("studio3.settings.on_g",side_effect=lambda p:p.resolve())
        guard.start(); self.addCleanup(guard.stop)
        self.settings=Settings(tmp.name)
        self.store=Store(self.settings)
        self.fixture={"name":"synthetic.png","data":base64.b64encode(b"fixture").decode()}
        self.body={"mode":"quality","prompt":"A lantern glows in a fictional station","seconds":5,"synthetic_notice":True}

    def test_create_queue_and_guard(self):
        with self.assertRaises(ValueError):
            h3.create(self.store,dict(self.body,synthetic_notice=False))
        with self.assertRaises(ValueError):
            h3.create(self.store,dict(self.body,refs=[self.fixture]))
        with self.assertRaises(ValueError):
            h3.create(self.store,dict(self.body,mode="fast"))
        p=h3.create(self.store,dict(self.body,refs=[self.fixture],authorized=True))
        job=self.store.enqueue(p["id"],"h3_render")
        self.assertEqual(self.store.claim()["id"],job)
        self.assertEqual(self.store.asset("h3",p["id"],p["refs"][0]).read_bytes(),b"fixture")
        seeded=h3.create(self.store,dict(self.body,seed=0))
        self.assertEqual(seeded["seed"],0)
        for invalid in (-1, 2**32, 1.5, True, "42"):
            with self.assertRaises(ValueError):
                h3.create(self.store,dict(self.body,seed=invalid))

    def test_full_and_fast_factory_defaults(self):
        s=FakeSession()
        root=self.settings.home
        full,data=h3_worker.task_settings(dict(mode="quality",refs=["first.png","last.png"],prompt="Lantern",seconds=5,portrait=True),s,123)
        self.assertEqual(full,"minimax_h3_fl2va")
        self.assertEqual(data["num_inference_steps"],50)
        self.assertEqual(data["image_start"],"first.png")
        self.assertEqual(data["image_end"],"last.png")
        self.assertEqual(data["video_length"],"5s")
        self.assertEqual(data["config"],h3_worker.CONFIG)
        self.assertEqual(data["multi_prompts_gen_type"],"FG")
        structured="integrated_multimodal_description: [Shot 1] Lantern\n\noverall_soundscape: Quiet rain\n\nnon_diegetic_music: None"
        _, structured_data=h3_worker.task_settings(dict(mode="quality",refs=[],prompt=structured,seconds=4),s,7)
        self.assertEqual(structured_data["prompt"],structured)
        self.assertEqual(structured_data["multi_prompts_gen_type"],"FG")
        files=dict(h3_worker.required_files(root,"quality"))
        self.assertEqual(files[root/"ckpts"/"minimax_h3"/"minimax_h3_latent_upscaler_3d_bf16.safetensors"],690592992)
        fast,data=h3_worker.task_settings(dict(mode="fast",refs=["one.png"],prompt="Lantern",seconds=4),s,9)
        self.assertEqual(fast,"minimax_h3_fasth3_omni_nvfp4")
        self.assertEqual(data["num_inference_steps"],8)
        self.assertEqual(data["image_refs"],["one.png"])
        s.get_model_def=lambda model: {"system_configs":{}}
        with self.assertRaises(RuntimeError):
            h3_worker.task_settings(dict(mode="quality",refs=[],prompt="Lantern",seconds=4),s,9)

    def test_worker_uses_offline_api_and_closes(self):
        root=self.settings.home; work=root/"work";work.mkdir();s=FakeSession();s.output=work
        (work/"test.mp4").write_bytes(b"dummy")
        calls=[]
        def init(**kwargs):
            calls.append(kwargs);return s
        with patch("studio3.h3_worker.missing_files",return_value=[]):
            r=h3_worker.run(dict(root=str(root),output=str(work),mode="quality",prompt="Lantern",seconds=4,refs=[],seed=0),init)
        self.assertTrue(r["ok"]);self.assertTrue(s.closed)
        self.assertEqual(r["seed"],0)
        self.assertEqual(s.data["seed"],0)
        self.assertIn("--offline",calls[0]["cli_args"])
        self.assertTrue(calls[0]["config_path"].is_relative_to(work))
        with self.assertRaises(RuntimeError), patch("studio3.h3_worker.missing_files",return_value=["incomplete"]):
            h3_worker.run(dict(root=str(root),output=str(work),mode="quality",prompt="Lantern",seconds=4,refs=[]),init)
        self.assertEqual(len(calls),1)

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg required')
    def test_pipeline_export_synthetic_video_and_audio(self):
        p=h3.create(self.store,self.body)
        pipeline=Pipeline(self.settings,self.store)
        root=self.settings.home
        def fake_subprocess(cmd,**kwargs):
            from subprocess import CompletedProcess,run
            if str(cmd[1])=="-I":
                req=Path(cmd[3]);response=Path(cmd[4]);output=Path(json.loads(req.read_text())["output"])
                video=output/"synthetic.mp4"
                real_run(["ffmpeg","-v","error","-y","-f","lavfi","-i","color=c=blue:s=96x64:r=24:d=5",
                     "-f","lavfi","-i","anullsrc=r=48000:cl=stereo","-t","5","-c:v","libx264","-c:a","aac",str(video)],check=True)
                response.write_text(json.dumps({"ok":True,"model":"minimax_h3_fl2va","seed":123,"file":str(video)}))
                return CompletedProcess(cmd,0)
            return real_run(cmd,**kwargs)
        from subprocess import run as real_run
        with patch("studio3.video_edits.config",return_value=(root,Path("python"))),patch("studio3.h3_worker.missing_files",return_value=[]),patch("studio3.h3.subprocess.run",side_effect=fake_subprocess):
            self.assertEqual(pipeline.store.enqueue(p["id"],"h3_render") is not None,True)
            pipeline.execute(pipeline.store.claim())
        result=self.store.get("h3",p["id"])
        self.assertEqual(result["state"],"completed")
        target=self.store.asset("h3",p["id"],result["results"][0]["file"])
        info=media.probe(self.settings,target)
        self.assertTrue(any(s["codec_type"]=="audio" for s in info["streams"]))
        self.assertIn("AI-generated",info["format"]["tags"]["comment"])
