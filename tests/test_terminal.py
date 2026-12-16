import json
from pathlib import Path
import socket
import socketserver
import stat
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from lockapp.core import Store
from lockapp.terminal import TerminalControl, _Handler, admin, enroll, panel, panel_text, request, socket_path


PASSWORD = 'senha-terminal-teste-123'


class TerminalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(self.tmp.name)
        self.addCleanup(self.store.db.close)
        self.store.set_password(PASSWORD)
        self.vision = Mock()
        self.vision.snapshot.return_value = {
            'status': 'Acesso permitido: Pessoa privada', 'relay_mode': 'mock',
            'enrollment': None, 'enrollment_state': 'idle',
            'enrollment_result': '', 'enrollment_total': 12,
        }
        self.vision.metrics.snapshot.return_value = {'camera_state': 'active'}
        self.vision.capture_metrics.return_value = {'capture_fps': 15.0}
        self.vision.relay.health.return_value = {'arduino_state': 'connected'}
        self.control = TerminalControl(self.store, self.vision)

    def call(self, action, **values):
        return self.control.dispatch({'action': action, 'password': PASSWORD, **values})

    def test_unauthenticated_commands_cannot_mutate_data(self):
        for action in ('enroll', 'delete', 'camera', 'access', 'password'):
            with self.assertRaisesRegex(ValueError, 'Senha administrativa'):
                self.control.dispatch({'action': action})
        self.vision.begin_enroll.assert_not_called()
        self.vision.refresh.assert_not_called()
        self.assertTrue(self.store.verify_password(PASSWORD))

    def test_password_attempts_are_limited(self):
        for _ in range(5):
            with self.assertRaises(ValueError):
                self.control.dispatch({'action': 'login', 'password': 'errada'})
        with self.assertRaisesRegex(ValueError, 'Muitas tentativas'):
            self.call('login')

    def test_status_does_not_disclose_person_name(self):
        state = self.control.dispatch({'action': 'status'})
        self.assertEqual(state['status'], 'Acesso permitido')
        self.assertNotIn('Pessoa privada', json.dumps(state))
        self.assertEqual(state['camera_state'], 'active')
        self.assertEqual(state['enabled_people'], 0)

    def test_graphical_view_is_read_only_and_has_no_names(self):
        self.vision.visual.packet.return_value = {'image': None, 'boxes': []}
        view = self.control.dispatch({'action': 'view'})
        self.assertEqual(view['feed']['boxes'], [])
        self.assertNotIn('Pessoa privada', json.dumps(view))
        self.vision.relay.pulse.assert_not_called()

    def test_panel_warns_when_no_authorized_person_exists(self):
        state = self.control.dispatch({'action': 'status'})
        self.assertIn('Nenhuma pessoa autorizada', panel_text(state))
        self.assertNotIn('PRONTA PARA RECONHECIMENTO', panel_text(state))
        person = self.store.add_person('Pessoa Teste', np.ones(128))
        state = self.control.dispatch({'action': 'status'})
        self.assertEqual(state['enabled_people'], 1)
        self.assertIn('PRONTA PARA RECONHECIMENTO', panel_text(state))
        self.store.set_enabled(person, False)
        self.assertEqual(self.control.dispatch({'action': 'status'})['enabled_people'], 0)

    def test_panel_recovers_after_backend_unavailable(self):
        with patch('lockapp.terminal.request', side_effect=[RuntimeError('off'),
                  {'status': 'Procurando rostos', 'camera_state': 'active',
                   'arduino_state': 'connected', 'enabled_people': 1}]), patch(
                'lockapp.terminal.sys.stdin.isatty', return_value=False), patch(
                'lockapp.terminal.time.sleep', side_effect=[None, KeyboardInterrupt()]), patch(
                'lockapp.terminal.show') as output, patch('builtins.print'):
            panel(self.tmp.name)
        self.assertIn('Aguardando o servico', output.call_args_list[0].args[0])
        self.assertIn('PRONTA PARA RECONHECIMENTO', output.call_args_list[1].args[0])

    def test_enrollment_requires_consent(self):
        with self.assertRaisesRegex(ValueError, 'consentimento'):
            self.call('enroll', name='Pessoa Teste')
        self.vision.begin_enroll.assert_not_called()
        self.call('enroll', name='Pessoa Teste', consent=True)
        self.vision.begin_enroll.assert_called_once_with('Pessoa Teste')

    def test_permissions_and_delete_refresh_recognition(self):
        person = self.store.add_person('Pessoa Teste', np.ones(128))
        self.call('disable', id=person)
        self.assertFalse(self.store.is_enabled(person))
        self.call('enable', id=person)
        self.assertTrue(self.store.is_enabled(person))
        with self.assertRaisesRegex(ValueError, 'Confirme'):
            self.call('delete', id=person)
        self.assertEqual(len(self.store.list_people()), 1)
        self.call('delete', id=person, confirm=True)
        self.assertEqual(self.store.list_people(), [])
        self.assertEqual(self.vision.refresh.call_count, 3)

    def test_camera_validation_and_restart(self):
        values = self.store.settings()['camera']
        values['device'] = 1
        self.call('camera', values=values)
        self.assertEqual(self.store.settings()['camera']['device'], 1)
        self.vision.restart.set.assert_called_once()
        values['device'] = 99
        with self.assertRaises(ValueError):
            self.call('camera', values=values)

    def test_password_rotation_invalidates_old_credential(self):
        self.call('password', new_password='outra-senha-teste-456')
        with self.assertRaisesRegex(ValueError, 'Senha administrativa'):
            self.call('people')
        self.assertEqual(self.control.dispatch({
            'action': 'people', 'password': 'outra-senha-teste-456'}), [])

    def test_console_does_not_offer_direct_actuation(self):
        with self.assertRaisesRegex(ValueError, 'desconhecido'):
            self.call('pulse')
        self.vision.relay.pulse.assert_not_called()

    def test_camera_restart_requires_password_and_does_not_actuate(self):
        with self.assertRaisesRegex(ValueError,'Senha administrativa'):
            self.control.dispatch({'action':'restart-camera'})
        self.vision.restart.set.assert_not_called()
        self.call('restart-camera')
        self.vision.restart.set.assert_called_once()
        self.vision.relay.pulse.assert_not_called()
        self.vision.relay.off.assert_not_called()

    def test_lightweight_view_forwards_last_seen_frame(self):
        self.vision.visual.packet.return_value={'unchanged':True,'sequence':4}
        self.control.dispatch({'action':'view','after_sequence':4})
        self.vision.visual.packet.assert_called_once_with(4)

    def test_ctrl_c_during_enrollment_cancels_capture(self):
        with patch('builtins.input', return_value='SIM'), patch(
                'lockapp.terminal.request', side_effect=['started', KeyboardInterrupt(), 'cancelled']) as rpc:
            with self.assertRaises(KeyboardInterrupt):
                enroll(self.tmp.name, PASSWORD, 'Pessoa Teste')
            self.assertEqual(rpc.call_args.args[1], 'cancel-enroll')

    def test_menu_exit_does_not_stop_recognition(self):
        with patch('lockapp.terminal.getpass.getpass', return_value=PASSWORD), patch(
                'builtins.input', return_value='0'), patch('lockapp.terminal.request', return_value='OK'):
            admin(self.tmp.name)
        self.vision.shutdown.assert_not_called()

    def test_socket_transport_and_malformed_input(self):
        with socketserver.UnixStreamServer(str(socket_path(self.tmp.name)), _Handler) as server:
            server.control = self.control
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                state = request(self.tmp.name, 'status')
                self.assertEqual(state['camera_state'], 'active')
                with self.assertRaisesRegex(ValueError, 'Senha administrativa'):
                    request(self.tmp.name, 'people', 'errada')
                with socket.socket(socket.AF_UNIX) as client:
                    client.connect(str(socket_path(self.tmp.name)))
                    client.sendall(b'not-json\n')
                    result = json.loads(client.recv(8192))
                    self.assertFalse(result['ok'])
            finally:
                server.shutdown()
                thread.join()


class DaemonTests(unittest.TestCase):
    def test_daemon_uses_private_socket_and_cleans_up_on_sigterm(self):
        with tempfile.TemporaryDirectory() as folder:
            script = '''
import sys, threading
from types import SimpleNamespace
from lockapp.core import Store
from lockapp.terminal import serve_terminal
store = Store(sys.argv[1])
vision = SimpleNamespace(
    stop=threading.Event(), thread=None,
    snapshot=lambda: {'status':'Procurando rostos','relay_mode':'mock'},
    metrics=SimpleNamespace(snapshot=lambda: {'camera_state':'active'}),
    relay=SimpleNamespace(health=lambda: {'arduino_state':'connected'}))
serve_terminal(store, vision)
store.db.close()
'''
            process = subprocess.Popen([sys.executable, '-c', script, folder],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            try:
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    if socket_path(folder).exists():
                        break
                    if process.poll() is not None:
                        self.fail(process.stderr.read().decode())
                    time.sleep(.05)
                self.assertEqual(stat.S_IMODE(socket_path(folder).stat().st_mode), 0o600)
                self.assertEqual(request(folder, 'status')['camera_state'], 'active')
                process.terminate()
                self.assertEqual(process.wait(timeout=10), 0)
                self.assertFalse(socket_path(folder).exists())
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                process.stderr.close()
