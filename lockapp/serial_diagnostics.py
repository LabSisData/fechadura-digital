"""Comunicação serial e teste isolado de bancada, sem controle de acesso."""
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


def test_bench_relay():
    """Teste manual de bancada com firmware dedicado e pulso fixo."""
    if not _LOCK.acquire(blocking=False):
        return False, "Já existe um diagnóstico em andamento."
    try:
        with serial.Serial(PORT, 9600, timeout=3, write_timeout=1, exclusive=True) as device:
            time.sleep(2)
            device.reset_input_buffer()
            device.write(b"BANCADA?\n")
            if device.read_until(b"\n", size=32).strip() != b"BANCADA_V1":
                return False, "Firmware de bancada não identificado. Nenhum pulso solicitado."
            device.write(b"PULSO_BANCADA\n")
            if device.read_until(b"\n", size=32).strip() == b"PULSO_OK":
                return True, "Arduino confirmou o fim do pulso de bancada. Confira o clique e o LED do módulo."
            return False, "Pulso sem confirmação. Desconecte a alimentação e verifique a bancada."
    except (serial.SerialException, OSError):
        return False, "Falha serial. Estado físico não confirmado; verifique a bancada."
    finally:
        _LOCK.release()
