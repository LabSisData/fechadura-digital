"""Adaptador do FaceAI V3 para a captura e o banco únicos da fechadura."""
import time
import numpy as np
from .anti_spoof import AntiSpoofWindow
from .frame_variation import FrameVariation
from .decision import Gate, State


def overlap(a, b):
    x, y = max(a[0], b[0]), max(a[1], b[1])
    right, bottom = min(a[0]+a[2], b[0]+b[2]), min(a[1]+a[3], b[1]+b[3])
    area = max(0, right-x)*max(0, bottom-y)
    return area / max(1, a[2]*a[3]+b[2]*b[3]-area)


class Evidence:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.gate = Gate()
        self.variation = FrameVariation()
        self.anti_spoof_window = AntiSpoofWindow()
        self.evidence_epoch = 0
        self.config = {}
        self.face_count = 0
        self.clear_samples()

    def clear_samples(self):
        self.subject = None
        self.box = None
        self.last_sample = None
        self.confirmations = 0
        self.evidence_epoch += 1
        self.variation.reset()
        self.anti_spoof_window.reset()

    def invalidate(self):
        self.clear_samples()
        self.gate = Gate()

    def reject(self, captured):
        self.clear_samples()
        self.gate.reset()
        self.gate.last = captured

    def empty(self, captured):
        self.clear_samples()
        self.face_count = 0
        return self.gate.step(self, "", False, captured, self.clock(), False)

    def evaluate(self, ident, frame, face, captured, access, anti, ready):
        self.face_count = 1
        # Identificadores do SQLite, nunca nomes exibidos.
        ident = str(ident).lower()
        config = {"pessoas_autorizadas": [ident],
                  "frames_confirmacao": max(5, int(access["confirm_frames"])),
                  "limiar_antispoof": .8}
        if self.config != config or self.subject != ident or (
                self.box is not None and overlap(self.box, face) < .3):
            self.clear_samples()
            self.gate.reset()
        self.config = config
        self.subject = ident
        self.box = np.array(face[:4], copy=True)
        if self.gate.granted_identity == ident or not ready:
            self.clear_samples()
            return self.gate.step(self, ident, False, captured, self.clock(), ready)
        if self.last_sample is not None and (
                captured <= self.last_sample or captured-self.last_sample > 1):
            self.clear_samples()
            self.gate.reset()
            self.subject, self.box = ident, np.array(face[:4], copy=True)
        fresh = self.last_sample is None or captured-self.last_sample >= .15
        if fresh:
            self.confirmations += 1
            self.last_sample = captured
            self.variation.observe(frame, face, self.confirmations, captured)
            try:
                prediction = anti.analyze(frame, face)
            except Exception:
                prediction = {"state": "error", "score": None, "reason": "Falha anti-spoofing"}
            self.anti_spoof_window.add(prediction, self.confirmations, captured)
        state = self.gate.step(self, ident, fresh, captured, self.clock(), ready)
        if state in (State.ERROR, State.DENY, State.FRAUD):
            self.clear_samples()
            self.gate.reset()
        return state
