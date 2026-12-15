"""Single-owner camera capture with a bounded latest-frame mailbox."""
import logging
import threading
import time

import cv2

LOG = logging.getLogger(__name__)


class LatestFrame:
    def __init__(self):
        self.condition = threading.Condition()
        self.value = None
        self.sequence = 0
        self.consumed = 0
        self.dropped = 0
        self.closed = False

    def put(self, frame, captured):
        with self.condition:
            if self.closed:
                return
            if self.sequence > self.consumed:
                self.dropped += 1
            self.sequence += 1
            self.value = (frame, captured)
            self.condition.notify_all()

    def get(self, timeout=1.0):
        with self.condition:
            self.condition.wait_for(
                lambda: self.closed or self.sequence > self.consumed, timeout)
            if self.closed or self.sequence == self.consumed:
                return None
            self.consumed = self.sequence
            return self.value

    def close(self):
        with self.condition:
            self.closed = True
            self.value = None
            self.condition.notify_all()


class CameraCapture:
    def __init__(self, config, mjpeg=False, factory=None, on_frame=None):
        self.config = dict(config)
        self.mjpeg = mjpeg
        self.factory = factory or cv2.VideoCapture
        self.on_frame = on_frame
        self.mailbox = LatestFrame()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._capture, name="capture", daemon=True)
        self.thread.start()

    def _capture(self):
        cap = None
        try:
            cc = self.config
            cap = self.factory(cc["device"], cv2.CAP_V4L2)
            if not cap.isOpened():
                return
            if self.mjpeg:
                cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            for prop, value in ((cv2.CAP_PROP_FRAME_WIDTH, cc["width"]),
                                (cv2.CAP_PROP_FRAME_HEIGHT, cc["height"]),
                                (cv2.CAP_PROP_FPS, cc["fps"]),
                                (cv2.CAP_PROP_BUFFERSIZE, 1)):
                cap.set(prop, value)
            while not self.stop.is_set():
                ok, frame = cap.read()
                captured = time.monotonic()
                if not ok or frame is None:
                    return
                self.mailbox.put(frame, captured)
                if self.on_frame is not None and not self.stop.is_set():
                    self.on_frame(frame, captured)
        except Exception:
            LOG.exception("Falha na captura")
        finally:
            self.mailbox.close()
            if cap is not None:
                cap.release()

    def read(self):
        return self.mailbox.get(timeout=2.0)

    def close(self):
        self.stop.set()
        self.mailbox.close()
        self.thread.join(timeout=3)
        if self.thread.is_alive():
            # Never open a second camera while the old driver is blocked.
            raise RuntimeError("Driver de câmera bloqueado; reinicie o serviço")
