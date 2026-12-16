"""Núcleo local: dados biométricos, controle físico e captura de câmera."""
import base64
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
import secrets
import sqlite3
import stat
import threading
import time
import uuid

import cv2
import numpy as np
from cryptography.fernet import Fernet

from .diagnostics import FrameMetrics
from .anti_spoof import AntiSpoofEngine
from .decision import State
from .evidence import Evidence
from .inference import FaceInference
from .serial_bench import SERIAL_TEST_LOCK, submit_simulated_probe
from .arduino_relay import ArduinoRelayError
from .capture import CameraCapture
from .preview import PreviewEncoder, preview_fps
from .visual import VisualFeed

LOG = logging.getLogger(__name__)
DEFAULTS = {
    "camera": {"device": 0, "width": 640, "height": 480, "fps": 20, "flip": False},
    "access": {"min_score": 0.58, "confirm_frames": 5, "pulse_seconds": 1.5},
}
MODEL_FILES = ("face_detection_yunet_2023mar.onnx", "face_recognition_sface_2021dec.onnx")


def frame_wait(fps, elapsed):
    """Wait only for the unused part of the frame budget."""
    return max(0.0, 1 / fps - elapsed)


def opencv_threads():
    """Bound CPU parallelism on the Orange Pi; allow local tuning."""
    available = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 1)
    try:
        requested = int(os.getenv("LOCK_CV_THREADS", "2"))
    except ValueError:
        requested = 2
    return max(1, min(available, 4, requested))
ENROLL_SAMPLES = 5
ENROLL_TIMEOUT = 90


def diagnostic_port_valid(port):
    return isinstance(port, str) and port.startswith(
        ("/dev/ttyUSB", "/dev/ttyACM", "/dev/serial/by-id/"))


def normalized(values):
    arr = np.asarray(values, dtype=np.float32).reshape(-1)
    if arr.size != 128 or not np.all(np.isfinite(arr)):
        raise ValueError("Vetor facial inválido")
    norm = float(np.linalg.norm(arr))
    if norm < 1e-6:
        raise ValueError("Vetor facial vazio")
    return arr / norm


def password_hash(password):
    if len(password) < 12 or len(password) > 256:
        raise ValueError("A senha precisa ter entre 12 e 256 caracteres")
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(key).decode()


def check_password(password, encoded):
    try:
        method, salt, value = encoded.split("$")
        if method != "scrypt":
            return False
        candidate = hashlib.scrypt(password.encode("utf-8"),
                                   salt=base64.b64decode(salt), n=2**14, r=8, p=1)
        return hmac.compare_digest(candidate, base64.b64decode(value))
    except (ValueError, TypeError):
        return False


def _secret(path, generate):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as file:
            file.write(generate())
            file.flush()
            os.fsync(file.fileno())
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
            raise RuntimeError("Arquivo de segredo deve ser regular e privado")
        data = file.read(4097)
        if not 0 < len(data) <= 4096:
            raise RuntimeError("Arquivo de segredo inválido")
        return data


class Store:
    def __init__(self, folder):
        self.folder = Path(folder).expanduser().resolve()
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.folder, 0o700)
        self.lock = threading.RLock()
        self.session_key = _secret(self.folder / "session.key", lambda: secrets.token_bytes(32))
        self.fernet = Fernet(_secret(self.folder / "biometric.key", Fernet.generate_key))
        self.db = sqlite3.connect(self.folder / "lock.sqlite3", check_same_thread=False)
        os.chmod(self.folder / "lock.sqlite3", 0o600)
        self.db.row_factory = sqlite3.Row
        self._settings_cache = None
        self._last_audit_cleanup = time.monotonic()
        with self.lock, self.db:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA secure_delete=ON")
            self.db.execute("""CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY, value TEXT NOT NULL)""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS persons (
                id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                enabled INTEGER NOT NULL DEFAULT 1, embedding BLOB NOT NULL,
                created_at INTEGER NOT NULL)""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL,
                event TEXT NOT NULL, person_id TEXT)""")
            self.db.execute("CREATE INDEX IF NOT EXISTS audit_at_idx ON audit(at)")
            self.db.execute("CREATE INDEX IF NOT EXISTS audit_event_at_idx ON audit(event, at)")
            self.db.execute("DELETE FROM audit WHERE at < ?", (int(time.time()) - 7 * 86400,))
            if self._meta("settings") is None:
                self._set_meta("settings", json.dumps(DEFAULTS))
            # Remove the obsolete additional cooldown from existing installations.
            settings = json.loads(self._meta("settings"))
            if "cooldown_seconds" in settings["access"]:
                del settings["access"]["cooldown_seconds"]
                self._set_meta("settings", json.dumps(settings))

    def _meta(self, key):
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else None

    def _set_meta(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (key, value))

    @property
    def has_password(self):
        with self.lock:
            return self._meta("admin_password") is not None

    def set_password(self, password):
        encoded = password_hash(password)
        with self.lock, self.db:
            self._set_meta("admin_password", encoded)
        self.audit("password_changed")

    def verify_password(self, password):
        with self.lock:
            encoded = self._meta("admin_password")
        return bool(encoded and len(password) <= 256 and check_password(password, encoded))

    def session_version(self):
        with self.lock:
            encoded = self._meta("admin_password") or ""
            return hmac.new(self.session_key, encoded.encode(), hashlib.sha256).hexdigest()

    def is_enabled(self, person_id):
        with self.lock:
            return self.db.execute(
                "SELECT 1 FROM persons WHERE id=? AND enabled=1", (person_id,)
            ).fetchone() is not None

    def settings(self):
        with self.lock:
            if self._settings_cache is None:
                self._settings_cache = json.loads(self._meta("settings"))
            return {key: dict(value) for key, value in self._settings_cache.items()}

    def operation_mode(self):
        with self.lock:
            value = self._meta("operation_mode")
            return value if value in ("mock", "arduino") else None

    def set_operation_mode(self, mode):
        if mode not in ("mock", "arduino"):
            raise ValueError("Modo não permitido pelo painel")
        with self.lock, self.db:
            self._set_meta("operation_mode", mode)
            self.db.execute("INSERT INTO audit(at,event) VALUES(?,?)",
                            (int(time.time()), "operation_mode_changed"))

    def resolve_operation_mode(self, default, port):
        """A preferência web nunca habilita nem substitui um modo físico."""
        if default == "arduino-physical":
            return default
        if default not in ("mock", "arduino"):
            raise ValueError("Modo de relé inválido; GPIO direto foi removido")
        saved = self.operation_mode()
        if saved == "arduino" and not diagnostic_port_valid(port):
            return "mock"
        return saved or default

    def set_camera(self, values):
        camera = {
            "device": int(values["device"]), "width": int(values["width"]),
            "height": int(values["height"]), "fps": int(values["fps"]),
            "flip": bool(values["flip"]),
        }
        if not (0 <= camera["device"] <= 9 and
                camera["width"] in (320, 640, 800, 1280) and
                camera["height"] in (240, 480, 600, 720) and
                1 <= camera["fps"] <= 25):
            raise ValueError("Configuração de câmera fora dos limites")
        with self.lock, self.db:
            current = self.settings()
            current["camera"] = camera
            self._set_meta("settings", json.dumps(current))
            self._settings_cache = None

    def set_access(self, values):
        access = {
            "min_score": float(values["min_score"]),
            "confirm_frames": int(values["confirm_frames"]),
            "pulse_seconds": float(values["pulse_seconds"]),
        }
        if not (0.55 <= access["min_score"] <= 0.85 and
                5 <= access["confirm_frames"] <= 12 and
                0.5 <= access["pulse_seconds"] <= 2.0):
            raise ValueError("Limites de segurança inválidos")
        with self.lock, self.db:
            current = self.settings()
            current["access"] = access
            self._set_meta("settings", json.dumps(current))
            self._settings_cache = None

    def list_people(self):
        with self.lock:
            rows = self.db.execute(
                "SELECT id, name, enabled, created_at FROM persons ORDER BY name").fetchall()
        return [dict(row) for row in rows]

    def templates(self, include_disabled=False):
        with self.lock:
            query = "SELECT id, name, embedding FROM persons"
            if not include_disabled:
                query += " WHERE enabled=1"
            rows = self.db.execute(query).fetchall()
            return [(row["id"], row["name"],
                     normalized(json.loads(self.fernet.decrypt(row["embedding"]).decode())))
                    for row in rows]

    def add_person(self, name, embedding):
        name = " ".join(name.split())
        if not (2 <= len(name) <= 70) or any(ord(c) < 32 for c in name):
            raise ValueError("Nome deve ter entre 2 e 70 caracteres")
        person_id = str(uuid.uuid4())
        payload = self.fernet.encrypt(json.dumps(normalized(embedding).tolist()).encode())
        with self.lock, self.db:
            self.db.execute(
                "INSERT INTO persons(id,name,embedding,created_at) VALUES(?,?,?,?)",
                (person_id, name, payload, int(time.time())))
        self.audit("enrolled", person_id)
        return person_id

    def set_enabled(self, person_id, enabled):
        with self.lock, self.db:
            cursor = self.db.execute("UPDATE persons SET enabled=? WHERE id=?",
                                     (int(bool(enabled)), person_id))
            if cursor.rowcount != 1:
                raise ValueError("Pessoa não encontrada")
        self.audit("permission_changed", person_id)

    def delete_person(self, person_id):
        with self.lock, self.db:
            cursor = self.db.execute("DELETE FROM persons WHERE id=?", (person_id,))
            if cursor.rowcount != 1:
                raise ValueError("Pessoa não encontrada")
            self.db.execute("UPDATE audit SET person_id=NULL WHERE person_id=?", (person_id,))
        with self.lock:
            busy, _, _ = self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if busy:
                LOG.warning("Checkpoint de exclusão pendente; verifique os leitores do banco")
        self.audit("deleted")

    def audit(self, event, person_id=None):
        with self.lock, self.db:
            now = int(time.time())
            if time.monotonic() - self._last_audit_cleanup >= 3600:
                self.db.execute("DELETE FROM audit WHERE at < ?", (now - 7 * 86400,))
                self._last_audit_cleanup = time.monotonic()
            self.db.execute("INSERT INTO audit(at,event,person_id) VALUES(?,?,?)",
                            (now, event, person_id))

    def recent_audit(self):
        with self.lock:
            return [dict(row) for row in self.db.execute(
                "SELECT at,event,person_id FROM audit ORDER BY id DESC LIMIT 30")]

    def audit_page(self, event=None, hours=168, page=1):
        """Paginate recent audit events without disclosing biometric or person data."""
        if hours not in (24, 72, 168):
            raise ValueError("Período inválido")
        page = max(1, page)
        size = 20
        where = "at >= ?"
        params = [int(time.time()) - hours * 3600]
        if event:
            where += " AND event = ?"
            params.append(event)
        with self.lock:
            total = self.db.execute(
                "SELECT COUNT(*) FROM audit WHERE " + where, params
            ).fetchone()[0]
            pages = max(1, (total + size - 1) // size)
            page = min(page, pages)
            rows = self.db.execute(
                "SELECT at,event FROM audit WHERE " + where
                + " ORDER BY at DESC, id DESC LIMIT ? OFFSET ?",
                [*params, size, (page - 1) * size],
            ).fetchall()
        return {"rows": [dict(row) for row in rows], "total": total,
                "page": page, "pages": pages}


class Relay:
    """Simulation-only relay. Physical operation is exclusively Arduino USB."""
    def __init__(self, mode="mock"):
        if mode not in ("mock", "arduino"):
            raise ValueError("Modo inválido: use mock, arduino ou arduino-physical")
        self.lock = threading.RLock()
        self.request = None
        self.until = 0.0
        self._timer = None
        self.mode = mode
        LOG.warning("RELÉ EM SIMULAÇÃO: nenhuma saída física será acionada")

    def pulse(self, seconds):
        with self.lock:
            if self.until > time.monotonic():
                return
            LOG.warning("SIMULAÇÃO de abertura por %.2f segundos", seconds)
            self.until = time.monotonic() + float(seconds)
            self._timer = threading.Timer(float(seconds), self.off)
            self._timer.daemon = True
            self._timer.start()

    def tick(self):
        with self.lock:
            if self.until and time.monotonic() >= self.until:
                self.off()

    def off(self):
        with self.lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            self.until = 0.0

    def close(self):
        self.off()


class Vision:
    def __init__(self, store, relay, model_dir):
        self.store, self.relay = store, relay
        self.model_dir = Path(model_dir)
        self.mu = threading.RLock()
        self.status = "Inicializando câmera"
        self.preview = None
        self.visual = VisualFeed()
        self.active_capture = None
        self.capture_config = None
        self.metrics = FrameMetrics()
        self.enroll = None
        self.enroll_result = ""
        self.enroll_state = "idle"
        self.restart = threading.Event()
        self.stop = threading.Event()
        self.thread = None
        self.templates = []
        self.evidence = Evidence()
        self.antispoof = None
        self._relay_generation = getattr(relay, "generation", None)
        self.refresh()

    def refresh(self):
        templates = self.store.templates()
        all_templates = self.store.templates(include_disabled=True)
        with self.mu:
            self.templates = templates
            self.template_matrix = np.ascontiguousarray(
                np.stack([item[2] for item in templates]) if templates else np.empty((0, 128)),
                dtype=np.float32)
            self.all_templates = all_templates
            self.evidence.invalidate()

    def start(self):
        if self.thread is not None:
            raise RuntimeError("Captura já iniciada")
        for name in MODEL_FILES:
            if not (self.model_dir / name).is_file():
                raise RuntimeError("Modelo ausente: " + name + ". Execute download_models.py")
        threads = opencv_threads()
        cv2.setUseOptimized(True)
        cv2.setNumThreads(threads)
        LOG.info("OpenCV: %d threads; prévia independente até %d FPS", threads, preview_fps())
        self.antispoof = AntiSpoofEngine(model_dir=self.model_dir / "antispoof")
        self.thread = threading.Thread(target=self._run, name="camera", daemon=True)
        self.thread.start()

    def set_operation_mode(self, mode, isolated=False):
        """Troca somente entre simulações, sem substituir o controlador."""
        if mode not in ("mock", "arduino"):
            raise ValueError("Modo não permitido pelo painel")
        if mode == "arduino" and not diagnostic_port_valid(
                os.getenv("LOCK_SERIAL_DIAGNOSTIC_PORT", "")):
            raise ValueError("Porta de diagnóstico não configurada.")
        if mode == "arduino" and not isolated:
            raise ValueError("Confirme a bancada isolada, sem atuador conectado.")
        with self.mu, self.relay.lock:
            if self.relay.mode not in ("mock", "arduino") or self.relay.request is not None:
                raise ValueError("Modo físico não pode ser alterado pelo painel.")
            if self.enroll is not None or self.stop.is_set() or self.restart.is_set():
                raise ValueError("Troca indisponível durante cadastro ou reinicialização.")
            if not SERIAL_TEST_LOCK.acquire(blocking=False):
                raise ValueError("Aguarde o diagnóstico serial em andamento.")
            try:
                self.store.set_operation_mode(mode)
                self.relay.off()
                if self.relay._timer is not None:
                    self.relay._timer.cancel()
                    self.relay._timer = None
                self.relay.mode = mode
                self.evidence.invalidate()
                self.status = "Modo simulado atualizado"
            finally:
                SERIAL_TEST_LOCK.release()

    def begin_enroll(self, name):
        name = " ".join(name.split())
        if not 2 <= len(name) <= 70:
            raise ValueError("Nome inválido")
        with self.mu:
            if self.enroll is not None:
                raise ValueError("Já existe um cadastro em andamento")
            if self.stop.is_set():
                raise ValueError("Cadastro indisponível durante a operação atual.")
            if any(p["name"].casefold() == name.casefold() for p in self.store.list_people()):
                raise ValueError("Nome já cadastrado")
            self.evidence.invalidate()
            self.relay.off()
            self.enroll = {"name": name, "samples": [], "next": 0.0,
                           "deadline": time.monotonic() + ENROLL_TIMEOUT}
            self.enroll_state = "active"
            self.enroll_result = "Centralize o rosto e olhe para a câmera."

    def _finish_enroll(self, state, message):
        self.enroll = None
        self.enroll_state = state
        self.enroll_result = message
        self.evidence.invalidate()

    def cancel_enroll(self):
        with self.mu:
            if self.enroll is not None:
                self._finish_enroll("cancelled", "Cadastro cancelado. Nenhuma biometria salva.")

    def _enroll_timeout(self, now):
        if self.enroll is not None and now >= self.enroll["deadline"]:
            self._finish_enroll("error", "Tempo esgotado. Tente novamente com boa iluminação.")

    def _enroll_hint(self, message):
        if self.enroll is not None:
            self.enroll_result = message

    def snapshot(self):
        with self.mu:
            now = time.monotonic()
            self._enroll_timeout(now)
            progress = (len(self.enroll["samples"]) if self.enroll else None)
            return {"status": self.status, "enrollment": progress,
                    "enrollment_result": self.enroll_result, "relay_mode": self.relay.mode,
                    "enrollment_state": self.enroll_state,
                    "enrollment_total": ENROLL_SAMPLES,
                    "enrollment_seconds": max(0, int(self.enroll["deadline"] - now + .99)) if self.enroll else 0}

    def frame(self):
        preview = self.preview
        return preview.latest() if preview is not None else None

    def preview_metrics(self):
        preview = self.preview
        return preview.snapshot() if preview is not None else {"preview_fps": None}

    def capture_metrics(self):
        capture = self.active_capture
        return capture.snapshot() if capture is not None else {'capture_fps': None}

    def _close_capture(self, cap):
        self.visual.clear()
        self.active_capture = None
        self.capture_config = None
        preview, self.preview = self.preview, None
        try:
            if cap is not None:
                cap.close()
        finally:
            if preview is not None:
                preview.close()

    def _grant_still_valid(self, generation):
        cap = self.active_capture
        return (not self.stop.is_set() and not self.restart.is_set()
                and self.enroll is None
                and getattr(self.relay, "generation", None) == generation
                and not getattr(self.relay, "faulted", False)
                and (self.thread is None or (
                    cap is not None and not cap.mailbox.closed
                    and self.store.settings()["camera"] == self.capture_config)))

    def _run(self):
        cap = None
        last_open_attempt = 0
        previous_frame = None
        last_unique = time.monotonic()
        previous_access = None
        inference = FaceInference(parallel=os.getenv("LOCK_PARALLEL_INFERENCE") == "1")
        try:
            detector = cv2.FaceDetectorYN.create(
                str(self.model_dir / MODEL_FILES[0]), "", (320, 240), 0.9, 0.3, 5)
            recognizer = cv2.FaceRecognizerSF.create(str(self.model_dir / MODEL_FILES[1]), "")
            while not self.stop.is_set():
                self.relay.tick()
                with self.mu:
                    generation = getattr(self.relay, "generation", None)
                    if generation != self._relay_generation:
                        self.evidence.invalidate()
                        self._relay_generation = generation
                    self._enroll_timeout(time.monotonic())
                settings = self.store.settings()
                cc = settings["camera"]
                if previous_access != settings["access"]:
                    with self.mu:
                        self.evidence.invalidate()
                    previous_access = dict(settings["access"])
                if self.restart.is_set():
                    self.restart.clear()
                    self.metrics.reset("reconnecting")
                    self._close_capture(cap)
                    cap = None
                    with self.mu:
                        self.evidence.invalidate()
                    previous_frame = None
                    self.relay.off()
                if cap is None:
                    if time.monotonic() - last_open_attempt < 2:
                        self.stop.wait(0.1)
                        continue
                    last_open_attempt = time.monotonic()
                    self.preview = PreviewEncoder(fps=preview_fps(), flip=cc["flip"])
                    cap = CameraCapture(cc, mjpeg=os.getenv("LOCK_CAMERA_MJPEG") == "1",
                                        on_frame=self.preview.offer)
                    self.active_capture = cap
                    self.capture_config = dict(cc)
                cycle_started = time.monotonic()
                sample = cap.read()
                if sample is None:
                    self.metrics.reset("reconnecting")
                    self._close_capture(cap)
                    cap = None
                    self.relay.off()
                    with self.mu:
                        self.status = "Falha de captura: reconectando câmera"
                        self._enroll_hint("Reconectando a câmera. Aguarde.")
                        self.evidence.invalidate()
                    previous_frame = None
                    continue
                frame, captured = sample
                analysis_started = time.monotonic()
                if analysis_started - captured > .25:
                    self.visual.clear()
                    with self.mu:
                        self.evidence.invalidate()
                        self.status = "Quadro atrasado: acesso bloqueado"
                    self.relay.off()
                    continue
                if previous_frame is not None and np.array_equal(previous_frame, frame):
                    self.visual.clear()
                    with self.mu:
                        self.evidence.invalidate()
                        self.status = 'Quadro repetido: acesso bloqueado'
                        self._enroll_hint('Imagem repetida. Aguarde a câmera ou mova levemente o rosto.')
                    self.relay.off()
                    if analysis_started - last_unique > 2:
                        self._close_capture(cap)
                        cap = None
                        previous_frame = None
                        self.metrics.reset('reconnecting')
                    self.stop.wait(.05)
                    continue
                # Cada read() retorna um quadro independente. A prévia usa
                # sua própria fila e nunca fornece evidência de autorização.
                previous_frame = frame
                last_unique = analysis_started
                if cc["flip"]:
                    frame = cv2.flip(frame, 1)
                view = frame if frame.shape[:2] == (240, 320) else cv2.resize(frame, (320, 240))
                if cv2.mean(cv2.cvtColor(view, cv2.COLOR_BGR2GRAY))[0] < 30:
                    with self.mu:
                        self.evidence.invalidate()
                        self.status = 'Iluminação insuficiente'
                        self._enroll_hint('Iluminação insuficiente. Ilumine o rosto pela frente.')
                    self.visual.offer(frame, [], captured, self.snapshot())
                    self.relay.off()
                    self.stop.wait(frame_wait(cc["fps"], time.monotonic() - cycle_started))
                    continue
                detection_started = time.monotonic()
                _, faces = detector.detect(view)
                detection_ms = (time.monotonic() - detection_started) * 1000
                faces = [] if faces is None else faces
                now = captured
                identity_ms = None
                decision_ms = None
                with self.mu:
                    enrollment = self.enroll
                    enrolling = enrollment is not None
                if len(faces) != 1:
                    with self.mu:
                        if len(faces) == 0 and not enrolling:
                            self.evidence.empty(now)
                        else:
                            self.evidence.invalidate()
                        self.status = ("Procurando rostos" if len(faces) == 0
                                       else "Uma pessoa por vez")
                        self._enroll_hint("Posicione o rosto na câmera." if len(faces) == 0
                                          else "Somente uma pessoa na imagem.")
                else:
                    face = faces[0]
                    # Não identificar rostos pequenos: baixa qualidade eleva falso positivo.
                    min_width = max(40, 80 * 320 / frame.shape[1]) if enrolling else 80
                    min_height = max(40, 80 * 240 / frame.shape[0]) if enrolling else 80
                    if face[2] < min_width or face[3] < min_height:
                        with self.mu:
                            self.evidence.reject(now)
                            self.status = "Aproxime o rosto da câmera"
                            self._enroll_hint("Aproxime o rosto, mantendo-o inteiro na imagem.")
                    else:
                        scale_x, scale_y = frame.shape[1] / 320, frame.shape[0] / 240
                        evidence_face = face.copy()
                        evidence_face[[0, 2, 4, 6, 8, 10, 12]] *= scale_x
                        evidence_face[[1, 3, 5, 7, 9, 11, 13]] *= scale_y
                        if enrolling:
                            with self.mu:
                                self.evidence.invalidate()
                                due = self.enroll is enrollment and now >= enrollment["next"]
                            if due:
                                identity_started = time.monotonic()
                                aligned = recognizer.alignCrop(view, face)
                                vector = normalized(recognizer.feature(aligned))
                                identity_ms = (time.monotonic() - identity_started) * 1000
                                try:
                                    prediction = self.antispoof.analyze(frame, evidence_face)
                                except Exception:
                                    LOG.exception("Falha na vivacidade do cadastro")
                                    prediction = dict(state="error", reason="Falha na análise. Tente novamente.")
                                with self.mu:
                                    if self.enroll is enrollment:
                                        if prediction.get("state") == "live":
                                            self._do_enroll(vector, time.monotonic(), settings["access"]["min_score"])
                                        else:
                                            self.enroll["next"] = now + .35
                                            self._enroll_hint(prediction.get("reason") or
                                                              "Centralize o rosto e ajuste a iluminação.")
                        else:
                            with inference.prepare(self.antispoof, frame, evidence_face) as liveness:
                                identity_started = time.monotonic()
                                aligned = recognizer.alignCrop(view, face)
                                vector = normalized(recognizer.feature(aligned))
                                identity_ms = (time.monotonic() - identity_started) * 1000
                                decision_started = time.monotonic()
                                self._recognize(vector, now, settings["access"], frame,
                                                evidence_face, liveness=liveness)
                                decision_ms = (time.monotonic() - decision_started) * 1000
                analysis_finished = time.monotonic()
                self.visual.offer(frame, faces, captured, self.snapshot())
                self.metrics.record(analysis_finished, (analysis_finished - analysis_started) * 1000,
                                    detection_ms=detection_ms, identity_ms=identity_ms,
                                    decision_ms=decision_ms,
                                    capture_age_ms=(analysis_started - captured) * 1000,
                                    dropped_frames=cap.mailbox.dropped)
                self.stop.wait(frame_wait(cc["fps"], time.monotonic() - cycle_started))
        except Exception:
            self.metrics.reset("error")
            LOG.exception("Falha no processador facial; saída deve permanecer fechada")
            with self.mu:
                self.status = "Falha interna: acesso bloqueado"
                if self.enroll:
                    self._finish_enroll("error", "Falha na câmera. Reinicie o sistema e tente novamente.")
        finally:
            with self.mu:
                self.evidence.invalidate()
            if self.stop.is_set():
                self.metrics.reset("stopped")
            try:
                self._close_capture(cap)
            finally:
                try:
                    self.relay.close()
                finally:
                    inference.close()

    def _do_enroll(self, vector, now, threshold):
        with self.mu:
            req = self.enroll
            if not req:
                return
            if now >= req["deadline"]:
                self._enroll_timeout(now)
                return
            if now < req["next"]:
                return
            for _, _, known in self.all_templates:
                if float(np.dot(vector, known)) >= threshold:
                    self._finish_enroll("error", "Rosto já pertence a outra pessoa cadastrada")
                    self.status = self.enroll_result
                    return
            if req["samples"] and float(np.dot(vector, req["samples"][0])) < .46:
                self._finish_enroll("error", "Cadastro interrompido: identidade inconsistente")
                self.status = self.enroll_result
                return
            req["samples"].append(vector)
            req["next"] = now + 0.6
            self.status = f"Cadastrando: amostra {len(req['samples'])}/{ENROLL_SAMPLES}"
            self._enroll_hint("Amostra aceita. Mova levemente o rosto, sem sair do enquadramento.")
            if len(req["samples"]) == ENROLL_SAMPLES:
                try:
                    mean = normalized(np.mean(req["samples"], axis=0))
                    self.store.add_person(req["name"], mean)
                    self._finish_enroll("success", "Cadastro concluído: " + req["name"])
                    self.status = self.enroll_result
                    self.refresh()
                except (ValueError, sqlite3.IntegrityError) as exc:
                    self._finish_enroll("error", "Falha no cadastro: " + str(exc))

    def _recognize(self, vector, now, access, frame=None, face=None, *, liveness=None):
        with self.mu:
            # Contiguous matrix avoids one Python/NumPy dispatch per profile.
            # Keep stable ambiguity rejection, including equal scores.
            scores = self.template_matrix @ vector
            best = int(np.argmax(scores)) if scores.size else None
            if best is None or scores[best] < access["min_score"] or (
                scores.size > 1 and float(scores[best] - np.partition(scores, -2)[-2]) < 0.06
            ):
                self.evidence.reject(now)
                self.status = "Rosto não autorizado"
                return
            ident, name, _ = self.templates[best]
            if frame is None or face is None or self.antispoof is None:
                self.evidence.reject(now)
                self.status = "Vivacidade indisponível: acesso bloqueado"
                return
            generation = getattr(self.relay, "generation", None)
            if generation != self._relay_generation:
                self.evidence.invalidate()
                self._relay_generation = generation
                self.status = "Arduino alterado: validando novamente"
                return
            ready = (not getattr(self.relay, "faulted", False)
                     and self.enroll is None and not self.stop.is_set()
                     and not self.restart.is_set())
            state = self.evidence.evaluate(ident, frame, face, now, access,
                                           self.antispoof if liveness is None else liveness, ready)
            self.status = state.value
            if state == State.GRANT:
                # Serializa a decisão final com alterações de autorização do SQLite.
                with self.store.lock:
                    if (not self._grant_still_valid(generation)
                            or self.store.settings()["access"] != access
                            or not self.store.is_enabled(ident)):
                        self.evidence.invalidate()
                        self.status = "Permissão ou configuração alterada"
                        return
                    if self.relay.mode == "arduino-physical" and not .5 <= access["pulse_seconds"] <= 2:
                        self.status = "Duração física inválida: acesso bloqueado"
                        return
                    physical = self.relay.mode == "arduino-physical"
                    try:
                        if self.relay.mode == "arduino-physical":
                            self.relay.pulse(access["pulse_seconds"], deadline=now + .75,
                                             expected_generation=generation,
                                             permit=lambda: self._grant_still_valid(generation))
                        else:
                            self.relay.pulse(access["pulse_seconds"])
                    except ArduinoRelayError:
                        LOG.exception("Comando físico sem confirmação")
                        self.store.audit("access_actuation_failed", ident)
                        self.evidence.invalidate()
                        self.status = "Falha no Arduino: liberação não confirmada"
                        return
                    self.store.audit(
                        "access_granted" if physical else "access_simulated", ident)
                if self.relay.mode == "arduino":
                    submit_simulated_probe(self.store, enabled=True)
                elif self.relay.mode == "mock" and self.store.operation_mode() is None:
                    submit_simulated_probe(self.store)
                self.status = ("Identidade autorizada (simulação): " if not physical
                               else "Acesso permitido: ") + name
    def shutdown(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=5)
        self.relay.close()
