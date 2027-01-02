import tempfile
import sys
from types import SimpleNamespace
from unittest.mock import Mock
from pathlib import Path
import unittest
from unittest.mock import patch
from studio3.settings import Settings
from studio3.storage import Store
from studio3.gallery import entries, locate, import_file
from studio3.desktop import DesktopBridge

class GalleryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for target in ("studio3.settings.on_g","studio3.gallery.on_g"):
            p=patch(target,side_effect=lambda path:path.resolve())
            p.start();self.addCleanup(p.stop)
        self.store=Store(Settings(self.tmp.name))

    def fixture(self,group,pid,**data):
        folder=self.store.directory(group,pid)
        folder.mkdir(parents=True,exist_ok=True)
        (folder/"good.mp4").write_bytes(b"fixture video")
        self.store.save(group,dict(id=pid,**data))

    def test_outputs_only_and_privacy(self):
        self.fixture("projects","1"*32,idea="Real film",engine="ltx",final="good.mp4",qc={"duration_seconds":5})
        self.fixture("projects","2"*32,idea="Unfinished",engine="wan",final="")
        self.fixture("h3","3"*32,title="H3",mode="fast",results=[{"file":"good.mp4","model":"fasth3","duration":7},{"file":"missing.mp4"}])
        self.fixture("edits","4"*32,title="Public",private=False,source="good.mp4",results=[{"file":"good.mp4","seconds":3}])
        self.fixture("edits","5"*32,title="PRIVATE",private=True,results=[{"file":"good.mp4"}])
        e=entries(self.store)
        self.assertEqual({r["id"] for r in e},{"1"*32,"3"*32,"4"*32})
        self.assertEqual({r["engine"] for r in e},{"LTX-2.5","FastH3","Видеоредактор"})
        self.assertTrue(locate(self.store,"projects","1"*32,"good.mp4").is_file())
        for args in [("edits","5"*32,"good.mp4"),("projects","2"*32,"good.mp4"),("projects","1"*32,"../good.mp4")]:
            with self.assertRaises(ValueError):locate(self.store,*args)

    def test_explicit_import_is_validated_and_deduplicated(self):
        source=Path(self.tmp.name)/"outside-studio.mp4"
        source.write_bytes(b"mp4")
        with patch("studio3.gallery.media.probe",return_value={"format":{"duration":3.5},"streams":[{"codec_type":"video","width":640,"height":360}]}):
            a=import_file(self.store,source,"My video")
            b=import_file(self.store,source,"duplicate")
        self.assertEqual(a["id"],b["id"])
        self.assertEqual(entries(self.store)[0]["title"],"My video")
        self.assertEqual(locate(self.store,"gallery",a["id"],"video.mp4").read_bytes(),source.read_bytes())
        self.assertEqual(source.read_bytes(),b"mp4")
        with self.assertRaises(ValueError):import_file(self.store,source.with_suffix(".txt"))

    def test_malformed_refs_do_not_leak_files(self):
        self.fixture("projects","6"*32,idea="bad",engine="wan",final="../good.mp4")
        self.assertEqual(entries(self.store),[])

    def test_native_save_picks_new_path_and_preserves_old(self):
        self.fixture("projects","9"*32,idea="Film: scene",engine="ltx",final="good.mp4")
        bridge=DesktopBridge(self.store.settings,self.store)
        target=Path(self.tmp.name)/"copy.mp4"
        bridge._window=Mock()
        bridge._window.create_file_dialog.return_value=(str(target),)
        fake=SimpleNamespace(FileDialog=SimpleNamespace(SAVE=30,OPEN=10))
        with patch.dict(sys.modules,webview=fake),patch("studio3.desktop.on_g",side_effect=lambda p:p.resolve()):
            self.assertTrue(bridge.save_finished_video("projects","9"*32,"good.mp4"))
            self.assertEqual(target.read_bytes(),b"fixture video")
            with self.assertRaises(ValueError):
                bridge.save_finished_video("projects","9"*32,"good.mp4")
        self.assertEqual(target.read_bytes(),b"fixture video")
