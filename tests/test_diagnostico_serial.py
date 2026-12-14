import unittest
from types import SimpleNamespace
from scripts.diagnostico_serial import check, candidates


class FakeSerial:
    def __init__(self, reply):
        self.reply = reply
        self.writes = []
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True

    def reset_input_buffer(self):
        pass

    def write(self, data):
        self.writes.append(data)

    def readline(self):
        return self.reply


class SerialDiagnosticTests(unittest.TestCase):
    def test_ok(self):
        device = FakeSerial(b"OK\r\n")
        self.assertTrue(check("/dev/ttyUSB0", lambda *a, **k: device, lambda _: None))
        self.assertEqual(device.writes, [b"TESTE\n"])
        self.assertTrue(device.closed)

    def test_bad_response(self):
        for reply in (b"", b"ERRO", b"PRONTO"):
            device = FakeSerial(reply)
            self.assertFalse(check("/dev/ttyUSB0", lambda *a, **k: device, lambda _: None))
            self.assertTrue(device.closed)

    def test_candidates(self):
        ports = [SimpleNamespace(device=p) for p in
                 ("/dev/ttyUSB0", "/dev/ttyACM0", "/dev/ttyS0", "/dev/ttyUSB0")]
        self.assertEqual(candidates(ports), ["/dev/ttyACM0", "/dev/ttyUSB0"])
