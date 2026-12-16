import os
import unittest
from unittest.mock import patch

from lockapp.__main__ import physical_settings


class PhysicalSettingsTests(unittest.TestCase):
    def test_no_fallback_when_port_missing(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "LOCK_SERIAL_PORT"):
                physical_settings()

    def test_legacy_simulation_modes_are_rejected(self):
        for mode in ("mock", "arduino"):
            with self.subTest(mode=mode):
                with patch.dict(os.environ, {"LOCK_RELAY_MODE": mode}, clear=True):
                    with self.assertRaisesRegex(ValueError, "simulado desativado"):
                        physical_settings()

    def test_default_is_authenticated_physical(self):
        env = {"LOCK_SERIAL_PORT": "/dev/ttyUSB0", "LOCK_PHYSICAL_VALIDATED": "yes"}
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(physical_settings(), ("/dev/ttyUSB0", "v2"))

    def test_production_requires_approval_and_v2(self):
        env = {"LOCK_SERIAL_PORT": "/dev/ttyUSB0"}
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaisesRegex(ValueError, "aprovação técnica"):
                physical_settings()
            os.environ.update(LOCK_PHYSICAL_VALIDATED="yes", LOCK_SERIAL_PROTOCOL="v1")
            with self.assertRaisesRegex(ValueError, "V2 autenticado"):
                physical_settings()
            os.environ.update(LOCK_BENCH="1", LOCK_LEGACY_BENCH="1")
            self.assertEqual(physical_settings(), ("/dev/ttyUSB0", "v1"))
