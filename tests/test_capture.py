import unittest
import os
from collections import deque
import threading
from unittest.mock import Mock, patch

import cv2
from lockapp.capture import LatestFrame, CameraCapture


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


class CameraCaptureTests(unittest.TestCase):
    config = dict(device=0, width=640, height=480, fps=20)

    def test_fps_counts_delivered_frames_not_requested_rate(self):
        capture=object.__new__(CameraCapture)
        capture.metrics_lock=threading.Lock()
        capture.timestamps=deque([1.,1.1,1.2])
        capture.frames_total=3
        capture.started_at=.9
        result=capture.snapshot(now=1.2)
        self.assertEqual(result['capture_fps'],10.)
        self.assertEqual(result['capture_frames_total'],3)
        self.assertIsNone(capture.snapshot(now=10)['capture_fps'])

    def test_driver_owned_by_worker(self):
        driver = Mock()
        driver.isOpened.return_value = True
        ready = threading.Event()
        allow_exit = threading.Event()
        def read():
            if not ready.is_set():
                ready.set()
                return True, "frame"
            allow_exit.wait(2)
            return False, None
        driver.read.side_effect = read
        factory = Mock(return_value=driver)
        capture = CameraCapture(self.config, mjpeg=True, factory=factory)
        try:
            frame, timestamp = capture.read()
            self.assertEqual(frame, "frame")
            self.assertGreater(timestamp, 0)
            factory.assert_called_once_with(0, cv2.CAP_V4L2)
            driver.set.assert_any_call(cv2.CAP_PROP_FPS, 20)
            driver.set.assert_any_call(cv2.CAP_PROP_BUFFERSIZE, 1)
        finally:
            allow_exit.set()
            capture.close()
        driver.release.assert_called_once()

    def test_camera_unavailable_discards_frames(self):
        driver = Mock()
        driver.isOpened.return_value = False
        capture = CameraCapture(self.config, factory=Mock(return_value=driver))
        self.assertIsNone(capture.read())
        capture.close()
        driver.release.assert_called_once()

    def test_persistent_usb_path_survives_video_index_changes(self):
        driver = Mock()
        driver.isOpened.return_value = False
        factory = Mock(return_value=driver)
        path = '/dev/v4l/by-id/usb-camera-video-index0'
        with patch.dict(os.environ, {'LOCK_CAMERA_DEVICE': path}):
            capture = CameraCapture(self.config, factory=factory)
            capture.close()
        factory.assert_called_once_with(path, cv2.CAP_V4L2)

    def test_driver_exception_fails_closed(self):
        driver = Mock()
        driver.isOpened.return_value = True
        driver.read.side_effect = RuntimeError("camera lost")
        capture = CameraCapture(self.config, factory=Mock(return_value=driver))
        self.assertIsNone(capture.read())
        capture.close()
        driver.release.assert_called_once()

    def test_blocked_worker_prevents_second_camera(self):
        capture = object.__new__(CameraCapture)
        capture.stop = threading.Event()
        capture.mailbox = LatestFrame()
        capture.thread = Mock()
        capture.thread.is_alive.return_value = True
        with self.assertRaises(RuntimeError):
            capture.close()
        self.assertTrue(capture.stop.is_set())
