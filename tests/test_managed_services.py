from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from studio2.managed import ManagedServices

class ManagedServiceTests(unittest.TestCase):
    def manager(self):
        settings = SimpleNamespace(data={"managed_services":False,"qwen_url":"http://127.0.0.1:1235/v1"})
        m = ManagedServices(settings)
        return m

    def test_disabled_never_launches(self):
        m = self.manager()
        with patch("studio2.managed.subprocess.Popen") as launch:
            m.ensure("qwen")
            launch.assert_not_called()

    def test_ready_external_is_never_adopted(self):
        m = self.manager()
        m.enabled = lambda: True
        m.specification = lambda name: (Path("engine"), Path("."),1235,"/health",[],[],{})
        m.ready = lambda url: True
        with patch("studio2.managed.subprocess.Popen") as launch:
            m.ensure("qwen")
            m.stop_except()
            self.assertEqual(m.owned,{})
            launch.assert_not_called()

    def test_nonstandard_port_refused(self):
        m = self.manager()
        m.enabled = lambda: True
        m.specification = lambda name: (Path("engine"), Path("."),1235,"/health",[],[],{})
        m.settings.data["qwen_url"]="http://127.0.0.1:9999/v1"
        with patch("studio2.managed.subprocess.Popen") as launch:
            with self.assertRaises(ValueError):
                m.ensure("qwen")
            launch.assert_not_called()

    def test_stops_only_owned_process(self):
        m = self.manager()
        fake=Mock()
        fake.pid=12345
        fake.poll.return_value=None
        m.owned["ltx"]=fake
        with patch("studio2.managed.os.name","posix"):
            m.stop_except("qwen")
        fake.terminate.assert_called_once()
        fake.wait.assert_called_once_with(timeout=15)
        self.assertEqual(m.owned,{})
