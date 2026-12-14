import unittest
from unittest.mock import Mock, patch
from lockapp import serial_bench


class SerialBenchTests(unittest.TestCase):
    @patch.dict("os.environ", {}, clear=True)
    @patch.object(serial_bench.threading, "Thread")
    def test_disabled_by_default(self, thread):
        serial_bench.submit_simulated_probe(Mock())
        thread.assert_not_called()

    @patch.dict("os.environ", {
        "LOCK_SERIAL_BENCH": "1",
        "LOCK_SERIAL_DIAGNOSTIC_PORT": "/dev/ttyUSB0"
    }, clear=True)
    @patch.object(serial_bench.threading, "Thread")
    @patch.object(serial_bench, "check")
    def test_results(self, check, thread):
        thread.side_effect = lambda **kw: Mock(start=kw["target"])
        for reply, event in ((True, "serial_simulation_ok"),
                             (False, "serial_simulation_failed")):
            store = Mock()
            check.return_value = reply
            serial_bench.submit_simulated_probe(store)
            store.audit.assert_called_once_with(event)
            self.assertFalse(serial_bench.SERIAL_TEST_LOCK.locked())
