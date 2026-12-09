"""Diagnóstico de comunicação somente; não controla saídas."""
import time
from threading import Lock

import serial

PORT = "/dev/ttyUSB0"
_LOCK = Lock()


def test_arduino_connection():
    """Envia exclusivamente TESTE ao firmware de diagnóstico."""
    if not _LOCK.acquire(blocking=False):
        return False, "Já existe um diagnóstico em andamento."
    try:
        with serial.Serial(PORT, 9600, timeout=3, write_timeout=1, exclusive=True) as device:
            time.sleep(2)
            device.reset_input_buffer()
            device.write(b"TESTE\n")
            answer = device.read_until(b"\n", size=32)
        if answer.strip() == b"OK":
            return True, "Arduino respondeu OK. Comunicação serial funcionando."
        if not answer:
            return False, "Arduino não respondeu. Confira o firmware de diagnóstico e o cabo."
        return False, "Resposta inesperada. Confira o firmware de diagnóstico."
    except (serial.SerialException, OSError):
        return False, "Não foi possível comunicar com o Arduino. Confira a porta, permissões e se outro programa está usando a serial."
    finally:
        _LOCK.release()
