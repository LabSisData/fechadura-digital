"""Read-only local diagnostics. Missing platform metrics are represented by None."""
from collections import deque
from pathlib import Path
import threading
import time


class FrameMetrics:
    def __init__(self):
        self.lock = threading.Lock()
        self.samples = deque(maxlen=200)
        self.state = "initializing"

    def reset(self, state):
        with self.lock:
            self.samples.clear()
            self.state = state

    def record(self, now, elapsed_ms, **stages):
        with self.lock:
            self.samples.append((now, elapsed_ms, stages))
            self.state = "active"

    def snapshot(self, now=None):
        now = time.monotonic() if now is None else now
        with self.lock:
            samples = [s for s in self.samples if now - 5 <= s[0] <= now]
            state = self.state
        if state == "active" and (not samples or now - samples[-1][0] > 3):
            state = "stalled"
        fps = latency = None
        if state == "active":
            latency = round(sum(s[1] for s in samples) / len(samples), 1)
            if len(samples) > 1 and samples[-1][0] > samples[0][0]:
                fps = round((len(samples) - 1) / (samples[-1][0] - samples[0][0]), 1)
        times = sorted(s[1] for s in samples)
        p95 = round(times[max(0, (95*len(times)+99)//100-1)], 1) if times and state == "active" else None
        result = {"camera_state": state, "analysis_fps": fps, "analysis_ms": latency,
                  "analysis_p95_ms": p95}
        for key in ("detection_ms", "identity_ms", "decision_ms", "capture_age_ms"):
            values = [s[2][key] for s in samples if s[2].get(key) is not None]
            result[key] = round(sum(values) / len(values), 1) if values and state == "active" else None
        result["dropped_frames"] = samples[-1][2].get("dropped_frames") if samples and state == "active" else None
        return result


class SystemMetrics:
    def __init__(self, proc="/proc", thermal="/sys/class/thermal"):
        self.proc = Path(proc)
        self.thermal = Path(thermal)
        self.started = time.monotonic()
        self.lock = threading.Lock()
        self.previous_cpu = None
        self.last_cpu_at = None
        self.cpu_value = None

    def cpu(self):
        with self.lock:
            now = time.monotonic()
            if self.last_cpu_at is not None and now - self.last_cpu_at < 1:
                return self.cpu_value
            try:
                fields = (self.proc / "stat").read_text().splitlines()[0].split()
                if fields[0] != "cpu" or len(fields) < 5:
                    raise ValueError("Invalid CPU counters")
                values = [int(v) for v in fields[1:9]]
                total = sum(values)
                idle = values[3] + (values[4] if len(values) > 4 else 0)
                value = None
                if self.previous_cpu is not None:
                    previous_total, previous_idle = self.previous_cpu
                    delta, idle_delta = total - previous_total, idle - previous_idle
                    if delta > 0 and 0 <= idle_delta <= delta:
                        value = round(100 * (delta - idle_delta) / delta, 1)
                self.previous_cpu = (total, idle)
            except (OSError, ValueError, IndexError):
                self.previous_cpu = None
                value = None
            self.last_cpu_at, self.cpu_value = now, value
            return value

    def memory(self):
        try:
            values = {}
            for line in (self.proc / "meminfo").read_text().splitlines():
                key, _, rest = line.partition(":")
                if key in ("MemTotal", "MemAvailable"):
                    values[key] = int(rest.split()[0])
            total, available = values["MemTotal"], values["MemAvailable"]
            if not 0 <= available <= total or total <= 0:
                return None
            return round(100 * (total - available) / total, 1)
        except (OSError, ValueError, IndexError, KeyError):
            return None

    def temperature(self):
        readings = []
        for zone in self.thermal.glob("thermal_zone*"):
            try:
                kind = (zone / "type").read_text().strip().lower()
                if not any(term in kind for term in ("cpu", "soc")):
                    continue
                value = int((zone / "temp").read_text()) / 1000
                if -40 <= value <= 150:
                    readings.append(value)
            except (OSError, ValueError):
                continue
        return round(max(readings), 1) if readings else None

    def snapshot(self):
        return {"cpu_percent": self.cpu(), "memory_percent": self.memory(),
                "temperature_c": self.temperature(),
                "uptime_seconds": max(0, int(time.monotonic() - self.started))}
