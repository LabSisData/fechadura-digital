import unittest
import threading
from unittest.mock import Mock, call, patch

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

    def test_invalid_port_refused(self):
        with self.assertRaises(ArduinoRelayError):
            ArduinoRelay("/tmp/device", self.factory, sleep=lambda _:None)

    def test_default_serial_factory(self):
        with patch("serial.Serial", self.factory):
            self.device.read_until.side_effect=[b"LOCK_V1\n",b"OFF_OK\n",b"OFF_OK\n"]
            relay=ArduinoRelay("/dev/ttyUSB0",sleep=lambda _:None)
            relay.close()
        self.assertEqual(self.factory.call_count,2)

    def test_monitor_starts_once_and_stops(self):
        with patch("lockapp.arduino_relay.threading.Thread") as thread:
            self.relay.start_monitor()
            self.relay.start_monitor()
            thread.assert_called_once()
            thread.return_value.start.assert_called_once()
        with patch.object(self.relay.monitor_stop,"wait",side_effect=[False,True]), \
             patch.object(self.relay,"check_health") as health:
            self.relay._monitor()
            health.assert_called_once()
        self.relay.tick()
        self.relay.off()

    def test_healthy_poll_does_not_send_commands(self):
        count=self.device.write.call_count
        self.relay.check_health()
        self.assertEqual(self.device.write.call_count,count)
        self.relay.faulted=True
        self.relay.check_health()
        self.assertEqual(self.device.write.call_count,count)

    def test_reconnect_failure_then_retry(self):
        self.relay.faulted=True
        self.relay.auto_reconnect=True
        self.factory.side_effect=OSError("device missing")
        self.relay.check_health()
        self.assertTrue(self.relay.faulted)
        self.assertIsNone(self.relay.serial)
        self.factory.side_effect=None
        self.device.read_until.side_effect=[b"LOCK_V1\n",b"OFF_OK\n",b"OFF_OK\n"]
        self.relay.check_health()
        self.assertFalse(self.relay.faulted)
        self.relay.close()

    def test_short_write_and_repeated_failure(self):
        self.device.write.side_effect=None
        self.device.write.return_value=0
        with self.assertRaises(ArduinoRelayError):
            self.relay.pulse(.5)
        epoch=self.relay.generation
        with self.assertRaises(ArduinoRelayError):
            self.relay._exchange("PING","LOCK_V1")
        self.assertEqual(self.relay.generation,epoch)

    def test_cancelled_and_closed_never_send_pulse(self):
        with self.assertRaises(ArduinoRelayError):
            self.relay.pulse(.5,permit=lambda:False)
        self.device.read_until.side_effect=[b""]
        self.relay.close()
        self.relay.check_health()
        with self.assertRaises(ArduinoRelayError):
            self.relay.pulse(.5)
        self.assertNotIn(call(b"PULSE 500\n"),self.device.write.call_args_list)

    def test_heartbeat_skips_busy_port(self):
        self.relay.last_ok=0
        entered,release=threading.Event(),threading.Event()
        def hold():
            with self.relay.lock:
                entered.set()
                release.wait(2)
        thread=threading.Thread(target=hold)
        thread.start()
        try:
            self.assertTrue(entered.wait(1))
            self.relay.check_health()
            self.assertEqual(self.device.write.call_count,2)
        finally:
            release.set()
            thread.join(2)
