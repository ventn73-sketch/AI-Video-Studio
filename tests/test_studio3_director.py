import json
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen

from studio3 import director
from studio3.app import build_server
from studio3.settings import Settings
from studio3.storage import Store


def answer(seconds=6):
    return {"identity":"Same exact orange cat with black coat",
            "environment":"Russian residential road with asphalt",
            "camera":"Continuous low 28mm tracking shot",
            "physics":"Wheels remain in contact with ground; natural inertia",
            "timeline":[{"start":0,"end":2,"action":"Skateboard accelerates"},
                        {"start":2,"end":seconds,"action":"Clips a sign then rides away unharmed"}],
            "sound":"Wheels, wind, brief metal clang", "music":"None",
            "avoid":"No flicker, no deformed paws"}

def request(profile="h3-fast", refs=1, **fields):
    return {"idea":"кот на скейте", "profile":profile, "refs":refs,
            "seconds":6,"aspect":"landscape", **fields}

class DirectorTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        guard=patch("studio3.settings.on_g",side_effect=lambda p:p.resolve())
        guard.start();self.addCleanup(guard.stop)
        self.settings=Settings(tmp.name)
        self.library=director.Library(Store(self.settings))

    def test_formats_and_contiguous_timeline(self):
        spec=director.parse_response(json.dumps(answer()),6,1)
        text=director.render("h3-fast",spec)
        self.assertIn("subject_definitions:",text)
        self.assertIn("integrated_multimodal_description: [Shot 1]",text)
        self.assertIn("overall_soundscape:",text)
        self.assertIn("0–2s:",text)
        self.assertIn("2–6s:",text)
        self.assertIn("metal clang",text)
        self.assertNotIn("metal clang",director.render("wan",spec))
        self.assertIn("metal clang",director.render("ltx",spec))
        for bad in (dict(answer(),timeline=[{"start":1,"end":6,"action":"skates"}]),
                    dict(answer(),timeline=[{"start":0,"end":5,"action":"skates"}]),
                    dict(answer(),identity="Subject is <Picture 2>")):
            with self.assertRaises(ValueError):
                director.parse_response(json.dumps(bad),6,1)

    def test_request_constraints(self):
        for bad in (request(refs=0),request(refs=4),request(profile="qwen"),request(seconds=15),
                    request(profile="wan",refs=2),request(seconds=True)):
            with self.assertRaises(ValueError):
                director.request_data(bad)

    def test_local_model_and_explicit_feedback(self):
        saved=self.library.save(dict(request(),prompt="Previously saved prompt"))
        self.library.feedback({"id":saved["id"],"rating":4,"notes":"Sign must topple after impact"})
        calls=[]
        def local_req(url,payload=None,timeout=10):
            calls.append((url,payload,timeout))
            if url.endswith("/models"):return {"data":[{"id":"Qwen4-local"}]}
            return {"choices":[{"message":{"content":json.dumps(answer())}}]}
        with patch("studio3.director.engines.req",side_effect=local_req):
            result=director.improve(self.settings,request(prior_id=saved["id"]),self.library)
        self.assertEqual(len(calls),2)
        self.assertTrue(all(c[0].startswith("http://127.0.0.1:1235/v1/") for c in calls))
        ctx=json.loads(calls[1][1]["messages"][1]["content"])
        self.assertEqual(ctx["prior"]["rating"],4)
        self.assertEqual(ctx["prior"]["notes"],"Sign must topple after impact")
        self.assertFalse(calls[1][1]["chat_template_kwargs"]["enable_thinking"])
        self.assertIn("rides away unharmed",result["prompt"])
        self.assertEqual(len(self.library.list()),1)  # generation itself does not persist prompt
        self.settings.data["qwen_url"]="https://example.com/v1"
        with patch("studio3.director.engines.req") as req:
            with self.assertRaises(ValueError):
                director.improve(self.settings,request(),self.library)
            req.assert_not_called()

    def test_actual_http_and_manual_prompt(self):
        server,worker=build_server(self.settings,0)
        t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
        self.addCleanup(t.join,5);self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        url=f"http://127.0.0.1:{server.server_port}"
        import re
        page=urlopen(url+"/").read().decode()
        token=re.search(r'name="studio-token" content="([^"]+)"',page).group(1)
        self.assertIn('id="h3Director"',page)
        self.assertIn('id="manualDirector"',page)
        def post(path,body):
            return json.loads(urlopen(Request(url+path,json.dumps(body).encode(),headers={"Content-Type":"application/json","X-Studio-Token":token}),timeout=10).read())
        with patch("studio3.director.engines.req",side_effect=[
          {"data":[{"id":"Qwen4-local"}]},
          {"choices":[{"message":{"content":json.dumps(answer())}}]}]):
            result=post("/api/director",request(profile="h3-quality"))
        self.assertFalse(worker.store.jobs())
        saved=post("/api/director/save",dict(result["request"],prompt=result["prompt"]))
        self.assertEqual(post("/api/director/library",{})["items"][0]["id"],saved["id"])
        post("/api/director/feedback",{"id":saved["id"],"rating":5,"notes":"Good"})
        self.assertEqual(post("/api/director/library",{})["items"][0]["rating"],5)
        item=post("/api/h3",{"mode":"quality","prompt":"Manual text unchanged","seconds":5,"synthetic_notice":True})
        self.assertEqual(item["prompt"],"Manual text unchanged")
        post("/api/job",{"id":item["id"],"action":"h3_render"})
        from urllib.error import HTTPError
        with patch("studio3.director.engines.req") as req:
            with self.assertRaises(HTTPError):
                post("/api/director",request(profile="h3-quality"))
            req.assert_not_called()

if __name__=="__main__":
    unittest.main()
