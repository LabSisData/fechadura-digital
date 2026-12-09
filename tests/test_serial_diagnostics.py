import unittest
from unittest.mock import patch

import serial
from lockapp.serial_diagnostics import test_arduino_connection


class SerialDiagnosticTests(unittest.TestCase):
    @patch("lockapp.serial_diagnostics.time.sleep")
    @patch("lockapp.serial_diagnostics.serial.Serial")
    def test_only_sends_diagnostic_command(self, factory, sleep):
        device = factory.return_value.__enter__.return_value
        device.read_until.return_value = b"OK\r\n"
        ok, _ = test_arduino_connection()
        self.assertTrue(ok)
        factory.assert_called_once_with("/dev/ttyUSB0", 9600, timeout=3, write_timeout=1, exclusive=True)
        device.write.assert_called_once_with(b"TESTE\n")
        device.reset_input_buffer.assert_called_once()
        factory.return_value.__exit__.assert_called_once()
        device.read_until.return_value = b""
        self.assertFalse(test_arduino_connection()[0])
        device.read_until.return_value = b"OUTRO\n"
        self.assertFalse(test_arduino_connection()[0])

    @patch("lockapp.serial_diagnostics.serial.Serial", side_effect=serial.SerialException("busy"))
    def test_unavailable_port(self, factory):
        self.assertFalse(test_arduino_connection()[0])
