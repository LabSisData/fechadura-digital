import base64
from concurrent.futures import Future
import os
import time
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np


@unittest.skipUnless(os.getenv('DISPLAY'), 'Exige sessão gráfica ou Xvfb')
class NativeGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        cls.root = tk.Tk()
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        from lockapp.gui import LockWindow
        self.renderer=patch.dict(os.environ,{'LOCK_GUI_RENDERER':'tk'})
        self.renderer.start()
        self.addCleanup(self.renderer.stop)
        with patch.object(LockWindow, 'poll', return_value=None):
            self.app = LockWindow(self.root, '/tmp/gui-test-no-hardware', fullscreen=False)
        self.addCleanup(self.cleanup)
        ok, image = cv2.imencode('.jpg', np.full((240,320,3),90,np.uint8))
        assert ok
        self.jpeg = base64.b64encode(image).decode()

    def cleanup(self):
        self.app.closed.set()
        self.app.executor.shutdown(wait=True,cancel_futures=True)
        for token in self.root.tk.call('after','info'):
            self.root.after_cancel(token)
        for widget in self.root.winfo_children():
            widget.destroy()

    def packet(self,status='Aproxime o rosto da câmera',sequence=1):
        return {'state':{'status':status,'enrollment_state':'idle'},
                'feed':{'image':self.jpeg,'boxes':[[.2,.2,.4,.5]],'sequence':sequence,
                        'state':{'status':status}},
                'health':{'camera_state':'active','arduino_state':'connected',
                          'relay_mode':'arduino-physical','enabled_people':1}}

    def test_public_screen_has_only_camera_and_generic_message(self):
        import tkinter as tk
        self.app.present(self.packet('Acesso permitido: Nome privado SQL /dev/ttyUSB0'))
        self.assertEqual(self.app.status.cget('text'),'Acesso autorizado')
        def walk(parent):
            for child in parent.winfo_children():
                yield child
                yield from walk(child)
        widgets=list(walk(self.root))
        self.assertEqual([w for w in widgets if isinstance(w,tk.Button)],[])
        labels=[w.cget('text') for w in widgets if isinstance(w,tk.Label)]
        self.assertEqual(labels,['Acesso autorizado'])

    def test_camera_and_face_rectangle_reuse_image(self):
        self.app.present(self.packet())
        kinds=[self.app.canvas.type(item) for item in self.app.canvas.find_all()]
        self.assertIn('image',kinds)
        self.assertIn('rectangle',kinds)
        self.assertEqual(self.app.status.cget('text'),'Aproxime o rosto')
        photo,item=self.app.photo,self.app.canvas_image
        self.app.present(self.packet(sequence=2))
        self.assertIs(self.app.photo,photo)
        self.assertEqual(self.app.canvas_image,item)

    def test_denial_and_camera_failure_replace_success(self):
        self.app.present(self.packet('Acesso permitido'))
        self.app.present(self.packet('Rosto não autorizado: Pessoa privada',2))
        self.assertEqual(self.app.status.cget('text'),'Acesso recusado')
        packet=self.packet('Acesso permitido',3)
        packet['health']['camera_state']='reconnecting'
        self.app.present(packet)
        self.assertEqual(self.app.status.cget('text'),'Câmera indisponível')

    def test_stale_packet_hides_face_box(self):
        packet=self.packet()
        packet['feed']['captured']=time.monotonic()-3
        self.app.present(packet)
        self.assertIsNone(self.app.image)
        self.assertEqual(self.app.boxes,[])

    def test_unchanged_response_keeps_current_image(self):
        self.app.present(self.packet())
        image=self.app.image
        packet=self.packet()
        packet['feed']={'unchanged':True,'sequence':1}
        self.app.present(packet)
        self.assertIs(self.app.image,image)

    def test_all_shortcuts_require_fresh_authentication(self):
        self.app.password='cached-password'
        for action in ('restart-camera','enroll','admin'):
            with patch.object(self.app,'ensure_admin') as auth, patch.object(self.app,'rpc') as rpc:
                self.assertEqual(self.app.shortcut(action),'break')
                self.assertTrue(auth.call_args.kwargs['force'])
                rpc.assert_not_called()
        for key in ('<F8>','<F9>','<F10>'):
            self.assertTrue(self.root.bind_all(key))

    def test_wrong_password_never_restarts_camera(self):
        with patch('lockapp.gui.simpledialog.askstring',return_value='wrong'), patch(
                'lockapp.gui.request',side_effect=ValueError('Senha incorreta')), patch.object(
                self.app,'rpc') as rpc, patch('lockapp.gui.messagebox.showerror'):
            self.app.shortcut('restart-camera')
            deadline=time.monotonic()+2
            while self.app.messages.empty() and time.monotonic()<deadline:
                time.sleep(.01)
            self.app.tick()
            rpc.assert_not_called()
            self.assertFalse(self.app.auth_pending)

    def test_f8_after_login_only_requests_camera_restart(self):
        future=Future();future.set_result('Login OK')
        with patch('lockapp.gui.simpledialog.askstring',return_value='admin-test-password'), patch.object(
                self.app.executor,'submit',return_value=future), patch.object(self.app,'rpc') as rpc:
            self.app.shortcut('restart-camera')
            rpc.assert_not_called()
            self.app.tick()
            rpc.assert_called_once_with('restart-camera')

    def test_registration_requires_consent_and_keeps_progress_private(self):
        self.app.start_enroll()
        self.app.enroll_name.insert(0,'Pessoa Teste')
        with patch.object(self.app,'rpc') as rpc, patch('lockapp.gui.messagebox.showerror'):
            self.app.enroll_start.invoke()
            rpc.assert_not_called()
            self.app.enroll_consent.set(True)
            self.app.enroll_start.invoke()
            self.assertEqual(rpc.call_args.args[0],'enroll')
            self.assertTrue(rpc.call_args.kwargs['consent'])
        packet=self.packet('Cadastrando: Pessoa Teste')
        packet['state'].update(enrollment_state='active',enrollment=4,enrollment_total=5,
                               enrollment_result='Amostra aceita.')
        self.app.present(packet)
        self.assertEqual(self.app.progress['value'],4)
        self.assertEqual(self.app.enrollment_dialog.cget('text'),'4/5 amostras')
        self.assertEqual(self.app.status.cget('text'),'Olhe para a câmera')
        self.assertNotIn('Pessoa',self.app.status.cget('text'))

    def test_async_close_does_not_touch_destroyed_widgets(self):
        self.app.messages.put((lambda _:self.app.closed.set(),None,None))
        self.app.frames.put(self.packet())
        with patch.object(self.app,'present') as present:
            self.app.tick()
            present.assert_not_called()

    def test_native_x11_buffer_reuse_resize_and_cleanup(self):
        import tkinter as tk
        from PIL import Image
        from lockapp.x11_video import X11Video
        surface=tk.Frame(self.root)
        renderer=X11Video(surface)
        try:
            image=Image.new('RGB',(160,120),(60,100,150))
            for size in ((320,240),(320,240),(640,480),(320,240)):
                renderer.draw(image,size,[[.2,.2,.3,.4]],'#55b7ff')
                self.assertEqual(renderer.pixels.shape,(size[1],size[0],4))
                self.assertEqual(renderer.image.contents.bits_per_pixel,32)
        finally:
            renderer.close()
        self.assertIsNone(renderer.image)
        self.assertIsNone(renderer.display)
