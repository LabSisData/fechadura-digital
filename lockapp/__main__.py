"""Operação e administração local pelo terminal, sem servidor HTTP."""
import argparse
import getpass
import logging
import os
from pathlib import Path
import sys
import time
from .local_config import load_local_config, instance_lock

from .core import Relay, Store, Vision, diagnostic_port_valid
from .arduino_relay import ArduinoRelay
from .serial_v2 import SecureArduinoRelay, read_key
from .terminal import admin, panel, request, serve_terminal, show, watch
from .diagnostics import SystemMetrics
from .telemetry import MetricsRecorder


def main():
    load_local_config()
    parser = argparse.ArgumentParser(description="Fechadura Digital (Orange Pi 3 LTS)")
    parser.add_argument("--data-dir", default=os.getenv(
        "LOCK_DATA_DIR", str(Path.home() / ".local/share/fechadura-digital")))
    parser.add_argument("--models-dir", default=os.getenv(
        "LOCK_MODELS_DIR", str(Path(__file__).resolve().parent.parent / "models")))
    parser.add_argument("--watch", action="store_true", help="Acompanhar estado continuamente")
    parser.add_argument("--windowed", action="store_true", help="Abrir interface em janela")
    parser.add_argument("command", choices=["setup", "run", "gui", "admin", "painel", "status", "relay-test"])
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.command == 'gui':
        from .gui import main as gui_main
        gui_main(args.data_dir, fullscreen=not args.windowed)
        return
    if args.command == 'admin':
        admin(args.data_dir)
        return
    if args.command == 'painel':
        panel(args.data_dir)
        return
    if args.command == 'status':
        if args.watch:
            watch(args.data_dir)
        else:
            show(request(args.data_dir, 'status'))
        return
    with instance_lock(args.data_dir):
        run(args, parser)


def run(args, parser):
    store = Store(args.data_dir)

    if args.command == "setup":
        first = getpass.getpass("Defina a senha de administrador (mínimo 12 caracteres): ")
        second = getpass.getpass("Repita a senha: ")
        if first != second:
            parser.error("Senhas diferentes")
        try:
            store.set_password(first)
        except ValueError as exc:
            parser.error(str(exc))
        print("Senha configurada no banco local. Não há senha padrão.")
        return

    mode = os.getenv("LOCK_RELAY_MODE", "mock")
    if args.command == "run":
        mode = store.resolve_operation_mode(mode, os.getenv("LOCK_SERIAL_DIAGNOSTIC_PORT", ""))
    if args.command == "relay-test" and (mode != "arduino-physical" or os.getenv("LOCK_BENCH") != "1"):
        parser.error("Teste de relé somente em bancada isolada (LOCK_BENCH=1)")
    if args.command == "run" and not store.has_password:
        parser.error("Cadastre primeiro uma senha: python -m lockapp setup")

    if mode == "arduino" and not os.getenv("LOCK_SERIAL_DIAGNOSTIC_PORT", "").startswith(
            ("/dev/ttyUSB", "/dev/ttyACM", "/dev/serial/by-id/")):
        parser.error("Modo Arduino simulado exige porta de diagnóstico explícita.")

    if mode == "arduino-physical":
        port = os.getenv("LOCK_SERIAL_PORT", "")
        bench = os.getenv("LOCK_BENCH") == "1"
        if not (bench or os.getenv("LOCK_PHYSICAL_VALIDATED") == "yes") or not diagnostic_port_valid(port):
            parser.error("Arduino exige bancada isolada ou aprovação técnica e LOCK_SERIAL_PORT explícita.")
        options = {"auto_reconnect": os.getenv("LOCK_SERIAL_AUTORECONNECT") == "1"}
        protocol = os.getenv("LOCK_SERIAL_PROTOCOL", "v2")
        if protocol == "v2":
            key_path = os.getenv("LOCK_SERIAL_KEY_FILE", str(store.folder / "serial_v2.key"))
            relay = SecureArduinoRelay(port, read_key(key_path), **options)
        elif protocol == "v1" and bench and os.getenv("LOCK_LEGACY_BENCH") == "1":
            logging.warning("V1 sem autenticação: apenas bancada isolada")
            relay = ArduinoRelay(port, **options)
        else:
            parser.error("Use V2 autenticado; V1 apenas em bancada isolada explícita.")
        relay.start_monitor()
    else:
        relay = Relay(mode)
    if args.command == "relay-test":
        try:
            print("Pulso de 0,5 segundo no relé configurado.")
            relay.pulse(0.5)
            time.sleep(0.5)
            relay.tick()
        finally:
            relay.close()
        return

    vision = Vision(store, relay, args.models_dir)
    recorder = None
    try:
        vision.start()
        metrics_path = os.getenv("LOCK_METRICS_FILE")
        if metrics_path:
            metrics = SystemMetrics()
            recorder = MetricsRecorder(metrics_path, lambda: {
                **metrics.snapshot(), **vision.metrics.snapshot(), **vision.preview_metrics(),
                **getattr(relay, "health", lambda: {"arduino_state": "not_configured"})(),
            })
        serve_terminal(store, vision)
    except KeyboardInterrupt:
        pass
    finally:
        if recorder is not None:
            recorder.close()
        try:
            vision.shutdown()
        finally:
            with store.lock:
                store.db.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        logging.exception("Inicialização falhou. Acesso permanece bloqueado.")
        sys.exit(1)
