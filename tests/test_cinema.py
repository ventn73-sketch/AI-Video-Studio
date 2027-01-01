import unittest
from types import SimpleNamespace
from unittest.mock import patch
from studio2 import engines,keyframes

class CinemaTests(unittest.TestCase):
    def test_flux_graph_local_and_reference_chain(self):
        graph=keyframes.build_graph("cinematic scene",1024,576,["one.jpg","two.jpg"],seed=12)
        self.assertEqual(graph["1"]["inputs"]["unet_name"],keyframes.MODEL)
        self.assertEqual(graph["2"]["inputs"]["type"],"flux2")
        self.assertEqual(graph["6"]["inputs"]["width"],1024)
        self.assertEqual(graph["6"]["inputs"]["height"],576)
        self.assertEqual(graph["10"]["inputs"]["positive"],["28",0])
        self.assertEqual(graph["10"]["inputs"]["negative"],["29",0])
        self.assertEqual(sum(x["class_type"]=="ReferenceLatent" for x in graph.values()),4)
        self.assertFalse(any("API" in x["class_type"] for x in graph.values()))
    def test_landscape_ltx(self):
        g=engines.ltx_graph("test",4,"test","ref.png",True,42,(1024,576))
        self.assertEqual((g["5514:3059"]["inputs"]["width"],g["5514:3059"]["inputs"]["height"]),(1024,576))
    def test_cinema_plan_has_four_shots(self):
        settings=SimpleNamespace(data={"qwen_url":"http://127.0.0.1:1235/v1","qwen_model":"Qwen4"})
        p={"idea":"a story","duration":12,"characters":[],"cinema":True}
        import json
        answer={"scenes":[{"title":"shot","prompt":"motion","keyframe_prompt":"cinematic first frame","shot":"крупный","character_ids":[]} for _ in range(4)]}
        with patch("studio2.engines.req",side_effect=[{"data":[{"id":"Qwen4"}]},{"choices":[{"message":{"content":json.dumps(answer)}}]}]):
            scenes,_=engines.plan(settings,p)
        self.assertEqual([x["seconds"] for x in scenes],[3,3,3,3])
        self.assertEqual(scenes[0]["keyframe_prompt"],"cinematic first frame")
        self.assertEqual(scenes[0]["shot"],"крупный")
    def test_reject_unsupported_keyframe_size(self):
        with self.assertRaises(ValueError):keyframes.build_graph("test",480,480)
