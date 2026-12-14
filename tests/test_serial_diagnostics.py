import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

from lockapp.serial_diagnostics import candidates, probe


class SerialDiagnosticsTests(unittest.TestCase):
    def make_device(self, reply):
        context = MagicMock()
        device = context.__enter__.return_value
        device.read_until.return_value = reply
        return context, device

    def test_lists_usb_candidates_only(self):
        ports = [SimpleNamespace(device="/dev/ttyUSB0", vid=123),
                 SimpleNamespace(device="/dev/ttyACM0", vid=456),
                 SimpleNamespace(device="/dev/ttyS0", vid=None)]
        self.assertEqual(candidates(ports), ["/dev/ttyACM0", "/dev/ttyUSB0"])

    def test_only_handshake_and_close(self):
        context, device = self.make_device(b"OK\r\n")
        factory = Mock(return_value=context)
        self.assertTrue(probe("/dev/ttyUSB0", factory, sleeper=Mock()))
        device.write.assert_called_once_with(b"TESTE\n")
        context.__exit__.assert_called_once()
        factory.assert_called_once_with("/dev/ttyUSB0", baudrate=9600,
                                        timeout=3, write_timeout=1, exclusive=True)

    def test_rejects_invalid_or_partial_responses(self):
        for reply in (b"", b"OK", b"ERRO\n", b"NOT OK\n"):
            with self.subTest(reply=reply):
                context, device = self.make_device(reply)
                factory = Mock(return_value=context)
                self.assertFalse(probe("/dev/ttyUSB0", factory, sleeper=Mock()))
                self.assertEqual(factory.call_count, 2)
                self.assertEqual(device.write.call_count, 2)

    def test_reconnects_after_error(self):
        context, _ = self.make_device(b"OK\n")
        factory = Mock(side_effect=[OSError("disconnected"), context])
        self.assertTrue(probe("/dev/ttyUSB0", factory, sleeper=Mock()))
        self.assertEqual(factory.call_count, 2)

    def test_unavailable_port_returns_failure(self):
        factory = Mock(side_effect=OSError("unavailable"))
        self.assertFalse(probe("/dev/ttyUSB0", factory, sleeper=Mock()))
        self.assertEqual(factory.call_count, 2)


if __name__ == "__main__":
    unittest.main()
