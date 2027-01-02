import unittest
from studio3 import lora, sdphoto, photos
from unittest.mock import patch, Mock

class LoRATests(unittest.TestCase):
    def test_graph_uses_real_lora_node(self):
        graph=sdphoto.build_graph("cinematic street photo",lora.CHECKPOINTS["juggernaut"],lora.ADAPTERS["sdxl_amateur"][0].name,.65,768,768,42,"test")
        self.assertEqual(graph["2"]["class_type"],"LoraLoader")
        self.assertEqual(graph["2"]["inputs"]["strength_model"],.65)
        self.assertEqual(graph["6"]["inputs"]["model"],["2",0])
        self.assertEqual(graph["3"]["inputs"]["clip"],["2",1])
        self.assertEqual(graph["8"]["class_type"],"SaveImage")
    def test_compatibility(self):
        for args in [("flux2","","sdxl_amateur",.7),("sdxl","juggernaut","krea2_phone",.7),("sdxl","pony","sdxl_amateur",.7),("sdxl","juggernaut","sdxl_amateur",float("nan"))]:
            with self.assertRaises(ValueError):lora.validate_selection(*args)
        lora.validate_selection("sdxl","juggernaut","sdxl_amateur",.7)
        lora.validate_selection("sdxl","pony","",.7)
    def test_photo_records_sdxl_adapter(self):
        store=Mock()
        store.save.side_effect=lambda _,p:p
        p=photos.create(store,{"prompt":"A garden","engine":"sdxl","checkpoint":"juggernaut","lora":"sdxl_amateur","lora_strength":.6})
        self.assertEqual(p["lora"],"sdxl_amateur")
        self.assertEqual(p["lora_strength"],.6)
        self.assertEqual(p["engine"],"sdxl")
    def test_photo_rejects_sdxl_references(self):
        with self.assertRaises(ValueError):
            photos.create(Mock(),{"prompt":"A garden","engine":"sdxl","checkpoint":"juggernaut","refs":[{"name":"a.png"}]})
