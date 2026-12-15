"""Authenticated, one-use USB challenge protocol for the V2 Uno firmware."""
import hashlib
import hmac
import math
import os
import re
import secrets
import stat
import time

from .arduino_relay import ArduinoRelay, ArduinoRelayError


def read_key(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
            raise ValueError("Chave serial deve ser arquivo regular privado (0600)")
        key = stream.read(33)
    if len(key) != 32:
        raise ValueError("Chave serial deve conter 32 bytes")
    return key


def tag(key, message):
    return hmac.new(key, message.encode("ascii"), hashlib.sha256).hexdigest()[:32]


class SecureArduinoRelay(ArduinoRelay):
    serial_timeout = 3.5

    def __init__(self, port, key, **kwargs):
        if len(key) != 32:
            raise ValueError("Chave inválida")
        self.key = key
        self.door_state = "UNKNOWN"
        self.last_challenge = None
        super().__init__(port, **kwargs)

    def _wire(self, message):
        payload = (message + "\n").encode("ascii")
        if self.serial.write(payload) != len(payload):
            raise ArduinoRelayError("Escrita incompleta")
        raw = self.serial.read_until(b"\n", size=160)
        if not raw.endswith(b"\n"):
            raise ArduinoRelayError("Resposta incompleta")
        line = raw.decode("ascii").rstrip("\r\n")
        body, mac = line.rsplit("|", 1)
        if not hmac.compare_digest(tag(self.key, body), mac):
            raise ArduinoRelayError("Autenticação serial inválida")
        return body

    def _challenge(self):
        nonce = secrets.token_hex(16)
        body = self._wire("HELLO|" + nonce)
        fields = body.split("|")
        if len(fields) != 5 or fields[0] != "C" or fields[3] != nonce:
            raise ArduinoRelayError("Desafio inválido")
        _, boot, seq, _, door = fields
        if not all(re.fullmatch(r"[1-9][0-9]{0,9}", x) and int(x) <= 4294967295 for x in (boot, seq)):
            raise ArduinoRelayError("Contador inválido")
        pair = int(boot), int(seq)
        if self.last_challenge is not None and pair <= self.last_challenge:
            raise ArduinoRelayError("Contador reutilizado ou regressivo")
        self.last_challenge = pair
        self.door_state = door if door in ("OPEN", "CLOSED", "UNKNOWN") else "UNKNOWN"
        return "|".join(fields[1:4])

    def _exchange(self, command, expected, deadline=None, permit=None):
        try:
            context = self._challenge()
            if command != "PING":
                if deadline is not None and time.monotonic() > deadline:
                    # Do not send an expired authorization, even after challenge negotiation.
                    raise ArduinoRelayError("Autorização expirada")
                if permit is not None and not permit():
                    raise ArduinoRelayError("Autorização cancelada durante a negociação")
                action = "OFF|0" if command == "OFF" else command.replace(" ", "|")
                body = "Q|" + context + "|" + action
                reply = self._wire(body + "|" + tag(self.key, body))
                if reply != "A|" + context + "|" + action + "|OK":
                    raise ArduinoRelayError("Confirmação serial incorreta")
            self.last_ok = time.monotonic()
        except Exception as exc:
            self.door_state = "UNKNOWN"
            if not self.faulted:
                self.generation += 1
            self.faulted = True
            raise ArduinoRelayError("Protocolo V2 sem confirmação; sem repetição") from exc

    def _pulse_command(self, seconds, deadline, permit):
        if not math.isfinite(seconds) or not .5 <= seconds <= 2:
            raise ArduinoRelayError("Pulso físico deve estar entre 0,5 e 2 segundos")
        self._exchange("PULSE " + str(round(seconds * 1000)), "OK", deadline, permit)

    def health(self):
        return {**super().health(), "door_state": self.door_state if not self.faulted and not self.closed else "UNKNOWN",
                "serial_protocol": "V2"}
