import unittest
import numpy as np
from scripts.evaluate_quantization import cosine, liveness_class


class QuantizationTests(unittest.TestCase):
    def test_cosine(self):
        self.assertAlmostEqual(cosine(np.array([1.,2.]),np.array([2.,4.])),1)
        with self.assertRaises(ValueError):
            cosine(np.zeros(2),np.ones(2))

    def test_liveness_class(self):
        self.assertEqual(liveness_class([0,5,0]),"live")
        self.assertEqual(liveness_class([5,0,0]),"spoof")
        self.assertEqual(liveness_class([0,0,0]),"uncertain")
