"""Quadros de apresentação vinculados à detecção, separados da autorização."""
import base64
import threading
import time

import cv2


def public_state(state):
    state = dict(state)
    for key in ('status', 'enrollment_result'):
        text = state.get(key, '')
        for prefix in ('Acesso permitido: ', 'Identidade autorizada (simulação): ',
                       'Cadastro concluído: '):
            if text.startswith(prefix):
                text = prefix.rstrip(': ')
        state[key] = text
    return state


class VisualFeed:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.value = None
        self.last_viewer = float('-inf')
        self.sequence = 0
        self.cached_sequence = None
        self.cached = None

    def offer(self, frame, faces, captured, state):
        with self.lock:
            # Nothing is encoded or retained when no screen is watching.
            if self.clock() - self.last_viewer > 2:
                return
            boxes = [[float(face[0]) / 320, float(face[1]) / 240,
                      float(face[2]) / 320, float(face[3]) / 240] for face in faces]
            self.sequence += 1
            self.value = (frame, boxes, captured, public_state(state), self.sequence)

    def clear(self):
        with self.lock:
            self.value = self.cached = None

    def packet(self, after_sequence=None):
        now = self.clock()
        with self.lock:
            self.last_viewer = now
            value = self.value
            if value is None or not 0 <= now - value[2] <= 1:
                return {'image': None, 'boxes': []}
            frame, boxes, captured, state, sequence = value
            if after_sequence == sequence:
                return {'unchanged': True, 'sequence': sequence}
            if self.cached_sequence == sequence and self.cached is not None:
                return self.cached
        height, width = frame.shape[:2]
        if width > 640:
            frame = cv2.resize(frame, (640, round(height * 640 / width)))
        ok, jpeg = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 78])
        if not ok:
            return {'image': None, 'boxes': []}
        packet = {'image': base64.b64encode(jpeg).decode('ascii'),
                  'boxes': boxes, 'captured': captured, 'sequence': sequence,
                  'state': state}
        with self.lock:
            self.cached_sequence, self.cached = sequence, packet
        return packet
