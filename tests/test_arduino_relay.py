import unittest
import threading
from unittest.mock import Mock, call

from lockapp.arduino_relay import ArduinoRelay, ArduinoRelayError


class ArduinoRelayTests(unittest.TestCase):
    def setUp(self):
        self.device = Mock()
        self.device.write.side_effect = len
        self.device.read_until.side_effect = [b"LOCK_V1\r\n", b"OFF_OK\r\n",
                                              b"PULSE_OK\r\n", b"OFF_OK\r\n"]
        self.factory = Mock(return_value=self.device)
        self.relay = ArduinoRelay("/dev/ttyUSB0", self.factory, sleep=lambda _: None)

    def test_startup_does_not_pulse(self):
        self.assertEqual(self.device.write.call_args_list, [call(b"PING\n"), call(b"OFF\n")])
        self.factory.assert_called_once_with("/dev/ttyUSB0", baudrate=9600,
                                            timeout=1.5, write_timeout=1, exclusive=True)

    def test_confirmed_pulse(self):
        self.relay.pulse(1.5)
        self.device.write.assert_called_with(b"PULSE 500\n")
        self.relay.close()
        self.device.close.assert_called_once()

    def test_timeout_blocks_next_pulse(self):
        self.device.read_until.side_effect = None
        self.device.read_until.return_value = b""
        with self.assertRaises(ArduinoRelayError):
            self.relay.pulse(.5)
        with self.assertRaises(ArduinoRelayError):
            self.relay.pulse(.5)
        self.assertEqual(self.device.write.call_args_list.count(call(b"PULSE 500\n")), 1)
        self.relay.close()

    def test_bad_handshake_closes(self):
        device = Mock()
        device.write.side_effect = len
        device.read_until.return_value = b"UNKNOWN\n"
        with self.assertRaises(ArduinoRelayError):
            ArduinoRelay("/dev/ttyUSB0", Mock(return_value=device), sleep=lambda _: None)
        device.close.assert_called_once()


    def test_heartbeat_timeout_blocks_pulse(self):
        self.relay.last_ok = 0
        self.device.read_until.side_effect = None
        self.device.read_until.return_value = b""
        self.relay.check_health()
        self.assertEqual(self.relay.health()["arduino_state"], "fault")
        with self.assertRaises(ArduinoRelayError):
            self.relay.pulse(.5)
        self.assertNotIn(call(b"PULSE 500\n"), self.device.write.call_args_list)
        self.relay.close()

    def test_optional_recovery_never_replays_pulse(self):
        self.relay.auto_reconnect = True
        self.relay.last_ok = 0
        self.device.read_until.side_effect = None
        self.device.read_until.return_value = b""
        before = self.relay.generation
        self.relay.check_health()
        new = Mock()
        new.write.side_effect = len
        new.read_until.side_effect = [b"LOCK_V1\n", b"OFF_OK\n", b"OFF_OK\n"]
        self.factory.return_value = new
        self.relay.check_health()
        self.assertEqual(self.relay.health()["arduino_state"], "connected")
        self.assertGreater(self.relay.generation, before)
        with self.assertRaises(ArduinoRelayError):
            self.relay.pulse(.5, expected_generation=before)
        self.assertEqual(new.write.call_args_list, [call(b"PING\n"), call(b"OFF\n")])
        self.relay.close()

    def test_occupied_serial_refuses_pulse(self):
        entered, release = threading.Event(), threading.Event()
        def hold():
            with self.relay.lock:
                entered.set()
                release.wait(2)
        thread = threading.Thread(target=hold)
        thread.start()
        try:
            self.assertTrue(entered.wait(1))
            with self.assertRaises(ArduinoRelayError):
                self.relay.pulse(.5)
            self.assertNotIn(call(b"PULSE 500\n"), self.device.write.call_args_list)
        finally:
            release.set()
            thread.join(2)
            self.relay.close()

    def test_close_is_idempotent(self):
        self.device.read_until.side_effect = [b"OFF_OK\n"]
        self.relay.close()
        self.relay.close()
        self.device.close.assert_called_once()
        self.assertEqual(self.relay.health()["arduino_state"], "closed")
