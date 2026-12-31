import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from studio import job_store, qc, runtime, sonder_adapter

ROOT = Path(__file__).resolve().parents[1]


class StudioTests(unittest.TestCase):
    def test_queue_recovery(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(job_store, "DB", Path(temp) / "jobs.db"):
            job = job_store.create("A lighthouse", "female", ["python", "render"])
            self.assertEqual(job_store.next_queued()["id"], job["id"])
            job_store.update(job["id"], "running")
            job_store.recover_interrupted()
            self.assertEqual(job_store.get(job["id"])["status"], "interrupted")
            self.assertIsNone(job_store.next_queued())

    def test_graph_isolated(self):
        base = json.loads((ROOT / "LTX25_FAST_API.json").read_text(encoding="utf-8"))
        graph = sonder_adapter.build_graph(base, "Light", "Blur", "demo", 1, 4, "Test", create_project=True)
        self.assertEqual(graph["5508"]["inputs"]["value"], "Light")
        self.assertEqual(graph["9901"]["inputs"]["frames"], ["5518:5538", 0])
        self.assertNotIn("4852", graph)
        self.assertIn("4852", base)
        self.assertEqual(base["5508"]["inputs"]["value"], "")
        for node in base.values():
            self.assertFalse(node["inputs"].get("api_key"))

    def test_missing_graph_nodes(self):
        with self.assertRaises(KeyError):
            sonder_adapter.build_graph({}, "", "", "demo", 1, 4, "Test", create_project=True)

    def test_history_path(self):
        data = {"1": {"videos": [{"subfolder": "takes", "filename": "one.mp4"}]}}
        self.assertEqual(sonder_adapter.outputs_to_path(data, ROOT), ROOT / "takes/one.mp4")
        self.assertIsNone(sonder_adapter.outputs_to_path({}, ROOT))

    def test_missing_video(self):
        with tempfile.TemporaryDirectory() as temp, self.assertRaises(FileNotFoundError):
            qc.inspect(Path(temp) / "missing.mp4")

    def test_runtime_config(self):
        config = runtime.config()
        self.assertTrue((ROOT / config["modules"]["voxcpm2"]["runner"]).is_file())
        self.assertEqual(config["comfyui_url"], "http://127.0.0.1:8190")
