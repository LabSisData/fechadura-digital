"""Diagnóstico USB serial de bancada, sem comandos de acionamento."""
import argparse
import sys
import time


def candidates(ports):
    """Lista possíveis adaptadores USB; não presume a identidade do dispositivo."""
    return sorted({p.device for p in ports
                   if p.device.startswith(("/dev/ttyUSB", "/dev/ttyACM"))
                   and p.vid is not None})


def probe(port, serial_factory, sleeper=time.sleep, attempts=2):
    """Envia exclusivamente TESTE; retorna True apenas com resposta completa OK."""
    for _ in range(attempts):
        try:
            with serial_factory(port, baudrate=9600, timeout=3,
                                write_timeout=1, exclusive=True) as device:
                sleeper(3)  # A abertura USB pode reiniciar o Uno.
                device.reset_input_buffer()
                device.write(b"TESTE\n")
                if device.read_until(b"\n", size=64) in (b"OK\n", b"OK\r\n"):
                    return True
        except OSError:
            # Reabre a porta em uma nova tentativa limitada.
            continue
    return False


def main(argv=None):
    parser = argparse.ArgumentParser(description="Diagnóstico serial Arduino (bancada)")
    parser.add_argument("--port", help="Porta USB confirmada; omita para listar candidatos")
    args = parser.parse_args(argv)
    try:
        import serial
        from serial.tools import list_ports
    except ImportError:
        print("Instale pyserial no ambiente de execução.", file=sys.stderr)
        return 2
    if not args.port:
        ports = candidates(list_ports.comports())
        print("\n".join(ports) if ports else "Nenhuma porta USB serial encontrada.")
        print("Confirme o dispositivo antes de executar o teste com --port.")
        return 0 if ports else 1
    if not args.port.startswith(("/dev/ttyUSB", "/dev/ttyACM", "/dev/serial/by-id/")):
        parser.error("Informe uma porta USB serial Linux.")
    if probe(args.port, serial.Serial):
        print("Resposta: OK (comunicação serial confirmada; sem acionamento).")
        return 0
    print("Sem resposta OK. Verifique cabo, porta, permissões e firmware.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
