"""Demand-driven raw camera preview. Never supplies authorization evidence."""
import logging
import os
import threading
import time

import cv2

from .capture import LatestFrame

LOG = logging.getLogger(__name__)


def preview_fps():
    try:
        return max(5, min(20, int(os.getenv("LOCK_PREVIEW_FPS", "15"))))
    except ValueError:
        return 15


class PreviewEncoder:
    def __init__(self, fps=15, flip=False, clock=time.monotonic, encoder=None):
        self.clock = clock
        self.flip = flip
        self.encode = encoder or cv2.imencode
        self.interval = 1 / fps
        self.lock = threading.Lock()
        self.mailbox = LatestFrame()
        self.next_at = 0.0
        self.last_viewer = float("-inf")
        self.jpeg = None
        self.timestamp = None
        self.closed = False
        self.samples = []
        self.thread = threading.Thread(target=self._run, name="preview-jpeg", daemon=True)
        self.thread.start()

    def offer(self, frame, captured):
        with self.lock:
            if self.closed or captured - self.last_viewer > 2 or captured < self.next_at:
                return
            self.next_at = captured + self.interval
        self.mailbox.put(frame, captured)

    def latest(self):
        with self.lock:
            now = self.clock()
            self.last_viewer = now
            if self.closed or self.timestamp is None or now - self.timestamp > 1:
                return None
            return self.jpeg

    def snapshot(self):
        with self.lock:
            now = self.clock()
            values = [t for t in self.samples if now - t <= 5]
            fps = round((len(values)-1)/(values[-1]-values[0]), 1) if len(values)>1 and values[-1]>values[0] else None
            return {"preview_fps": fps if not self.closed else None}

    def _run(self):
        while not self.mailbox.closed:
            sample = self.mailbox.get(.5)
            if sample is None:
                continue
            frame, captured = sample
            if self.clock() - captured > .25:
                continue
            try:
                if self.flip:
                    frame = cv2.flip(frame, 1)
                # Preview is independent of original inference resolution.
                if frame.shape[1] > 640:
                    height = round(frame.shape[0]*640/frame.shape[1])
                    frame = cv2.resize(frame, (640, height), interpolation=cv2.INTER_AREA)
                ok, jpg = self.encode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
                if ok:
                    with self.lock:
                        if not self.closed:
                            self.jpeg = jpg.tobytes()
                            self.timestamp = captured
                            self.samples = [t for t in self.samples if captured - t <= 5]
                            self.samples.append(captured)
            except Exception:
                LOG.warning("Falha na prévia JPEG", exc_info=True)

    def close(self):
        with self.lock:
            self.closed = True
            self.jpeg = None
        self.mailbox.close()
        self.thread.join(timeout=2)
