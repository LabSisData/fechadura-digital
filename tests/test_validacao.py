import unittest
from scripts.avaliar_validacao import evaluate


class ValidationTests(unittest.TestCase):
    def test_rates_and_missing_samples(self):
        rows = [dict(attempt="1", kind="genuine", result="grant"),
                dict(attempt="2", kind="genuine", result="error"),
                dict(attempt="3", kind="impostor", result="deny")]
        r = evaluate(rows)
        self.assertEqual(r["FRR_including_errors"]["rate"], .5)
        self.assertEqual(r["FAR"]["rate"], 0)
        self.assertGreater(r["FAR"]["ci95"][1], 0)
        self.assertIsNone(r["presentation_acceptance"])
        self.assertEqual(r["operational_errors"], 1)

    def test_duplicate_attempt_rejected(self):
        row = dict(attempt="1", kind="genuine", result="grant")
        with self.assertRaises(ValueError):
            evaluate([row, row])
