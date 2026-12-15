import threading
import unittest
from unittest.mock import Mock
import numpy as np
from lockapp.preview import PreviewEncoder


class PreviewTests(unittest.TestCase):
    def test_preview_independent_and_demand_driven(self):
        ready = threading.Event()
        current = [10.]
        def encode(*args):
            ready.set()
            return True, np.array([1, 2, 3], dtype=np.uint8)
        encoder = Mock(side_effect=encode)
        preview = PreviewEncoder(fps=15, clock=lambda: current[0], encoder=encoder)
        image = np.zeros((240, 320, 3), dtype=np.uint8)
        try:
            preview.offer(image, 10.)
            self.assertEqual(preview.mailbox.sequence, 0)
            self.assertIsNone(preview.latest())
            preview.offer(image, 10.)
            self.assertTrue(ready.wait(1))
            preview.offer(image, 10.02)
            self.assertEqual(preview.mailbox.sequence, 1)
            preview.thread.join(.01)
            self.assertEqual(preview.latest(), b"\x01\x02\x03")
            current[0] = 12.
            self.assertIsNone(preview.latest())
        finally:
            preview.close()
        self.assertIsNone(preview.latest())
        self.assertEqual(encoder.call_count, 1)
