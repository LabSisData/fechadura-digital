import json
import tempfile
import threading
import unittest
from pathlib import Path
from lockapp.telemetry import MetricsRecorder
from scripts.report_soak import summarize


class TelemetryTests(unittest.TestCase):
    def test_journal_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as root:
            file = Path(root)/"journal.jsonl"
            collected = threading.Event()
            def collect():
                collected.set()
                return {"analysis_fps": 12.0, "camera_state": "active"}
            recorder = MetricsRecorder(file, collect)
            self.assertTrue(collected.wait(1))
            recorder.close()
            rows = [json.loads(line) for line in file.read_text().splitlines()]
            self.assertEqual(len(rows), 1)
            self.assertEqual(summarize(rows)["metrics"]["analysis_fps"]["median"], 12)
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                MetricsRecorder(file, collect)

    def test_gaps_and_missing_values(self):
        rows = [{"timestamp": 1, "analysis_fps": None}, {"timestamp": 41,"analysis_fps": 15}]
        report = summarize(rows)
        self.assertEqual(report["gaps_over_2_intervals"],1)
        self.assertEqual(report["metrics"]["analysis_fps"]["n"],1)
        with self.assertRaises(ValueError):
            summarize(reversed(rows))
