import tempfile
import time
import unittest
from unittest.mock import Mock, call

from lockapp.core import Store
from lockapp.arduino_relay import ArduinoRelay, ArduinoRelayError


class HardeningTests(unittest.TestCase):
    def test_settings_isolated(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(directory)
            config = store.settings()
            config["camera"]["fps"] = 1
            self.assertNotEqual(store.settings()["camera"]["fps"], 1)
            store.set_camera(dict(config["camera"], fps=20))
            self.assertEqual(store.settings()["camera"]["fps"], 20)
            store.db.close()

    def test_password_change_invalidates_version(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(directory)
            store.set_password("Primeira senha 123")
            previous = store.session_version()
            store.set_password("Segunda senha 123")
            self.assertNotEqual(previous, store.session_version())
            store.db.close()

    def test_expired_grant_never_sends_pulse(self):
        serial = Mock()
        serial.write.side_effect = len
        serial.read_until.side_effect = [b"LOCK_V1\n", b"OFF_OK\n", b"OFF_OK\n"]
        relay = ArduinoRelay("/dev/ttyUSB0", Mock(return_value=serial), sleep=lambda _: None)
        with self.assertRaises(ArduinoRelayError):
            relay.pulse(.5, deadline=time.monotonic()-1)
        self.assertNotIn(call(b"PULSE 500\n"), serial.write.call_args_list)
        relay.close()
