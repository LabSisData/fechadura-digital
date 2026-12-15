"""Opt-in local metrics journal: numeric data and device states, no identities."""
import json
import logging
import os
import threading
import time

LOG = logging.getLogger(__name__)


class MetricsRecorder:
    def __init__(self, path, collect, interval=10):
        self.collect = collect
        self.interval = interval
        self.stop_event = threading.Event()
        # Never overwrite existing evidence or follow a symbolic link.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        self.file = os.fdopen(fd, "w", encoding="utf-8", buffering=1)
        self.thread = threading.Thread(target=self._run, name="metrics-journal", daemon=True)
        self.thread.start()

    def _run(self):
        try:
            while not self.stop_event.is_set():
                row = {"timestamp": time.time(), **self.collect()}
                self.file.write(json.dumps(row, allow_nan=False, separators=(",", ":"))+"\n")
                if self.stop_event.wait(self.interval):
                    break
        except Exception:
            LOG.exception("Registro de desempenho interrompido")
        finally:
            self.file.close()

    def close(self):
        self.stop_event.set()
        self.thread.join(timeout=3)
