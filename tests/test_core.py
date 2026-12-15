"""Testes que não requerem câmera nem GPIO."""
import os
import tempfile
import threading
import unittest
from unittest.mock import patch
import types
import sys
import time

import numpy as np

from lockapp.core import Relay, Store, Vision, check_password, normalized, password_hash, frame_wait, opencv_threads
from lockapp.server import create_app
from lockapp.diagnostics import FrameMetrics, SystemMetrics
from pathlib import Path


def vector(index=0):
    arr = np.zeros(128, dtype=np.float32)
    arr[index] = 1.0
    return arr


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(self.temp.name)

    def tearDown(self):
        self.store.db.close()
        self.temp.cleanup()

    def test_password_hash_and_wrong_password(self):
        self.assertFalse(self.store.has_password)
        self.store.set_password("Senha bastante forte 123")
        self.assertTrue(self.store.verify_password("Senha bastante forte 123"))
        self.assertFalse(self.store.verify_password("Senha incorreta"))
        self.assertNotIn("Senha bastante forte 123",
                         self.store.db.execute("SELECT value FROM meta WHERE key='admin_password'")
                         .fetchone()[0])

    def test_invalid_password(self):
        with self.assertRaises(ValueError):
            password_hash("curta")
        self.assertFalse(check_password("qualquer", "desconhecido"))

    def test_biometrics_encrypted_and_revocation(self):
        identifier = self.store.add_person("Pessoa Um", vector())
        saved = self.store.db.execute("SELECT embedding FROM persons").fetchone()[0]
        self.assertNotIn(b"[1.0,", saved)
        self.assertEqual(self.store.templates()[0][0], identifier)
        self.store.set_enabled(identifier, False)
        self.assertEqual(self.store.templates(), [])
        self.store.set_enabled(identifier, True)
        self.store.delete_person(identifier)
        self.assertEqual(self.store.list_people(), [])

    def test_reject_bad_camera_and_embeddings(self):
        with self.assertRaises(ValueError):
            normalized(np.zeros(128))
        with self.assertRaises(ValueError):
            self.store.set_camera(dict(device=0, width=999, height=480, fps=12, flip=False))
        self.assertEqual(self.store.settings()["camera"]["width"], 640)

    def test_access_parameters_are_bounded(self):
        values = dict(min_score=0.67, confirm_frames=6,
                      pulse_seconds=1.0)
        self.store.set_access(values)
        self.assertEqual(self.store.settings()["access"], values)
        with self.assertRaises(ValueError):
            self.store.set_access(dict(values, min_score=0.2))

    def test_obsolete_cooldown_removed_without_losing_settings(self):
        access = self.store.settings()["access"]
        self.assertNotIn("cooldown_seconds", access)
        settings = self.store.settings()
        settings["access"]["cooldown_seconds"] = 15
        settings["access"]["min_score"] = .67
        with self.store.lock, self.store.db:
            import json
            self.store._set_meta("settings", json.dumps(settings))
        reopened = Store(self.store.folder)
        try:
            self.assertNotIn("cooldown_seconds", reopened.settings()["access"])
            self.assertEqual(reopened.settings()["access"]["min_score"], .67)
        finally:
            reopened.db.close()

    def test_operation_mode_persists_and_never_selects_gpio(self):
        self.assertIsNone(self.store.operation_mode())
        self.assertEqual(self.store.resolve_operation_mode("mock", ""), "mock")
        self.store.set_operation_mode("arduino")
        self.assertEqual(self.store.resolve_operation_mode("mock", "/dev/ttyUSB0"), "arduino")
        self.assertEqual(self.store.resolve_operation_mode("mock", ""), "mock")
        with self.assertRaises(ValueError):
            self.store.resolve_operation_mode("gpio", "")
        self.assertEqual(self.store.resolve_operation_mode("arduino-physical", ""), "arduino-physical")
        with self.assertRaises(ValueError):
            self.store.set_operation_mode("gpio")
        self.store.set_operation_mode("mock")
        self.assertEqual(self.store.resolve_operation_mode("arduino", "/dev/ttyUSB0"), "mock")
        reopened = Store(self.temp.name)
        try:
            self.assertEqual(reopened.operation_mode(), "mock")
            self.assertEqual(reopened.audit_page("operation_mode_changed")["total"], 2)
        finally:
            reopened.db.close()

    def test_data_directory_not_world_readable(self):
        mode = os.stat(self.temp.name).st_mode & 0o777
        self.assertEqual(mode, 0o700)


class VisionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(self.temp.name)
        self.relay = Relay("mock")
        self.vision = Vision(self.store, self.relay, self.temp.name)

    def tearDown(self):
        self.relay.close()
        self.store.db.close()
        self.temp.cleanup()

    def _sample(self, vec, now, state="live"):
        self.sample_time = now
        self.vision.evidence.clock = lambda: self.sample_time
        self.vision.antispoof = types.SimpleNamespace(
            analyze=lambda frame, face: dict(state=state, score=.98))
        frame = np.random.default_rng(int(now * 1000)).integers(
            0, 256, (240, 320, 3), dtype=np.uint8)
        self.vision._recognize(vec, now, self.store.settings()["access"],
                               frame, np.array([100, 70, 100, 100]))

    def _clear(self, start):
        self.vision.evidence.clock = lambda: self.sample_time
        for offset in (0, .8, 1.6):
            self.sample_time = start + offset
            self.vision.evidence.empty(self.sample_time)

    def test_grant_without_empty_scene_and_no_duplicate_pulse(self):
        self.store.add_person("Ana", vector())
        self.vision.refresh()
        # A face already present at startup can qualify immediately.
        for now in (1, 1.2, 1.4, 1.6):
            self._sample(vector(), now)
        self.assertEqual(self.relay.until, 0)
        self._sample(vector(), 1.8)
        self.assertGreater(self.relay.until, 0)
        previous = self.store.audit_page("access_simulated")["total"]
        self._sample(vector(), 2)
        self.assertEqual(self.vision.snapshot()["status"], "Acesso já liberado")
        self.assertEqual(self.store.audit_page("access_simulated")["total"], previous)
        self.relay.off()
        # A single fresh empty observation rearms: no timed blank-scene gate.
        self.sample_time = 2.1
        self.vision.evidence.empty(self.sample_time)
        for now in (2.2, 2.4, 2.6, 2.8, 3.0):
            self._sample(vector(), now)
        self.assertEqual(self.store.audit_page("access_simulated")["total"], previous + 1)

    def test_simulated_grant_submits_serial_probe(self):
        self.store.add_person("Ana", vector())
        self.vision.refresh()
        self._clear(1)
        with patch("lockapp.core.submit_simulated_probe") as probe:
            for now in (3, 3.2, 3.4, 3.6):
                self._sample(vector(), now)
            probe.assert_not_called()
            self._sample(vector(), 3.8)
            probe.assert_called_once_with(self.store)
            self._sample(vector(), 4)
            probe.assert_called_once()

    def test_operation_mode_switch_is_simulation_only(self):
        with patch.dict(os.environ, {"LOCK_SERIAL_DIAGNOSTIC_PORT": "/dev/ttyUSB0"}):
            with self.assertRaises(ValueError):
                self.vision.set_operation_mode("arduino")
            with self.assertRaises(ValueError):
                self.vision.set_operation_mode("gpio", isolated=True)
            self.vision.set_operation_mode("arduino", isolated=True)
            self.assertEqual(self.vision.snapshot()["relay_mode"], "arduino")
            self.assertEqual(self.store.operation_mode(), "arduino")
            self.assertIsNone(self.relay.request)
            self.vision.set_operation_mode("mock")
        self.assertEqual(self.relay.mode, "mock")
        self.assertEqual(self.store.operation_mode(), "mock")
        self.assertIsNone(self.relay.request)
        self.assertEqual(self.relay.until, 0)

    def test_operation_mode_rejects_missing_serial_port(self):
        with patch.dict(os.environ, {"LOCK_SERIAL_DIAGNOSTIC_PORT": ""}):
            with self.assertRaises(ValueError):
                self.vision.set_operation_mode("arduino", isolated=True)
        self.assertIsNone(self.store.operation_mode())
        self.assertEqual(self.relay.mode, "mock")

    def test_selected_mock_does_not_submit_automatic_serial_probe(self):
        self.vision.set_operation_mode("mock")
        self.store.add_person("Ana", vector())
        self.vision.refresh()
        self._clear(1)
        with patch("lockapp.core.submit_simulated_probe") as probe:
            for now in (3, 3.2, 3.4, 3.6, 3.8):
                self._sample(vector(), now)
            probe.assert_not_called()
        self.assertEqual(self.store.audit_page("access_simulated")["total"], 1)

    def test_arduino_mode_only_simulates_and_submits_probe(self):
        self.relay.close()
        self.relay = Relay("arduino")
        self.vision = Vision(self.store, self.relay, self.temp.name)
        self.store.add_person("Ana", vector())
        self.vision.refresh()
        self._clear(1)
        with patch("lockapp.core.submit_simulated_probe") as probe:
            for now in (3, 3.2, 3.4, 3.6, 3.8):
                self._sample(vector(), now)
            probe.assert_called_once_with(self.store, enabled=True)
        self.assertIsNone(self.relay.request)
        self.assertIn("simulação", self.vision.snapshot()["status"])
        self.assertEqual(len(self.store.audit_page("access_simulated")["rows"]), 1)
        self.assertEqual(len(self.store.audit_page("access_granted")["rows"]), 0)

    def test_spoof_and_missing_evidence_block(self):
        self.store.add_person("Ana", vector())
        self.vision.refresh()
        self._clear(1)
        for i in range(6):
            self._sample(vector(), 3 + .2*i, "spoof")
        self.assertEqual(self.relay.until, 0)
        self.vision._recognize(vector(), 5, self.store.settings()["access"])
        self.assertEqual(self.relay.until, 0)

    def test_revocation_during_confirmation_blocks(self):
        ident = self.store.add_person("Ana", vector())
        self.vision.refresh()
        self._clear(1)
        for i in range(4):
            self._sample(vector(), 3 + .2*i)
        self.store.set_enabled(ident, False)
        self._sample(vector(), 3.8)
        self.assertEqual(self.relay.until, 0)

    def test_enrollment_captures_five_and_preserves_existing_people(self):
        self.store.add_person("Anterior", vector(1))
        self.vision.refresh()
        self.vision.begin_enroll("Nova pessoa")
        now = time.monotonic()
        for i in range(5):
            self.vision._do_enroll(vector(), now + i, .58)
        self.assertEqual(self.vision.snapshot()["enrollment_state"], "success")
        self.assertEqual(len(self.store.list_people()), 2)
        self.assertEqual(self.relay.until, 0)

    def test_enrollment_cancel_and_timeout_do_not_save(self):
        self.vision.begin_enroll("Pessoa teste")
        self.vision.cancel_enroll()
        self.assertEqual(self.vision.snapshot()["enrollment_state"], "cancelled")
        self.vision.begin_enroll("Pessoa teste")
        self.vision.enroll["deadline"] = time.monotonic() - 1
        self.assertEqual(self.vision.snapshot()["enrollment_state"], "error")
        self.assertEqual(self.store.list_people(), [])

    def test_enrollment_duplicate_and_mixed_identity_rejected(self):
        self.store.add_person("Existente", vector())
        self.vision.refresh()
        self.vision.begin_enroll("Duplicada")
        self.vision._do_enroll(vector(), time.monotonic(), .58)
        self.assertEqual(self.vision.snapshot()["enrollment_state"], "error")
        self.vision.begin_enroll("Misturada")
        now = time.monotonic()
        self.vision._do_enroll(vector(1), now, .58)
        self.vision._do_enroll(vector(2), now + 1, .58)
        self.assertEqual(self.vision.snapshot()["enrollment_state"], "error")
        self.assertEqual(len(self.store.list_people()), 1)

    def test_reject_ambiguous_top_two_scores(self):
        for index in range(3):
            self.store.add_person("Pessoa " + str(index), vector(0 if index < 2 else 1))
        self.vision.refresh()
        self.vision._recognize(vector(), 10, self.store.settings()["access"])
        self.assertEqual(self.vision.snapshot()["status"], "Rosto não autorizado")
        self.assertEqual(self.relay.until, 0)

    def test_reject_unknown_person(self):
        self.store.add_person("Ana", vector(0))
        self.vision.refresh()
        self.vision._recognize(vector(1), 10, self.store.settings()["access"])
        self.assertEqual(self.vision.snapshot()["status"], "Rosto não autorizado")
        self.assertEqual(self.relay.until, 0)


class RelayContractTests(unittest.TestCase):
    def test_removed_gpio_cannot_activate(self):
        with self.assertRaises(ValueError):
            Relay("gpio")

    def test_simulation_off_cancels_timer(self):
        relay = Relay("mock")
        relay.pulse(.5)
        self.assertGreater(relay.until, 0)
        relay.off()
        self.assertEqual(relay.until, 0)
        self.assertIsNone(relay._timer)


class DummyVision:
    def __init__(self):
        self.metrics = FrameMetrics()
        self.stop = threading.Event()
        self.restart = threading.Event()
        self.relay = Relay("mock")

    def snapshot(self):
        return {"status": "Procurando rostos", "enrollment": None,
                "enrollment_result": "", "relay_mode": "mock"}

    def frame(self):
        return None

    def refresh(self):
        pass

    def begin_enroll(self, name):
        pass

    def cancel_enroll(self):
        pass

class WebTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(self.temp.name)
        self.store.set_password("Senha Segura 12345")
        self.vision = DummyVision()
        self.app = create_app(self.store, self.vision)
        self.app.testing = True
        self.client = self.app.test_client()

    def tearDown(self):
        self.store.db.close()
        self.temp.cleanup()

    def test_password_login_and_csrf(self):
        self.assertEqual(self.client.get("/settings").status_code, 302)
        self.assertEqual(self.client.post("/login", data={"password": "Senha Segura 12345"}).status_code, 403)
        self.client.get("/login")
        with self.client.session_transaction() as sess:
            token = sess["csrf"]
        response = self.client.post("/login", data={
            "password": "Senha Segura 12345", "_csrf": token})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get("/settings").status_code, 200)
        self.assertEqual(self.client.post("/restart-camera", data={"_csrf": "errado"}).status_code, 403)

    def test_admin_changes_password_only_with_current_password(self):
        self.client.get("/login")
        with self.client.session_transaction() as sess:
            token = sess["csrf"]
        self.client.post("/login", data={"password": "Senha Segura 12345", "_csrf": token})
        with self.client.session_transaction() as sess:
            token = sess["csrf"]
        invalid = self.client.post("/change-password", data={
            "_csrf": token, "current_password": "senha-errada",
            "new_password": "Outra Senha Forte 1", "confirm_password": "Outra Senha Forte 1"})
        self.assertEqual(invalid.status_code, 302)
        self.assertFalse(self.store.verify_password("Outra Senha Forte 1"))
        valid = self.client.post("/change-password", data={
            "_csrf": token, "current_password": "Senha Segura 12345",
            "new_password": "Outra Senha Forte 1", "confirm_password": "Outra Senha Forte 1"})
        self.assertEqual(valid.status_code, 302)
        self.assertTrue(self.store.verify_password("Outra Senha Forte 1"))
        self.assertEqual(self.client.get("/settings").status_code, 302)

    def test_home_brand_and_icon_only_settings(self):
        page = self.client.get("/").data.decode("utf-8")
        self.assertIn('src="/static/logo-lsd.svg"', page)
        self.assertIn('aria-label="Abrir configurações"', page)
        self.assertNotIn('<span>Configurações</span>', page)
        self.assertNotIn('>FD</span>', page)
        with self.client.get("/static/logo-lsd.svg") as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"<svg", response.data)

    def test_admin_dashboard_navigation_and_counts(self):
        self.store.add_person("Pessoa ativa", vector())
        blocked = self.store.add_person("Pessoa bloqueada", vector(1))
        self.store.set_enabled(blocked, False)
        self.assertNotIn(b'data-metric="total"', self.client.get("/").data)
        self.assertEqual(self.client.get("/settings").status_code, 302)
        self.client.get("/login")
        with self.client.session_transaction() as sess:
            token = sess["csrf"]
        self.client.post("/login", data={
            "password": "Senha Segura 12345", "_csrf": token})
        response = self.client.get("/settings")
        self.assertEqual(response.status_code, 200)
        page = response.data.decode("utf-8")
        for section in ("visao-geral", "pessoas", "cadastro", "camera",
                        "acesso", "seguranca", "funcionamento"):
            self.assertIn(f'href="#{section}"', page)
            self.assertIn(f'id="{section}"', page)
        self.assertIn('data-metric="total">2</strong>', page)
        self.assertIn('data-metric="authorized">1</strong>', page)
        self.assertIn('data-metric="blocked">1</strong>', page)
        self.assertIn("Nenhuma saída física", page)
        self.assertNotIn("professor", page.lower())
        self.assertIn("bancada isolada", page.lower())
        self.assertIn("homologação elétrica", page.lower())
        self.assertIn("saída de emergência independente", page.lower())
        self.assertIn("admin.css", page)
        self.assertIn('id="dashboard-title"', page)
        self.assertIn('data-admin-view="overview people"', page)
        self.assertIn('data-view-link="relay"', page)

    def test_audit_history_filters_and_pagination(self):
        now = int(time.time())
        for _ in range(25):
            self.store.audit("access_simulated")
        self.store.audit("camera_changed")
        with self.store.lock, self.store.db:
            self.store.db.execute(
                "INSERT INTO audit(at,event) VALUES(?,?)",
                (now - 8 * 86400, "access_simulated"))
        first = self.store.audit_page("access_simulated", 168, 1)
        self.assertEqual(first["total"], 25)
        self.assertEqual(len(first["rows"]), 20)
        self.assertEqual(first["pages"], 2)
        second = self.store.audit_page("access_simulated", 168, 999)
        self.assertEqual(second["page"], 2)
        self.assertEqual(len(second["rows"]), 5)
        self.assertNotIn("person_id", first["rows"][0])
        self.assertEqual(self.client.get("/settings?event=access_simulated").status_code, 302)
        self.client.get("/login")
        with self.client.session_transaction() as sess:
            token = sess["csrf"]
        self.client.post("/login", data={
            "password": "Senha Segura 12345", "_csrf": token})
        response = self.client.get("/settings?event=access_simulated&hours=24&audit_page=2")
        self.assertEqual(response.status_code, 200)
        page = response.data.decode("utf-8")
        self.assertIn("Página 2 de 2", page)
        self.assertIn("25 evento(s) encontrado(s)", page)
        self.assertIn('href="#historico"', page)
        self.assertEqual(self.client.get("/settings?event=invalid&hours=-1&audit_page=bad").status_code, 200)

    def test_diagnostics_admin_only_and_no_public_metrics(self):
        self.assertEqual(self.client.get("/api/diagnostics").status_code, 302)
        self.assertNotIn("cpu_percent", self.client.get("/api/status").get_json())
        self.client.get("/login")
        with self.client.session_transaction() as sess:
            token = sess["csrf"]
        self.client.post("/login", data={
            "password": "Senha Segura 12345", "_csrf": token})
        response = self.client.get("/api/diagnostics")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["camera_state"], "initializing")
        self.assertIsNone(data["analysis_fps"])
        self.assertIn("uptime_seconds", data)
        self.assertNotIn("status", data)
        self.assertIn(b'id="diagnosticos"', self.client.get("/settings").data)

    def test_operation_mode_panel_and_removed_routes(self):
        self.client.get("/login")
        with self.client.session_transaction() as sess:
            token = sess["csrf"]
            sess["admin"] = True
            sess["auth_version"] = self.store.session_version()
        page = self.client.get("/settings").data
        self.assertIn(b"Modo de opera", page)
        self.assertIn(b"Modo atual: Simula", page)
        self.assertIn(b"Arduino Uno", page)
        self.assertIn(b'action="/serial-diagnostic"', page)
        self.assertIn(b'name="isolated"', page)
        for route in ("/diagnostics/arduino", "/diagnostics/relay-bench", "/diagnostics/face-bench"):
            self.assertEqual(self.client.post(route, data={"_csrf": token}).status_code, 404)
        self.assertEqual(self.vision.relay.until, 0)
        with patch.object(self.vision, "snapshot", return_value=dict(self.vision.snapshot(), relay_mode="arduino-physical")):
            gpio_page = self.client.get("/settings").data
            self.assertIn(b"Produ", gpio_page)
            self.assertNotIn(b'action="/serial-diagnostic"', gpio_page)
            self.assertEqual(self.client.post("/serial-diagnostic", data={
                "_csrf": token, "isolated": "1"}).status_code, 403)

    def test_web_operation_mode_requires_admin_csrf_and_safe_mode(self):
        relay = Relay("mock")
        vision = Vision(self.store, relay, self.temp.name)
        app = create_app(self.store, vision)
        app.testing = True
        client = app.test_client()
        try:
            client.get("/login")
            with client.session_transaction() as sess:
                token = sess["csrf"]
            self.assertEqual(client.post("/operation-mode", data={
                "_csrf": token, "mode": "mock"}).status_code, 302)
            self.assertIsNone(self.store.operation_mode())
            with client.session_transaction() as sess:
                sess["admin"] = True
                sess["auth_version"] = self.store.session_version()
            self.assertEqual(client.post("/operation-mode", data={
                "mode": "mock"}).status_code, 403)
            self.assertEqual(client.post("/operation-mode", data={
                "_csrf": token, "mode": "gpio", "isolated": "1"}).status_code, 400)
            self.assertIsNone(self.store.operation_mode())
            with patch.dict(os.environ, {"LOCK_SERIAL_DIAGNOSTIC_PORT": "/dev/ttyUSB0"}):
                page = client.get("/settings").data
                self.assertIn(b'action="/operation-mode"', page)
                self.assertIn(b'value="physical" disabled', page)
                self.assertEqual(client.post("/operation-mode", data={
                    "_csrf": token, "mode": "arduino"}).status_code, 302)
                self.assertIsNone(self.store.operation_mode())
                self.assertEqual(client.post("/operation-mode", data={
                    "_csrf": token, "mode": "arduino", "isolated": "1"}).status_code, 302)
                self.assertEqual(vision.snapshot()["relay_mode"], "arduino")
                self.assertEqual(self.store.operation_mode(), "arduino")
                self.assertIn(b"Arduino USB (simula", client.get("/settings").data)
                self.assertEqual(client.post("/operation-mode", data={
                    "_csrf": token, "mode": "mock"}).status_code, 302)
                self.assertEqual(vision.snapshot()["relay_mode"], "mock")
            self.assertIsNone(relay.request)
            with patch.object(vision, "snapshot", return_value=dict(vision.snapshot(), relay_mode="arduino-physical")):
                self.assertEqual(client.post("/operation-mode", data={
                    "_csrf": token, "mode": "mock"}).status_code, 403)
                self.assertNotIn(b'action="/operation-mode"', client.get("/settings").data)
        finally:
            relay.close()

    def test_password_change_revokes_other_admin_session(self):
        self.client.get("/login")
        with self.client.session_transaction() as sess:
            token = sess["csrf"]
        self.client.post("/login", data={"password": "Senha Segura 12345", "_csrf": token})
        self.assertEqual(self.client.get("/settings").status_code, 200)
        self.store.set_password("Nova senha segura 123")
        self.assertEqual(self.client.get("/settings").status_code, 302)
        self.assertEqual(self.client.get("/api/diagnostics").status_code, 302)

    def test_logout_revokes_access_to_private_panels(self):
        self.client.get("/login")
        with self.client.session_transaction() as sess:
            token = sess["csrf"]
        self.client.post("/login", data={
            "password": "Senha Segura 12345", "_csrf": token})
        with self.client.session_transaction() as sess:
            token = sess["csrf"]
        self.assertEqual(self.client.get("/api/diagnostics").status_code, 200)
        self.assertEqual(self.client.post("/logout", data={"_csrf": token}).status_code, 302)
        self.assertEqual(self.client.get("/settings?event=admin_login").status_code, 302)
        self.assertEqual(self.client.get("/api/diagnostics").status_code, 302)
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_private_responses_are_not_cached(self):
        self.client.get("/login")
        with self.client.session_transaction() as sess:
            token = sess["csrf"]
        self.client.post("/login", data={
            "password": "Senha Segura 12345", "_csrf": token})
        for path in ("/settings", "/api/diagnostics"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertEqual(response.headers["X-Frame-Options"], "DENY")

    def test_camera_status_is_inside_video_frame(self):
        page = self.client.get("/").data.decode("utf-8")
        self.assertRegex(
            page,
            r'(?s)<div class="live-camera">.*?<div class="camera-status-overlay">\s*<p id="live-status"'
        )

    def test_loopback_main_and_csp(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"PROCURANDO ROSTOS", response.data)
        self.assertIn("frame-ancestors", response.headers["Content-Security-Policy"])


class DiagnosticsTests(unittest.TestCase):
    def test_frame_metrics_and_stale_capture(self):
        metrics = FrameMetrics()
        metrics.record(10.0, 20)
        metrics.record(10.5, 40)
        sample = metrics.snapshot(10.5)
        self.assertEqual(sample["analysis_fps"], 2.0)
        self.assertEqual(sample["analysis_ms"], 30.0)
        self.assertEqual(metrics.snapshot(14)["camera_state"], "stalled")
        self.assertIsNone(metrics.snapshot(14)["analysis_fps"])
        metrics.reset("reconnecting")
        self.assertEqual(metrics.snapshot(15)["camera_state"], "reconnecting")

    def test_system_metrics_from_fake_linux_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            metrics = SystemMetrics(root, root)
            self.assertIsNone(metrics.memory())
            self.assertIsNone(metrics.temperature())
            (root / "meminfo").write_text("MemTotal: 1000 kB\nMemAvailable: 400 kB\n")
            self.assertEqual(metrics.memory(), 60.0)
            zone = root / "thermal_zone0"
            zone.mkdir()
            (zone / "type").write_text("cpu-thermal")
            (zone / "temp").write_text("45500")
            self.assertEqual(metrics.temperature(), 45.5)
            (root / "stat").write_text("cpu 10 0 10 80 0 0 0 0\n")
            self.assertIsNone(metrics.cpu())
            metrics.last_cpu_at = None
            (root / "stat").write_text("cpu 30 0 30 140 0 0 0 0\n")
            self.assertEqual(metrics.cpu(), 40.0)


if __name__ == "__main__":
    unittest.main()


class PerformanceTests(unittest.TestCase):
    def test_wait_uses_remaining_budget(self):
        self.assertAlmostEqual(frame_wait(20, .02), .03)
        self.assertEqual(frame_wait(20, .08), 0)

    def test_thread_limit(self):
        for value in ("0", "999", "invalid"):
            with patch.dict(os.environ, {"LOCK_CV_THREADS": value}):
                self.assertIn(opencv_threads(), range(1, 5))


class LocalSecurityTests(unittest.TestCase):
    def test_instance_lock_excludes_second_process(self):
        from lockapp.local_config import instance_lock
        with tempfile.TemporaryDirectory() as root:
            with instance_lock(root):
                with self.assertRaises(RuntimeError):
                    with instance_lock(root):
                        pass

    def test_local_config_precedence_and_no_shell(self):
        from lockapp.local_config import load_local_config
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "operation.env"
            path.write_text("LOCK_RELAY_MODE=arduino-physical\nLOCK_CV_THREADS=2\n")
            path.chmod(0o600)
            with patch.dict(os.environ, {"LOCK_RELAY_MODE": "mock"}, clear=True):
                load_local_config(path)
                self.assertEqual(os.environ["LOCK_RELAY_MODE"], "mock")
                self.assertEqual(os.environ["LOCK_CV_THREADS"], "2")
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                load_local_config(path)
