import base64
import http.cookiejar
import json
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

from studio3.app import build_server
from studio3.settings import Settings

class PrivacyTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with patch("studio3.settings.on_g",side_effect=lambda p:p.resolve()):
            self.server,self.worker=build_server(Settings(tmp.name),0)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.addCleanup(self.close)
        self.base=f"http://127.0.0.1:{self.server.server_port}"
        self.browser=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.token=re.search(r'studio-token" content="([^"]+)',self.browser.open(self.base).read().decode()).group(1)
        self.img={"name":"fixture.png","data":base64.b64encode(b"synthetic").decode()}
    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
    def call(self,path,body=None,browser=None):
        req=urllib.request.Request(self.base+path,data=json.dumps(body).encode() if body is not None else None,
            headers={"X-Studio-Token":self.token,"Content-Type":"application/json"})
        return (browser or self.browser).open(req).read()
    def rejected(self,path,body=None,browser=None,status=403):
        with self.assertRaises(urllib.error.HTTPError) as exc:
            self.call(path,body,browser)
        self.assertEqual(exc.exception.code,status)
    def test_pin_controls_state_jobs_and_direct_media(self):
        body={"prompt":"private design concept","private":True,"refs":[self.img]}
        self.rejected("/api/photos",body)
        self.call("/api/privacy/setup",{"pin":"123456"})
        p=json.loads(self.call("/api/photos",body))
        path=f'/media/photos/{p["id"]}/{p["refs"][0]}'
        self.call("/api/job",{"id":p["id"],"action":"photo_render"})
        self.assertEqual(self.call(path),b"synthetic")
        outsider=urllib.request.build_opener()
        self.rejected(path,browser=outsider)
        self.assertNotIn(b"private design concept",self.call("/api/state",browser=outsider))
        self.assertNotIn(p["id"].encode(),self.call("/api/state",browser=outsider))
        self.call("/api/privacy/lock",{})
        self.rejected(path)
        self.rejected("/api/privacy/unlock",{"pin":"123457"})
        self.call("/api/privacy/unlock",{"pin":"123456"})
        self.assertEqual(self.call(path),b"synthetic")
        self.rejected("/api/privacy/setup",{"pin":"123456"},status=400)
    def test_wardrobe_is_ordinary_public_project(self):
        body={"person":self.img,"garment":self.img,"category":"jacket"}
        self.rejected("/api/wardrobe",body,status=400)
        p=json.loads(self.call("/api/wardrobe",dict(body,authorized=True)))
        self.assertIn("fully clothed",p["prompt"])
        self.assertEqual(len(p["refs"]),2)
        self.assertFalse(p["private"])
        self.assertEqual(self.call(f'/media/photos/{p["id"]}/{p["refs"][0]}'),b"synthetic")
