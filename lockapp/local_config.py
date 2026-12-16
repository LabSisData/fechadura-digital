"""Private, non-executable local configuration and per-data-dir instance lock."""
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import stat

ALLOWED = {
    "LOCK_RELAY_MODE", "LOCK_SERIAL_PORT", "LOCK_SERIAL_PROTOCOL", "LOCK_SERIAL_KEY_FILE",
    "LOCK_SERIAL_AUTORECONNECT", "LOCK_LEGACY_BENCH", "LOCK_BENCH",
    "LOCK_PHYSICAL_VALIDATED", "LOCK_CV_THREADS", "LOCK_PARALLEL_INFERENCE", "LOCK_CAMERA_MJPEG", "LOCK_PREVIEW_FPS",
    "LOCK_SERIAL_DIAGNOSTIC_PORT", "LOCK_SERIAL_BENCH", "LOCK_DATA_DIR", "LOCK_MODELS_DIR",
    "LOCK_METRICS_FILE", "LOCK_CAMERA_DEVICE", "LOCK_GUI_RENDERER",
}


def load_local_config(path=None):
    if path is None:
        path = Path.home() / ".config/fechadura-digital/operation.env"
    path = Path(path)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return
    with os.fdopen(fd, encoding="utf-8") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
            raise ValueError("Configuração local deve ser arquivo privado (0600)")
        if info.st_size > 8192:
            raise ValueError("Configuração local muito grande")
        for line in file:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, sep, value = line.partition("=")
            if not sep or key not in ALLOWED or not value or any(ord(c)<32 for c in value):
                raise ValueError("Linha inválida na configuração local")
            os.environ.setdefault(key, value)


@contextmanager
def instance_lock(folder):
    folder = Path(folder).expanduser().resolve()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(folder / "service.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("Outro processo já usa este diretório de dados") from exc
        yield
