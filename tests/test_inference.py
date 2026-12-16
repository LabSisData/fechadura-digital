import threading
import unittest
from unittest.mock import Mock

from lockapp.inference import FaceInference


class FaceInferenceTest(unittest.TestCase):
    def test_default_does_not_run_early(self):
        engine = Mock()
        pipeline = FaceInference()
        self.addCleanup(pipeline.close)
        with pipeline.prepare(engine, object(), object()) as prediction:
            self.assertIs(prediction, engine)
        engine.analyze.assert_not_called()

    def test_parallel_result_uses_only_the_same_frame_and_face(self):
        started = threading.Event()
        engine = Mock()
        result = dict(state="live", score=.9)

        def analyze(frame, face):
            started.set()
            return result

        engine.analyze.side_effect = analyze
        frame, face = object(), object()
        pipeline = FaceInference(parallel=True)
        self.addCleanup(pipeline.close)
        with pipeline.prepare(engine, frame, face) as prediction:
            self.assertTrue(started.wait(timeout=2))
            with self.assertRaises(ValueError):
                prediction.analyze(object(), face)
            self.assertEqual(prediction.analyze(frame, face), result)
            self.assertEqual(prediction.analyze(frame, face), result)
        engine.analyze.assert_called_once_with(frame, face)

    def test_model_failure_is_returned_to_the_existing_gate(self):
        engine = Mock()
        engine.analyze.side_effect = RuntimeError("invalid model output")
        frame, face = object(), object()
        pipeline = FaceInference(parallel=True)
        self.addCleanup(pipeline.close)
        with pipeline.prepare(engine, frame, face) as prediction:
            with self.assertRaises(RuntimeError):
                prediction.analyze(frame, face)
        # A result not needed by the decision never enters Evidence.
        with pipeline.prepare(engine, object(), object()):
            pass
