"""Ensaio integralmente offline: nenhum dispositivo, GPIO ou porta USB é aberto.

Execute na raiz do repositório: python -m scripts.ensaio_integracao_segura
Não comprova comunicação elétrica nem autoriza uso da fechadura real.
"""
import json

from lockapp.serial_relay import SerialRelay, SerialRelayError, VirtualTransport
from scripts.diagnostico_serial import check


class ArduinoVirtual:
    """Duplo de teste em memória; aceita somente o protocolo diagnóstico."""

    def __init__(self, reply):
        self.reply = reply
        self.writes = []
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True

    def reset_input_buffer(self):
        pass

    def write(self, data):
        if data != b"TESTE\n":
            raise AssertionError("Comando inesperado no ensaio offline")
        self.writes.append(data)

    def readline(self):
        return self.reply


def run_case(reply, missing_confirmation=False):
    """Exercita o protocolo existente e o controlador virtual, sem I/O físico."""
    now = [10.0]
    clock = lambda: now[0]
    arduino = ArduinoVirtual(reply)
    transport = VirtualTransport(clock)
    with_error = False
    relay = SerialRelay(transport=transport, clock=clock)
    communication = False
    virtual_started = False
    try:
        communication = check("offline", lambda *a, **k: arduino, lambda _: None)
        if communication:
            if missing_confirmation:
                transport.request_pulse = lambda seconds: False
            try:
                relay.pulse(0.5)
                virtual_started = relay.until > clock()
            except SerialRelayError:
                with_error = True
            now[0] += 1
            relay.tick()
        inactive = relay.until == 0 and transport.until == 0
        retry_blocked = False
        if relay.faulted:
            try:
                relay.pulse(0.5)
            except SerialRelayError:
                retry_blocked = True
        return {
            "diagnostico_simulado_ok": communication,
            "pulso_virtual": virtual_started,
            "inativo_ao_final": inactive,
            "falha_virtual": with_error,
            "nova_tentativa_bloqueada": retry_blocked,
            "somente_comando_diagnostico": arduino.writes == [b"TESTE\n"],
            "serial_virtual_encerrada": arduino.closed,
        }
    finally:
        relay.close()


def main():
    cases = {
        "resposta_ok": run_case(b"OK\r\n"),
        "sem_resposta": run_case(b""),
        "resposta_invalida": run_case(b"ERRO"),
        "sem_confirmacao_virtual": run_case(b"OK\n", missing_confirmation=True),
    }
    common = all(c["inativo_ao_final"] and c["somente_comando_diagnostico"]
                 and c["serial_virtual_encerrada"] for c in cases.values())
    ok = cases["resposta_ok"]
    fault = cases["sem_confirmacao_virtual"]
    passed = (common and ok["diagnostico_simulado_ok"] and ok["pulso_virtual"]
              and not ok["falha_virtual"]
              and all(not cases[name]["diagnostico_simulado_ok"]
                      and not cases[name]["pulso_virtual"]
                      for name in ("sem_resposta", "resposta_invalida"))
              and fault["diagnostico_simulado_ok"] and fault["falha_virtual"]
              and not fault["pulso_virtual"] and fault["nova_tentativa_bloqueada"])
    print(json.dumps({"modo": "OFFLINE - SEM HARDWARE", "aprovado": passed,
                      "casos": cases}, ensure_ascii=False, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
