"""Diagnóstico de bancada exclusivamente TESTE/OK, sem atuação física."""
import logging
import os
import threading

from scripts.diagnostico_serial import check

LOG = logging.getLogger(__name__)
SERIAL_TEST_LOCK = threading.Lock()


def submit_simulated_probe(store, enabled=False):
    """Opcional; não bloqueia captura nem decide autorização."""
    if not enabled and os.getenv("LOCK_SERIAL_BENCH") != "1":
        return
    port = os.getenv("LOCK_SERIAL_DIAGNOSTIC_PORT", "")
    if not port.startswith(("/dev/ttyUSB", "/dev/ttyACM", "/dev/serial/by-id/")):
        LOG.warning("Diagnóstico serial: porta não configurada.")
        return
    if not SERIAL_TEST_LOCK.acquire(blocking=False):
        LOG.info("Diagnóstico serial: teste anterior ainda em andamento.")
        return

    def run():
        try:
            try:
                import serial
                ok = check(port, serial.Serial)
            except (ImportError, OSError):
                ok = False
            store.audit("serial_simulation_ok" if ok else "serial_simulation_failed")
            LOG.info("Diagnóstico serial após simulação: %s", "OK" if ok else "falha")
        except Exception:
            LOG.exception("Falha no registro do diagnóstico serial")
        finally:
            SERIAL_TEST_LOCK.release()

    try:
        threading.Thread(target=run, name="serial-bench", daemon=True).start()
    except Exception:
        SERIAL_TEST_LOCK.release()
        LOG.exception("Não foi possível iniciar diagnóstico serial")
