import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from lockapp.performance import UiMetrics,summary
from scripts.project_cache import candidates
from lockapp.gui import external_message


class PerformanceTests(unittest.TestCase):
    def test_summary_does_not_invent_missing_measurements(self):
        self.assertIsNone(summary([None,None]))
        self.assertEqual(summary([1,2,3,4])['median'],2.5)

    def test_cache_plan_excludes_data_backups_source_and_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name in ('lockapp/__pycache__/x.pyc','tests/test_x.py',
                         'backups/__pycache__/backup.pyc','lockapp/backups/__pycache__/backup.pyc',
                         'data/biometric.key'):
                p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'x')
            (root/'lockapp/__pycache__/secret.pyc').symlink_to(root/'data/biometric.key')
            self.assertEqual(candidates(root),[root/'lockapp/__pycache__/x.pyc'])

    def test_ui_metrics_contain_only_numeric_performance_data(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'XDG_RUNTIME_DIR':tmp}):
            metrics=UiMetrics('/tmp/test-data')
            with patch('lockapp.performance.time.monotonic',return_value=10.):
                metrics.record(9.9,2.)
            with patch('lockapp.performance.time.monotonic',return_value=12.1):
                metrics.record(12.,3.)
            data=json.loads(metrics.path.read_text())
            self.assertEqual(data['frames_total'],2)
            self.assertNotIn('name',data)
            self.assertEqual(metrics.path.stat().st_mode&0o777,0o600)

    def test_external_screen_has_closed_vocabulary(self):
        health={'camera_state':'active','relay_mode':'arduino-physical','arduino_state':'connected'}
        cases={'Nome privado /dev/video1 FPS=25':'Olhe para a câmera',
               'Acesso permitido: Pessoa Teste':'Acesso autorizado',
               'Rosto não autorizado: Pessoa Teste':'Acesso recusado',
               'Aproxime o rosto da câmera':'Aproxime o rosto'}
        for status,expected in cases.items():
            self.assertEqual(external_message({'status':status},health),expected)
        self.assertEqual(external_message({'status':'Acesso permitido'},dict(health,camera_state='error')),
                         'Câmera indisponível')
