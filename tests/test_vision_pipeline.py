import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
import numpy as np
from lockapp.core import Store, Vision, Relay
from lockapp.decision import State
from lockapp.arduino_relay import ArduinoRelayError


class VisionPipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(self.tmp.name)
        self.relay=Relay("mock")
        self.vision=Vision(self.store,self.relay,self.tmp.name)
        self.vision.antispoof=Mock()
        self.vec=np.zeros(128,dtype=np.float32)
        self.vec[0]=1

    def tearDown(self):
        self.vision.relay.close()
        self.store.db.close()
        self.tmp.cleanup()

    def run_frames(self, frames, faces):
        v=self.vision
        detector=Mock()
        detector.detect.side_effect=[(None,face) for face in faces]
        recognizer=Mock()
        recognizer.feature.return_value=self.vec
        driver=Mock()
        driver.mailbox.dropped=0
        def read():
            if frames:
                frame,age=frames.pop(0)
                return frame,time.monotonic()-age
            v.stop.set()
            return None
        driver.read.side_effect=read
        with patch("lockapp.core.CameraCapture",return_value=driver), \
             patch("lockapp.core.PreviewEncoder",return_value=Mock()), \
             patch("lockapp.core.cv2.FaceDetectorYN") as det, \
             patch("lockapp.core.cv2.FaceRecognizerSF") as rec:
            det.create.return_value=detector
            rec.create.return_value=recognizer
            v._run()
        return detector,recognizer

    def test_capture_filtering_and_recognition_dispatch(self):
        dark=np.zeros((240,320,3),dtype=np.uint8)
        a=np.full((240,320,3),100,dtype=np.uint8)
        b=np.full((240,320,3),101,dtype=np.uint8)
        c=np.full((240,320,3),102,dtype=np.uint8)
        d=np.full((240,320,3),103,dtype=np.uint8)
        small=np.zeros((1,15),dtype=np.float32)
        big=np.zeros((1,15),dtype=np.float32)
        small[0,:4]=[30,30,20,20]
        big[0,:4]=[30,30,100,100]
        det,rec=self.run_frames([(dark,0),(a,1),(a,0),(a.copy(),0),(b,0),(c,0),(d,0)],
                                 [None,np.repeat(big,2,axis=0),small,big])
        self.assertEqual(det.detect.call_count,4)
        self.assertEqual(rec.feature.call_count,1)
        self.assertEqual(self.store.audit_page("access_granted")["total"],0)
        self.assertEqual(self.store.audit_page("access_simulated")["total"],0)

    def test_model_failure_closes_output(self):
        with patch("lockapp.core.cv2.FaceDetectorYN") as det:
            det.create.side_effect=RuntimeError("model broken")
            self.vision._run()
        self.assertEqual(self.vision.snapshot()["status"],"Falha interna: acesso bloqueado")
        self.assertEqual(self.relay.until,0)

    def test_physical_grant_and_failure_audited_distinctly(self):
        self.relay.close()
        physical=Mock()
        physical.mode="arduino-physical"
        physical.generation=1
        physical.faulted=False
        v=Vision(self.store,physical,self.tmp.name)
        self.vision=v
        v.antispoof=Mock()
        ident=self.store.add_person("Teste autorizado",self.vec)
        v.refresh()
        access=self.store.settings()["access"]
        frame=np.zeros((240,320,3),dtype=np.uint8)
        face=np.array([0,0,100,100])
        with patch.object(v.evidence,"evaluate",return_value=State.GRANT):
            v._recognize(self.vec,time.monotonic(),access,frame,face)
            self.assertEqual(physical.pulse.call_count,1)
            self.assertTrue(physical.pulse.call_args.kwargs["permit"]())
            self.assertEqual(self.store.audit_page("access_granted")["total"],1)
            physical.pulse.side_effect=ArduinoRelayError("no response")
            v._recognize(self.vec,time.monotonic()+20,access,frame,face)
            self.assertEqual(self.store.audit_page("access_actuation_failed")["total"],1)
            self.assertEqual(self.store.audit_page("access_granted")["total"],1)
            physical.pulse.reset_mock()
            self.store.set_enabled(ident,False)
            v._recognize(self.vec,time.monotonic()+40,access,frame,face)
            physical.pulse.assert_not_called()

    def test_camera_loss_invalidates_grant_before_serial(self):
        v=self.vision
        v.thread=Mock()
        v.active_capture=SimpleNamespace(mailbox=SimpleNamespace(closed=True))
        v.capture_config=self.store.settings()["camera"]
        self.assertFalse(v._grant_still_valid(None))
        v.active_capture.mailbox.closed=False
        self.assertTrue(v._grant_still_valid(None))
        v.restart.set()
        self.assertFalse(v._grant_still_valid(None))
