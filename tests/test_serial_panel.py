import unittest
from types import SimpleNamespace
from unittest.mock import patch

from lockapp.server import create_app


class SerialPanelTests(unittest.TestCase):
    def setUp(self):
        self.vision = SimpleNamespace(snapshot=lambda: {"relay_mode": "mock"})
        self.app = create_app(SimpleNamespace(session_key=b"test-secret", session_version=lambda: "test-version"), self.vision)
        self.client = self.app.test_client()

    def authenticate(self, admin=True):
        with self.client.session_transaction() as session:
            session["admin"] = admin
            session["auth_version"] = "test-version"
            session["csrf"] = "test-token"

    def post(self, isolated="1"):
        return self.client.post("/serial-diagnostic", data={
            "_csrf": "test-token", "isolated": isolated})

    @patch("lockapp.server.check")
    def test_requires_admin(self, check):
        self.authenticate(False)
        result = self.post()
        self.assertIn("/login", result.location)
        check.assert_not_called()

    @patch("lockapp.server.check")
    def test_rejects_non_mock(self, check):
        self.authenticate()
        self.vision.snapshot = lambda: {"relay_mode": "gpio"}
        self.assertEqual(self.post().status_code, 403)
        check.assert_not_called()

    @patch.dict("os.environ", {"LOCK_SERIAL_DIAGNOSTIC_PORT": "/dev/ttyUSB0"})
    @patch("lockapp.server.check")
    def test_requires_isolation(self, check):
        self.authenticate()
        self.assertEqual(self.post("0").status_code, 302)
        check.assert_not_called()

    @patch.dict("os.environ", {"LOCK_SERIAL_DIAGNOSTIC_PORT": "/dev/ttyUSB0"})
    @patch("lockapp.server.check", return_value=True)
    def test_diagnostic_success(self, check):
        self.authenticate()
        self.assertEqual(self.post().status_code, 302)
        check.assert_called_once()
        self.assertEqual(check.call_args.args[0], "/dev/ttyUSB0")
        with self.client.session_transaction() as session:
            self.assertIn("comunicação confirmada", session["_flashes"][-1][1])

    @patch("lockapp.server.check")
    def test_requires_csrf(self, check):
        self.authenticate()
        self.assertEqual(self.client.post("/serial-diagnostic").status_code, 403)
        check.assert_not_called()
