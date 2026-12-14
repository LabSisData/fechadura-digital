import unittest
from unittest.mock import Mock

from lockapp.serial_relay import SerialRelay, SerialRelayError, VirtualTransport


class SerialRelayTests(unittest.TestCase):
    def setUp(self):
        self.now = 10.0
        self.clock = lambda: self.now
        self.transport = VirtualTransport(self.clock)
        self.relay = SerialRelay(self.transport, self.clock)

    def tearDown(self):
        self.relay.close()

    def test_confirmed_virtual_pulse(self):
        self.relay.pulse(0.5)
        self.assertEqual(self.relay.until, 10.5)
        self.now = 10.6
        self.relay.tick()
        self.assertEqual(self.relay.until, 0)
        self.assertEqual(self.transport.until, 0)

    def test_rejects_invalid_duration(self):
        for value in (0, 3, float("nan"), float("inf")):
            with self.assertRaises(SerialRelayError):
                self.relay.pulse(value)
        self.assertEqual(self.transport.until, 0)

    def test_no_overlapping_pulse(self):
        self.relay.pulse(1)
        with self.assertRaises(SerialRelayError):
            self.relay.pulse(1)

    def test_missing_confirmation_latches_fault(self):
        self.transport.request_pulse = Mock(return_value=False)
        with self.assertRaises(SerialRelayError):
            self.relay.pulse(1)
        self.assertTrue(self.relay.faulted)
        with self.assertRaises(SerialRelayError):
            self.relay.pulse(1)
        self.transport.request_pulse.assert_called_once()

    def test_close_blocks_new_requests(self):
        self.relay.pulse(1)
        self.relay.close()
        self.assertEqual(self.transport.until, 0)
        with self.assertRaises(SerialRelayError):
            self.relay.pulse(1)
