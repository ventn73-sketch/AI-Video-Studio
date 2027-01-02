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


def answer(seconds=6, profile="h3-fast", refs=1):
    return {"identity":director.reference_contract(profile, refs) or "An orange cat",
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
        wan=director.parse_response(json.dumps(answer(profile="wan")),6,1,"wan")
        ltx=director.parse_response(json.dumps(answer(profile="ltx")),6,1,"ltx")
        self.assertNotIn("metal clang",director.render("wan",wan))
        self.assertIn("metal clang",director.render("ltx",ltx))
        self.assertIn("<Picture 1>",text)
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

    def test_reference_grounding_and_camera(self):
        idea="Рыжий зверёк с фото едет на скейте. Низкая динамичная камера, без музыки."
        good=answer(seconds=8)
        bads=[
            dict(good, identity="A cat with no picture label"),
            dict(good, identity="<Picture 1> is a cat wearing a black hoodie"),
            dict(good, identity=director.reference_contract("h3-fast",2)),
            dict(good, camera="A small camera strapped to its back films the scene"),
            dict(good, physics="All four paws remain on the skateboard"),
            dict(good, environment="A cat in a hoodie rides downtown"),
            dict(good, timeline=[{"start":0,"end":8,"action":"The quadrupedal cat rolls downhill"}]),
        ]
        for bad in bads:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                director.parse_response(json.dumps(bad),8,1,"h3-fast",idea)
        # Negative constraints must not whitelist an invented body camera.
        with self.assertRaises(ValueError):
            director.parse_response(json.dumps(bads[3]),8,1,"h3-fast",idea+" Без камеры на спине.")
        with self.assertRaises(ValueError):
            director.parse_response(json.dumps(bads[3]),8,1,"h3-fast",idea+" Камера не закреплена на спине.")
        # An explicitly requested mount, limb count or garment is allowed.
        mounted=dict(good,camera="A camera strapped to its back films the scene")
        director.parse_response(json.dumps(mounted),8,1,"h3-fast",idea+" Камера закреплена на спине.")
        director.parse_response(json.dumps(bads[4]),8,1,"h3-fast",idea+" Все четыре лапы на скейте.")
        director.parse_response(json.dumps(bads[5]),8,1,"h3-fast",idea+" В худи.")
        # Unknown traits are preserved, without assuming the reference setting.
        spec=director.parse_response(json.dumps(good),8,1,"h3-fast",idea)
        text=director.render("h3-fast",spec)
        self.assertIn("identity only",text)
        self.assertIn("Preserve exact visible anatomy",text)
        multi=answer(seconds=8,refs=3)
        director.parse_response(json.dumps(multi),8,3,"h3-fast",idea)
        with self.assertRaises(ValueError):
            director.parse_response(json.dumps(good),8,3,"h3-fast",idea)
        full=answer(seconds=8,profile="h3-quality",refs=2)
        director.parse_response(json.dumps(full),8,2,"h3-quality",idea)

    def test_one_correction_only_and_no_music(self):
        idea="Рыжий зверёк с фото на скейте. Динамичная камера. Без музыки."
        bad=dict(answer(seconds=8),camera="Small camera strapped to its back")
        good=dict(answer(seconds=8),music="Cinematic music")
        calls=[]
        results=iter([bad,good])
        def local_req(url,payload=None,timeout=10):
            import copy
            calls.append(copy.deepcopy(payload))
            if url.endswith("/models"):return {"data":[{"id":"Qwen4-local"}]}
            return {"choices":[{"message":{"content":json.dumps(next(results))}}]}
        with patch("studio3.director.engines.req",side_effect=local_req):
            result=director.improve(self.settings,request(seconds=8,idea=idea),self.library)
        self.assertEqual(len(calls),3)
        self.assertEqual(result["attempts"],2)
        self.assertEqual(result["spec"]["music"],"None")
        self.assertNotIn("strapped",result["prompt"])
        corrected=json.loads(calls[2]["messages"][1]["content"])
        self.assertIn("external camera viewpoint",corrected["validation_correction"])
        self.assertIn("<Picture 1>",corrected["identity_contract"])
        self.assertEqual(calls[2]["temperature"],0.1)
        self.assertEqual(self.library.list(),[])
        with patch("studio3.director.engines.req",side_effect=[
          {"data":[{"id":"Qwen4-local"}]},
          {"choices":[{"message":{"content":json.dumps(bad)}}]},
          {"choices":[{"message":{"content":json.dumps(bad)}}]}]) as req:
            with self.assertRaisesRegex(ValueError,"исходный промпт не изменён"):
                director.improve(self.settings,request(seconds=8,idea=idea),self.library)
            self.assertEqual(req.call_count,3)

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
          {"choices":[{"message":{"content":json.dumps(answer(profile="h3-quality"))}}]}]):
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
