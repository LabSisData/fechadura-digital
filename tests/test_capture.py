import unittest
from lockapp.capture import LatestFrame


class LatestFrameTests(unittest.TestCase):
    def test_latest_only(self):
        slot = LatestFrame()
        slot.put("old", 1)
        slot.put("new", 2)
        self.assertEqual(slot.get(0), ("new", 2))
        self.assertEqual(slot.dropped, 1)
        self.assertIsNone(slot.get(0))

    def test_close_discards_pending_frame(self):
        slot = LatestFrame()
        slot.put("frame", 1)
        slot.close()
        self.assertIsNone(slot.get(0))
        slot.put("new", 2)
        self.assertIsNone(slot.get(0))
