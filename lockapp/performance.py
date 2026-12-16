"""Métricas locais sem imagens, nomes ou biometria."""
from collections import deque
import hashlib
import json
import os
from pathlib import Path
import statistics
import time


def summary(values):
    values = sorted(x for x in values if x is not None)
    if not values:
        return None
    return {'n': len(values), 'median': round(statistics.median(values), 3),
            'p95': round(values[max(0, (95*len(values)+99)//100-1)], 3)}


def ui_metrics_path(folder):
    runtime = Path(os.getenv('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}'))
    digest = hashlib.sha256(str(Path(folder).resolve()).encode()).hexdigest()[:12]
    return runtime / f'fechadura-gui-{digest}.json'


class UiMetrics:
    def __init__(self, folder):
        self.path = ui_metrics_path(folder)
        self.samples = deque(maxlen=250)
        self.total = 0
        self.last_write = 0

    def record(self, captured, render_ms, stages=None):
        now = time.monotonic()
        self.total += 1
        self.samples.append((now, (now-captured)*1000, render_ms))
        if now-self.last_write < 2:
            return
        current = [s for s in self.samples if now-s[0] <= 5]
        fps = ((len(current)-1)/(current[-1][0]-current[0][0])
               if len(current)>1 and current[-1][0]>current[0][0] else None)
        data = {'at': now, 'frames_total': self.total, 'display_fps': fps,
                'display_age_ms': summary([s[1] for s in current]),
                'render_ms': summary([s[2] for s in current]),'render_stages_ms':stages or {}}
        temporary = self.path.with_suffix('.tmp')
        try:
            fd = os.open(temporary, os.O_WRONLY|os.O_CREAT|os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'w') as f:
                json.dump(data, f)
            os.replace(temporary, self.path)
        except OSError:
            pass
        self.last_write = now
