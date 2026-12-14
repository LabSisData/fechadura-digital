"""Controlador de integração para ensaios com transporte virtual.

O transporte de atuação física deve ser fornecido e homologado separadamente
pelo responsável técnico. Este módulo não abre uma porta serial nem aciona GPIO.
"""
import math
import threading
import time


class SerialRelayError(RuntimeError):
    pass


class VirtualTransport:
    """Modelo local, sem comunicação com dispositivos físicos."""
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.until = 0.0
        self.closed = False

    def identify(self):
        if self.closed:
            raise OSError("Transporte encerrado")
        return "LOCK_V1_VIRTUAL"

    def request_pulse(self, seconds):
        if self.closed or self.clock() < self.until:
            return False
        self.until = self.clock() + seconds
        return True

    def off(self):
        self.until = 0.0

    def close(self):
        self.off()
        self.closed = True


class SerialRelay:
    """Contrato simulado de confirmação, limite temporal e falha persistente."""
    mode = "arduino-virtual"

    def __init__(self, transport=None, clock=time.monotonic):
        self.clock = clock
        self.transport = transport if transport is not None else VirtualTransport(clock)
        self.lock = threading.RLock()
        self.until = 0.0
        self.faulted = False
        self.closed = False
        try:
            if self.transport.identify() != "LOCK_V1_VIRTUAL":
                raise SerialRelayError("Identificação virtual inválida")
        except Exception:
            self.transport.close()
            raise

    def pulse(self, seconds):
        with self.lock:
            if self.closed or self.faulted:
                raise SerialRelayError("Controlador indisponível")
            if not math.isfinite(seconds) or not 0.5 <= seconds <= 2:
                raise SerialRelayError("Duração fora dos limites de ensaio")
            if self.clock() < self.until:
                raise SerialRelayError("Pulso virtual em andamento")
            try:
                if self.transport.request_pulse(seconds) is not True:
                    raise SerialRelayError("Confirmação virtual ausente")
                self.until = self.clock() + seconds
            except Exception as exc:
                self.faulted = True
                self.off()
                raise SerialRelayError("Falha no ensaio; sem nova tentativa automática") from exc

    def tick(self):
        with self.lock:
            if self.until and self.clock() >= self.until:
                self.off()

    def off(self):
        with self.lock:
            self.until = 0.0
            if self.closed:
                return
            try:
                self.transport.off()
            except Exception:
                self.faulted = True

    def close(self):
        with self.lock:
            if not self.closed:
                self.off()
                self.closed = True
                self.transport.close()
