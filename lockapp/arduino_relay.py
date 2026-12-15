"""Transporte USB exclusivo para o firmware fechadura_digital.ino."""
import logging
import threading
import time

LOG = logging.getLogger(__name__)


class ArduinoRelayError(RuntimeError):
    pass


class ArduinoRelay:
    mode = "arduino-physical"

    def __init__(self, port, serial_factory=None, sleep=time.sleep):
        self.lock = threading.RLock()
        self.request = None
        self.until = 0.0
        self.faulted = False
        self.closed = False
        self.last_ok = None
        self.monitor_stop = threading.Event()
        self.monitor = None
        if not port.startswith(("/dev/ttyUSB", "/dev/ttyACM", "/dev/serial/by-id/")):
            raise ArduinoRelayError("Porta USB serial inválida")
        if serial_factory is None:
            from serial import Serial
            serial_factory = Serial
        self.serial = serial_factory(port, baudrate=9600, timeout=1.5,
                                     write_timeout=1, exclusive=True)
        try:
            # Arduino Uno pode reiniciar quando a porta USB é aberta.
            sleep(2.5)
            self.serial.reset_input_buffer()
            self._exchange("PING", "LOCK_V1")
            self._exchange("OFF", "OFF_OK")
        except Exception:
            self.serial.close()
            raise

    def _exchange(self, command, expected):
        try:
            payload = (command + "\n").encode("ascii")
            if self.serial.write(payload) != len(payload):
                raise ArduinoRelayError("Escrita serial incompleta")
            reply = self.serial.read_until(b"\n", size=64)
            if reply not in ((expected + "\n").encode(), (expected + "\r\n").encode()):
                raise ArduinoRelayError("Resposta serial ausente ou inesperada")
            self.last_ok = time.monotonic()
        except Exception as exc:
            self.faulted = True
            raise ArduinoRelayError("Falha Arduino; sem repetição automática") from exc

    def pulse(self, seconds, deadline=None):
        # Não espera por um heartbeat: uma autorização atrasada não é reutilizada.
        if not self.lock.acquire(blocking=False):
            raise ArduinoRelayError("Arduino ocupado")
        try:
            if self.closed or self.faulted:
                raise ArduinoRelayError("Arduino indisponível; reinicialização necessária")
            if deadline is not None and time.monotonic() > deadline:
                raise ArduinoRelayError("Autorização expirada")
            self._exchange("PULSE 500", "PULSE_OK")
        finally:
            self.lock.release()

    def start_monitor(self):
        if self.monitor is not None:
            return
        self.monitor = threading.Thread(target=self._monitor, name="arduino-health", daemon=True)
        self.monitor.start()

    def _monitor(self):
        while not self.monitor_stop.wait(5):
            if not self.lock.acquire(blocking=False):
                continue
            try:
                if self.closed or self.faulted:
                    return
                if self.last_ok is not None and time.monotonic() - self.last_ok < 5:
                    continue
                self._exchange("PING", "LOCK_V1")
            except ArduinoRelayError:
                LOG.error("Arduino desconectado ou sem resposta; acionamento bloqueado")
                return
            finally:
                self.lock.release()

    def health(self):
        return {"arduino_state": "closed" if self.closed else ("fault" if self.faulted else "connected")}

    def tick(self):
        # A temporização e o desligamento pertencem ao microcontrolador.
        pass

    def off(self):
        # pulse() é síncrono: ao retornar, o relé já foi desativado.
        # Em falha, o temporizador do firmware permanece independente.
        pass

    def close(self):
        self.monitor_stop.set()
        with self.lock:
            if self.closed:
                return
            self.closed = True
            try:
                if not self.faulted:
                    self._exchange("OFF", "OFF_OK")
            except ArduinoRelayError:
                LOG.warning("Não foi possível confirmar OFF no encerramento")
            finally:
                self.serial.close()
