import unittest
from studio2.ltx_audio import graph as audio_graph
from studio2.wan_actor import graph as body_graph
from studio2.scail_actor import graph as scail_graph

class VideoConditioningTests(unittest.TestCase):
    def test_audio_locked_and_original_muxed(self):
        g=audio_graph('fictional speech',4,'test','face.png','voice.wav')
        self.assertEqual(g['a2v_zero']['inputs']['value'],0.0)
        self.assertEqual(g['5514:4528']['inputs']['audio_latent'],['a2v_lock',0])
        self.assertEqual(g['5518:4849']['inputs']['audio'],['a2v_trim',0])
        self.assertNotIn('GemmaAPITextEncode',[v['class_type'] for v in g.values()])
    def test_body_conditioning_has_separate_mask_and_motion(self):
        g=body_graph('fictional actor','ref.png','source.mp4','pose.mp4','face.mp4','mask.mp4','test')
        self.assertEqual(g['19']['inputs']['character_mask'],['18',0])
        self.assertEqual(g['19']['inputs']['pose_video'],['13',0])
        self.assertEqual(g['19']['inputs']['background_video'],['11',0])
        self.assertEqual(g['21']['inputs']['trim_amount'],['19',3])
    def test_temporal_grid(self):
        with self.assertRaises(ValueError):body_graph('a','a','b','c','d','e','f',length=32)

    def test_scail_uses_explicit_identity_masks(self):
        g=scail_graph('fictional actor','ref.png','ref_mask.png','source.mp4','mask.mp4','test')
        c=g['17']['inputs']
        self.assertTrue(c['replacement_mode'])
        self.assertEqual(c['reference_image_mask'],['10',0])
        self.assertEqual(c['pose_video_mask'],['16',0])
        self.assertEqual(g['18']['inputs']['cfg'],1.0)
    def test_scail_rejects_bad_grid(self):
        with self.assertRaises(ValueError):scail_graph('a','a','b','c','d','e',width=300)
