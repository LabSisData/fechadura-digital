"""Diagnóstico serial de bancada. Não envia comandos de acionamento."""
import argparse
import time


def check(port, serial_factory, sleep=time.sleep):
    """Confirma exclusivamente o protocolo TESTE/OK."""
    with serial_factory(port, 9600, timeout=3, write_timeout=3) as device:
        sleep(3)
        device.reset_input_buffer()
        device.write(b"TESTE\n")
        return device.readline().strip() == b"OK"


def candidates(ports):
    return sorted({p.device for p in ports if p.device.startswith(
        ("/dev/ttyACM", "/dev/ttyUSB"))})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", help="Porta serial USB autorizada")
    parser.add_argument("--attempts", type=int, choices=range(1, 6), default=3)
    args = parser.parse_args()
    try:
        import serial
        from serial.tools import list_ports
    except ImportError:
        print("Dependência ausente: pyserial")
        return 2
    for attempt in range(args.attempts):
        ports = [args.port] if args.port else candidates(list_ports.comports())
        if len(ports) == 1:
            try:
                if check(ports[0], serial.Serial):
                    print(f"{ports[0]}: comunicação confirmada (OK)")
                    return 0
                print("Resposta inesperada ou ausente")
            except (OSError, serial.SerialException) as exc:
                print(f"Comunicação indisponível: {exc}")
        else:
            print("Nenhuma porta ou múltiplas portas; informe --port se necessário.")
        if attempt + 1 < args.attempts:
            time.sleep(2)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
