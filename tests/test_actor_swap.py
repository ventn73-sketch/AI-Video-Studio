import unittest
from unittest.mock import Mock
from studio2.actor_tracking import assign
from studio2 import actor_swap

class ActorTrackingTests(unittest.TestCase):
    def test_crossing_tracks(self):
        self.assertEqual(assign([[.10,.89],[.91,.12]]),{0:1,1:0})
    def test_ambiguous_never_swap(self):
        self.assertEqual(assign([[.61,.60],[.25,.26]]),{})
    def test_unrecognized_never_swap(self):
        self.assertEqual(assign([[.20,.22]]),{})
    def test_no_reuse_of_detection(self):
        self.assertEqual(assign([[.90],[.60]]),{0:0})
    def test_similar_actors_rejected(self):
        self.assertEqual(assign([[.61],[.60]]),{})
    def test_empty_frame(self):
        self.assertEqual(assign([[],[]]),{})
    def test_consent_gate_before_storage(self):
        store=Mock()
        with self.assertRaises(ValueError):actor_swap.create(store,{'authorized':False,'model_license':True})
        store.directory.assert_not_called()
    def test_license_gate_before_storage(self):
        store=Mock()
        with self.assertRaises(ValueError):actor_swap.create(store,{'authorized':True,'model_license':False})
        store.directory.assert_not_called()
    def test_duplicate_actor_numbers_rejected(self):
        store=Mock();store.get.return_value={'state':'scanned','faces':2};store.active.return_value=False
        with self.assertRaises(ValueError):actor_swap.configure(store,{'id':'x','authorized':True,'mapping':[{'actor':1},{'actor':1}]})
        store.save.assert_not_called()

    def test_dub_consent_before_creating_job(self):
        store=Mock()
        with self.assertRaises(ValueError):actor_swap.create_dub(store,{'authorized':False,'model_license':True})
        store.directory.assert_not_called()
    def test_dub_license_required(self):
        store=Mock()
        with self.assertRaises(ValueError):actor_swap.create_dub(store,{'authorized':True,'model_license':False})
        store.directory.assert_not_called()
    def test_dub_job_is_separate(self):
        from unittest.mock import patch
        from pathlib import Path
        store=Mock()
        with patch.object(actor_swap,'save_input',side_effect=['input.mp4','dialogue.wav']):
            result=actor_swap.create_dub(store,{'authorized':True,'model_license':True,'video':{},'audio':{}})
        self.assertEqual(result['mode'],'dub')
        self.assertEqual(result['video'],'input.mp4')
        store.enqueue.assert_called_once_with(result['id'],'swap_dub')
