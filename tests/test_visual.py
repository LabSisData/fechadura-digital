import base64
import fcntl
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from lockapp.gui import status_style, RED, GREEN, AMBER
from lockapp.visual import VisualFeed, public_state


class VisualTests(unittest.TestCase):
    def setUp(self):
        self.now = [10.0]
        self.feed = VisualFeed(clock=lambda: self.now[0])
        self.image = np.full((480, 640, 3), (20, 80, 160), np.uint8)
        self.state = {'status': 'Aproxime o rosto da câmera', 'enrollment_state': 'idle'}

    def test_frame_and_box_belong_to_same_analyzed_sample(self):
        self.feed.packet()
        self.feed.offer(self.image, [[80, 60, 80, 120]], 10.0, self.state)
        packet = self.feed.packet()
        self.assertEqual(packet['boxes'], [[.25, .25, .25, .5]])
        image = cv2.imdecode(np.frombuffer(base64.b64decode(packet['image']), np.uint8), cv2.IMREAD_COLOR)
        self.assertEqual(image.shape, self.image.shape)
        self.assertEqual(packet['state']['status'], self.state['status'])
        # A new frame with no face must not retain an earlier rectangle.
        self.feed.offer(np.zeros_like(self.image), [], 10.01, {'status': 'Procurando rostos'})
        self.now[0] = 10.01
        new_packet = self.feed.packet()
        self.assertEqual(new_packet['boxes'], [])
        self.assertGreater(new_packet['sequence'], packet['sequence'])

    def test_stale_frames_and_camera_reset_hide_boxes(self):
        self.feed.packet()
        self.feed.offer(self.image, [[0, 0, 40, 40]], 10., self.state)
        self.now[0] = 11.1
        self.assertEqual(self.feed.packet(), {'image': None, 'boxes': []})
        self.feed.clear()
        self.assertIsNone(self.feed.value)

    def test_no_preview_work_without_viewer(self):
        self.feed.offer(self.image, [], 10., self.state)
        self.assertIsNone(self.feed.value)
        self.feed.packet()
        self.now[0] = 13.
        self.feed.offer(self.image, [], 13., self.state)
        self.assertIsNone(self.feed.value)

    def test_cached_packet_and_bounded_resolution(self):
        self.feed.packet()
        self.feed.offer(np.zeros((720, 1280, 3), np.uint8), [], 10., self.state)
        packet = self.feed.packet()
        self.assertIs(self.feed.packet(), packet)
        image = cv2.imdecode(np.frombuffer(base64.b64decode(packet['image']), np.uint8), cv2.IMREAD_COLOR)
        self.assertEqual(image.shape[:2], (360, 640))

    def test_unchanged_response_never_encodes_another_image(self):
        self.feed.packet()
        self.feed.offer(self.image, [], 10., self.state)
        packet=self.feed.packet()
        with patch('lockapp.visual.cv2.imencode') as encode:
            result=self.feed.packet(packet['sequence'])
            encode.assert_not_called()
        self.assertEqual(result,{'unchanged':True,'sequence':packet['sequence']})

    def test_public_display_does_not_show_names(self):
        state = public_state({'status': 'Acesso permitido: Pessoa privada',
                              'enrollment_result': 'Cadastro concluído: Pessoa privada'})
        self.assertEqual(state['status'], 'Acesso permitido')
        self.assertEqual(state['enrollment_result'], 'Cadastro concluído')

    def test_refusal_is_never_styled_as_authorized(self):
        self.assertEqual(status_style('Rosto não autorizado'), RED)
        self.assertEqual(status_style('Usuário não cadastrado'), RED)
        self.assertEqual(status_style('Acesso permitido'), GREEN)
        self.assertEqual(status_style('Aproxime o rosto da câmera'), AMBER)

    def test_second_gui_instance_does_not_open_a_second_window(self):
        from lockapp.gui import main
        with tempfile.TemporaryDirectory() as runtime, patch.dict(os.environ, {'XDG_RUNTIME_DIR': runtime}):
            with (Path(runtime) / 'fechadura-gui.lock').open('w') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with patch('lockapp.gui.tk.Tk') as tk_root:
                    main('/tmp/no-hardware')
                    tk_root.assert_not_called()
