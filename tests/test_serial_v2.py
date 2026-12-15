import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from lockapp.serial_v2 import SecureArduinoRelay, read_key, tag
from lockapp.arduino_relay import ArduinoRelayError
from scripts.provision_serial import provision


class SimulatedDevice:
    def __init__(self, key):
        self.key = key
        self.seq = 0
        self.messages = []
        self.pending = b""
        self.bad_tag = False
        self.repeat = False
        self.wrong_nonce = False

    def reset_input_buffer(self):
        pass

    def close(self):
        pass

    def write(self, payload):
        message = payload.decode().strip()
        self.messages.append(message)
        if message.startswith("HELLO|"):
            if not self.repeat:
                self.seq += 1
            nonce = "0"*32 if self.wrong_nonce else message.split("|")[1]
            body = f"C|1|{self.seq}|{nonce}|CLOSED"
        else:
            body, mac = message.rsplit("|", 1)
            assert mac == tag(self.key, body)
            body = "A" + body[1:] + "|OK"
        mac = "0"*32 if self.bad_tag else tag(self.key, body)
        self.pending = (body + "|" + mac + "\r\n").encode()
        return len(payload)

    def read_until(self, *_args, **_kwargs):
        return self.pending


class SecureProtocolTests(unittest.TestCase):
    def setUp(self):
        self.key = bytes(range(32))
        self.device = SimulatedDevice(self.key)
        self.relay = SecureArduinoRelay("/dev/ttyUSB0", self.key,
            serial_factory=Mock(return_value=self.device), sleep=lambda _: None)

    def tearDown(self):
        self.relay.close()

    def test_authenticated_pulse_and_sensor(self):
        self.relay.pulse(1.25)
        self.assertIn("|PULSE|1250|", self.device.messages[-1])
        self.assertEqual(self.relay.health()["door_state"], "CLOSED")
        self.assertEqual(self.relay.health()["serial_protocol"], "V2")

    def test_wrong_mac_blocks(self):
        self.device.bad_tag = True
        with self.assertRaises(ArduinoRelayError):
            self.relay.pulse(.5)
        self.assertTrue(self.relay.faulted)
        self.assertFalse(any("|PULSE|" in x for x in self.device.messages))

    def test_repeated_counter_blocks(self):
        self.device.repeat = True
        with self.assertRaises(ArduinoRelayError):
            self.relay.pulse(.5)
        self.assertFalse(any("|PULSE|" in x for x in self.device.messages))

    def test_wrong_nonce_blocks(self):
        self.device.wrong_nonce = True
        with self.assertRaises(ArduinoRelayError):
            self.relay.pulse(.5)

    def test_duration_limits(self):
        for value in (0, 3, float("nan")):
            with self.assertRaises(ArduinoRelayError):
                self.relay.pulse(value)
        self.assertFalse(any("|PULSE|" in x for x in self.device.messages))

    def test_deadline_rechecked_after_challenge(self):
        with patch("lockapp.serial_v2.time.monotonic", side_effect=[1., 2.]):
            with self.assertRaises(ArduinoRelayError):
                self.relay.pulse(.5, deadline=1.5)
        self.assertFalse(any("|PULSE|" in x for x in self.device.messages))

    def test_key_provisioning_permissions(self):
        with tempfile.TemporaryDirectory() as root:
            key, header = Path(root)/"key", Path(root)/"serial_key.h"
            provision(key, header)
            self.assertEqual(len(read_key(key)), 32)
            self.assertEqual(header.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                provision(key, header)
            key.chmod(0o644)
            with self.assertRaises(ValueError):
                read_key(key)

    def test_cancel_after_challenge_sends_no_command(self):
        permit = Mock(side_effect=[True, False])
        with self.assertRaises(ArduinoRelayError):
            self.relay.pulse(.5, permit=permit)
        self.assertFalse(any("|PULSE|" in x for x in self.device.messages))

    def test_invalid_key_size(self):
        with self.assertRaises(ValueError):
            SecureArduinoRelay("/dev/ttyUSB0", b"short")

    def test_incomplete_response(self):
        self.device.read_until = Mock(return_value=b"no newline")
        with self.assertRaises(ArduinoRelayError):
            self.relay.pulse(.5)
        self.assertTrue(self.relay.faulted)

    def test_incomplete_write(self):
        self.device.write = Mock(return_value=0)
        with self.assertRaises(ArduinoRelayError):
            self.relay.pulse(.5)
        self.assertTrue(self.relay.faulted)

    def test_invalid_counter_and_unknown_sensor(self):
        self.device.seq=-1
        with self.assertRaises(ArduinoRelayError):
            self.relay.pulse(.5)
        self.assertEqual(self.relay.health()["door_state"],"UNKNOWN")

    def test_authenticated_but_wrong_ack_is_rejected(self):
        original=self.relay._wire
        def wrong_ack(message):
            reply=original(message)
            return reply.replace("|OK","|ERR") if message.startswith("Q|") else reply
        with patch.object(self.relay,"_wire",side_effect=wrong_ack):
            with self.assertRaises(ArduinoRelayError):
                self.relay.pulse(.5)
        generation=self.relay.generation
        with patch.object(self.relay,"_challenge",side_effect=ArduinoRelayError("bad")):
            with self.assertRaises(ArduinoRelayError):
                self.relay._exchange("PING","LOCK_V1")
        self.assertEqual(self.relay.generation,generation)

    def test_short_key_file(self):
        with tempfile.TemporaryDirectory() as root:
            key=Path(root)/"key"
            key.write_bytes(b"short")
            key.chmod(0o600)
            with self.assertRaises(ValueError):
                read_key(key)
