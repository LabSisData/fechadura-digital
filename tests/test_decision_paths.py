import unittest
from types import SimpleNamespace
from unittest.mock import Mock
import numpy as np
from lockapp.decision import Gate, State
from lockapp.evidence import Evidence


class GatePaths(unittest.TestCase):
    def setUp(self):
        self.gate = Gate()
        self.anti = dict(state="live", count=5, score=.98,
                         first_observation=1, last_observation=5, sampled_at=1.8)
        self.var = dict(count=5, different=True, first_observation=1,
                        last_observation=5, sampled_at=1.8)
        self.p = SimpleNamespace(face_count=1, evidence_epoch=1, confirmations=5,
            config={"pessoas_autorizadas":["id"],"frames_confirmacao":5,"limiar_antispoof":.8},
            anti_spoof_window=SimpleNamespace(snapshot=lambda:self.anti),
            variation=SimpleNamespace(snapshot=lambda:self.var))

    def step(self, t=1, name="id", fresh=True, now=None, ready=True):
        return self.gate.step(self.p,name,fresh,t,t if now is None else now,ready)

    def test_stale_multiple_unknown_revoked(self):
        self.assertEqual(self.step(now=2), State.ERROR)
        self.p.face_count=2
        self.assertEqual(self.step(),State.DENY)
        self.p.face_count=1
        self.assertEqual(self.step(name="Desconhecido"),State.UNKNOWN)
        self.assertEqual(self.step(name="revoked"),State.REVOKED)
        self.assertEqual(self.step(ready=False),State.HOLD)
        self.assertEqual(self.step(fresh=False),State.MATCH)
        self.assertEqual(self.step(),State.FACE)
        self.assertEqual(self.step(fresh=False),State.CHECK)

    def test_empty_rearms_immediately(self):
        self.gate.granted_identity="id"
        self.p.face_count=0
        self.assertEqual(self.step(1),State.EMPTY)
        self.assertIsNone(self.gate.granted_identity)
        self.p.face_count=1
        self.assertEqual(self.step(1.1),State.FACE)

    def test_different_authorized_identity_can_start_without_empty_scene(self):
        self.gate.granted_identity="id"
        self.p.config["pessoas_autorizadas"].append("other")
        self.assertEqual(self.step(name="other"),State.FACE)
        self.assertEqual(self.step(1.2,name="other"),State.CHECK)

    def test_fraud_and_uncertain(self):
        for state, expected in (("spoof",State.FRAUD),("error",State.ERROR),("uncertain",State.DENY)):
            self.anti["state"]=state
            self.assertEqual(self.step(),expected)

    def test_alignment_and_refractory(self):
        for t in (1,1.2,1.4,1.6):
            self.step(t)
        self.var["different"]=False
        self.assertEqual(self.step(1.8),State.DENY)
        self.gate.reset()
        self.gate.last=None
        self.var["different"]=True
        for t in (1,1.2,1.4,1.6):
            self.step(t)
        self.assertEqual(self.step(1.8),State.GRANT)
        self.assertEqual(self.step(1.9),State.AUTHORIZED)

    def test_gap_between_captures(self):
        self.step(1)
        self.assertEqual(self.step(2.1),State.ERROR)
        self.assertEqual(self.step(2),State.ERROR)


class EvidencePaths(unittest.TestCase):
    def test_fast_frame_and_failed_antispoof(self):
        clock=[1.]
        e=Evidence(clock=lambda:clock[0])
        frame=np.random.default_rng(42).integers(0,255,(240,320,3),dtype=np.uint8)
        box=np.array([80,70,100,100])
        access={"confirm_frames":5}
        anti=Mock()
        anti.analyze.return_value={"state":"live","score":.99}
        self.assertEqual(e.evaluate("id",frame,box,1.,access,anti,True),State.FACE)
        clock[0]=1.05
        e.evaluate("id",frame,box,1.05,access,anti,True)
        anti.analyze.assert_called_once()
        clock[0]=1.2
        anti.analyze.side_effect=RuntimeError("model error")
        self.assertEqual(e.evaluate("id",frame,box,1.2,access,anti,True),State.ERROR)
        self.assertEqual(e.confirmations,0)

    def test_gap_resets_evidence_window(self):
        clock=[1.]
        e=Evidence(clock=lambda:clock[0])
        frame=np.random.default_rng(42).integers(0,255,(240,320,3),dtype=np.uint8)
        box=np.array([80,70,100,100])
        access={"confirm_frames":5}
        anti=Mock()
        anti.analyze.return_value={"state":"live","score":.99}
        e.evaluate("id",frame,box,1.,access,anti,True)
        clock[0]=2.2
        self.assertEqual(e.evaluate("id",frame,box,2.2,access,anti,True),State.ERROR)
        self.assertEqual(e.confirmations,0)
