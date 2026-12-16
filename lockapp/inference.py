"""Optionally overlap independent work for the same captured frame."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress


class _FramePrediction:
    def __init__(self, future, frame, face):
        self.future, self.frame, self.face = future, frame, face

    def analyze(self, frame, face):
        if frame is not self.frame or face is not self.face:
            raise ValueError("Previsão de vivacidade pertence a outro quadro.")
        return self.future.result()


class FaceInference:
    def __init__(self, parallel=False):
        self.executor = (ThreadPoolExecutor(max_workers=1, thread_name_prefix="liveness")
                         if parallel else None)

    @contextmanager
    def prepare(self, engine, frame, face):
        if self.executor is None or engine is None:
            yield engine
            return
        future = self.executor.submit(engine.analyze, frame, face)
        try:
            yield _FramePrediction(future, frame, face)
        finally:
            # Never share OpenCV Net instances across frames or with enrollment.
            # Unused results do not enter Evidence, even on failure.
            if not future.cancel():
                with suppress(Exception):
                    future.result()

    def close(self):
        if self.executor is not None:
            self.executor.shutdown(wait=True, cancel_futures=True)
