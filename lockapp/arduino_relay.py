"""Transporte USB exclusivo para o firmware fechadura_digital.ino."""
import logging
import threading
import time

LOG = logging.getLogger(__name__)


class ArduinoRelayError(RuntimeError):
    pass


class ArduinoRelay:
    mode = "arduino-physical"
    serial_timeout = 1.5

    def __init__(self, port, serial_factory=None, sleep=time.sleep, auto_reconnect=False):
        self.lock = threading.RLock()
        self.request = None
        self.until = 0.0
        self.faulted = False
        self.closed = False
        self.last_ok = None
        self.generation = 0
        self.auto_reconnect = auto_reconnect
        self.monitor_stop = threading.Event()
        self.monitor = None
        if not port.startswith(("/dev/ttyUSB", "/dev/ttyACM", "/dev/serial/by-id/")):
            raise ArduinoRelayError("Porta USB serial inválida")
        if serial_factory is None:
            from serial import Serial
            serial_factory = Serial
        self.port = port
        self.serial_factory = serial_factory
        self.sleep = sleep
        self.serial = None
        self._connect()

    def _connect(self):
        self.serial = self.serial_factory(self.port, baudrate=9600, timeout=self.serial_timeout,
                                          write_timeout=1, exclusive=True)
        try:
            # Arduino Uno pode reiniciar quando a porta USB é aberta.
            self.sleep(2.5)
            self.serial.reset_input_buffer()
            self._exchange("PING", "LOCK_V1")
            self._exchange("OFF", "OFF_OK")
        except Exception:
            self.serial.close()
            self.serial = None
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
            if not self.faulted:
                self.generation += 1
            self.faulted = True
            raise ArduinoRelayError("Falha Arduino; sem repetição automática") from exc

    def pulse(self, seconds, deadline=None, expected_generation=None, permit=None):
        # Não espera por um heartbeat: uma autorização atrasada não é reutilizada.
        if not self.lock.acquire(blocking=False):
            raise ArduinoRelayError("Arduino ocupado")
        try:
            if self.closed or self.faulted:
                raise ArduinoRelayError("Arduino indisponível; reinicialização necessária")
            if expected_generation is not None and expected_generation != self.generation:
                raise ArduinoRelayError("Autorização anterior à reconexão")
            if deadline is not None and time.monotonic() > deadline:
                raise ArduinoRelayError("Autorização expirada")
            if permit is not None and not permit():
                raise ArduinoRelayError("Autorização cancelada")
            self._pulse_command(seconds, deadline, permit)
        finally:
            self.lock.release()

    def _pulse_command(self, seconds, deadline, permit):
        self._exchange("PULSE 500", "PULSE_OK")

    def start_monitor(self):
        if self.monitor is not None:
            return
        self.monitor = threading.Thread(target=self._monitor, name="arduino-health", daemon=True)
        self.monitor.start()

    def _monitor(self):
        while not self.monitor_stop.wait(5):
            self.check_health()

    def check_health(self):
        if not self.lock.acquire(blocking=False):
            return
        try:
            if self.closed:
                return
            if self.faulted:
                if self.auto_reconnect:
                    self._reconnect()
                return
            if self.last_ok is None or time.monotonic() - self.last_ok >= 5:
                self._exchange("PING", "LOCK_V1")
        except ArduinoRelayError:
            LOG.error("Arduino desconectado ou sem resposta; acionamento bloqueado")
        finally:
            self.lock.release()

    def _reconnect(self):
        # Called only by the monitor under the serial lock. Never resend a pulse.
        try:
            if self.serial is not None:
                self.serial.close()
                self.serial = None
            self._connect()
        except Exception:
            LOG.warning("Arduino ainda indisponível; nova sondagem no próximo intervalo")
            return
        self.generation += 1
        self.faulted = False
        LOG.info("Arduino reconectado; nova autorização facial será exigida")

    def health(self):
        return {"arduino_state": "closed" if self.closed else ("fault" if self.faulted else "connected"),
                "arduino_generation": self.generation, "serial_protocol": "V1 (bancada)", "door_state": "UNKNOWN"}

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
                if not self.faulted and self.serial is not None:
                    self._exchange("OFF", "OFF_OK")
            except ArduinoRelayError:
                LOG.warning("Não foi possível confirmar OFF no encerramento")
            finally:
                if self.serial is not None:
                    self.serial.close()
                    self.serial = None
