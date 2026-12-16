"""Console local e administração do processo de captura por socket Unix privado."""
from collections import deque
import getpass
import json
import logging
import os
from pathlib import Path
import select
import signal
import socket
import socketserver
import sys
import threading
import time

from .diagnostics import SystemMetrics
from .visual import public_state

LOG = logging.getLogger(__name__)
MAX_REQUEST = 8192


def socket_path(folder):
    return Path(folder).expanduser().resolve() / 'terminal.sock'


class TerminalControl:
    def __init__(self, store, vision):
        self.store, self.vision = store, vision
        self.system = SystemMetrics()
        self.failures = deque()

    def dispatch(self, request):
        if not isinstance(request, dict):
            raise ValueError('Pedido inválido')
        action = request.get('action')
        if action == 'view':
            return {'feed': self.vision.visual.packet(request.get('after_sequence')),
                    'state': public_state(self.vision.snapshot()),
                    'health': self.dispatch({'action': 'status'})}
        if action == 'status':
            state = self.vision.snapshot()
            for prefix in ('Acesso permitido: ', 'Identidade autorizada (simulação): ',
                           'Cadastro concluído: '):
                if state['status'].startswith(prefix):
                    state['status'] = prefix.rstrip(': ')
            with self.store.lock:
                enabled = self.store.db.execute('SELECT COUNT(*) FROM persons WHERE enabled=1').fetchone()[0]
            return {'status': state['status'], 'relay_mode': state['relay_mode'],
                    'enabled_people': enabled,
                    **getattr(self.vision, 'capture_metrics', lambda: {})(),
                    **self.vision.metrics.snapshot(),
                    **getattr(self.vision.relay, 'health', lambda: {})()}
        now = time.monotonic()
        while self.failures and self.failures[0] < now - 300:
            self.failures.popleft()
        if len(self.failures) >= 5:
            raise ValueError('Muitas tentativas. Aguarde cinco minutos.')
        password = request.get('password')
        if not isinstance(password, str) or not self.store.verify_password(password):
            self.failures.append(now)
            self.store.audit('login_failed')
            raise ValueError('Senha administrativa incorreta')
        if action == 'login':
            self.store.audit('admin_login')
            return 'Acesso administrativo autorizado.'
        if action == 'snapshot':
            return self.vision.snapshot()
        if action == 'people':
            return self.store.list_people()
        if action == 'enroll':
            if request.get('consent') is not True:
                raise ValueError('É necessário o consentimento da pessoa.')
            self.vision.begin_enroll(request.get('name', ''))
            return 'Cadastro iniciado. Olhe para a câmera.'
        if action == 'cancel-enroll':
            self.vision.cancel_enroll()
            return 'Cadastro cancelado.'
        if action in ('enable', 'disable', 'delete'):
            person = request.get('id', '')
            if action == 'delete':
                if request.get('confirm') is not True:
                    raise ValueError('Confirme a exclusão.')
                self.store.delete_person(person)
            else:
                self.store.set_enabled(person, action == 'enable')
            self.vision.refresh()
            return 'Cadastro atualizado.'
        if action == 'settings':
            return {**self.store.settings(), 'camera_device': os.getenv('LOCK_CAMERA_DEVICE')}
        if action == 'camera':
            self.store.set_camera(request['values'])
            self.vision.restart.set()
            self.store.audit('camera_changed')
            return 'Câmera atualizada.'
        if action == 'restart-camera':
            self.vision.restart.set()
            self.store.audit('camera_restart_requested')
            return 'Reinício da câmera solicitado.'
        if action == 'access':
            self.store.set_access(request['values'])
            self.store.audit('access_settings_changed')
            return 'Parâmetros de reconhecimento atualizados.'
        if action == 'password':
            self.store.set_password(request['new_password'])
            return 'Senha alterada.'
        if action == 'history':
            return self.store.audit_page(page=int(request.get('page', 1)))
        if action == 'diagnostics':
            return {**self.system.snapshot(), **self.vision.metrics.snapshot(),
                    **getattr(self.vision, 'capture_metrics', lambda: {})(),
                    **getattr(self.vision.relay, 'health', lambda: {})()}
        raise ValueError('Comando desconhecido')


class _Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(3)
        try:
            raw = self.rfile.readline(MAX_REQUEST + 1)
            if len(raw) > MAX_REQUEST or not raw.endswith(b'\n'):
                raise ValueError('Pedido excede o limite ou está incompleto')
            result = self.server.control.dispatch(json.loads(raw))
            response = {'ok': True, 'result': result}
        except (ValueError, KeyError, TypeError, OSError) as exc:
            response = {'ok': False, 'error': str(exc)}
        except Exception:
            # Never log the request: it can contain the administrator password.
            LOG.exception('Falha em comando do terminal')
            response = {'ok': False, 'error': 'Falha interna ao executar comando'}
        try:
            self.wfile.write((json.dumps(response, ensure_ascii=False) + '\n').encode())
        except OSError:
            pass


def serve_terminal(store, vision):
    path = socket_path(store.folder)
    # The process holds instance_lock for this data directory before entering here.
    path.unlink(missing_ok=True)
    with socketserver.UnixStreamServer(str(path), _Handler) as server:
        os.chmod(path, 0o600)
        server.control = TerminalControl(store, vision)
        worker = threading.Thread(target=server.serve_forever, daemon=True,
                                  name='terminal-control')
        worker.start()
        previous_handlers = {}
        for sig in (signal.SIGTERM, signal.SIGINT):
            previous_handlers[sig] = signal.signal(sig, lambda *_: vision.stop.set())
        LOG.info('Fechadura em operação pelo terminal. Administração: bash fechadura.sh')
        previous = None
        last_report = 0
        try:
            while not vision.stop.is_set():
                state = server.control.dispatch({'action': 'status'})
                current = (state['status'], state.get('camera_state'), state.get('arduino_state'))
                if current != previous or time.monotonic() - last_report >= 30:
                    LOG.info('%s | câmera: %s | Arduino: %s', *current)
                    previous, last_report = current, time.monotonic()
                if vision.thread is not None and not vision.thread.is_alive():
                    raise RuntimeError('Processamento da câmera encerrou inesperadamente')
                vision.stop.wait(1)
        finally:
            server.shutdown()
            worker.join(timeout=5)
            for sig, handler in previous_handlers.items():
                signal.signal(sig, handler)
            path.unlink(missing_ok=True)


def request(folder, action, password=None, **values):
    payload = json.dumps({'action': action, 'password': password, **values}).encode() + b'\n'
    if len(payload) > MAX_REQUEST:
        raise ValueError('Pedido muito grande')
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(15)
            client.connect(str(socket_path(folder)))
            client.sendall(payload)
            with client.makefile('rb') as stream:
                raw = stream.readline(2 * 1024 * 1024)
        response = json.loads(raw)
    except (OSError, ValueError) as exc:
        raise RuntimeError('Serviço indisponível. Confira: systemctl status fechadura-digital') from exc
    if not response.get('ok'):
        raise ValueError(response.get('error', 'Pedido recusado'))
    return response['result']


def show(value):
    # Escape control characters in names/data to prevent terminal escape injection.
    if isinstance(value, str):
        print(''.join(c if c.isprintable() or c == '\n' else '?' for c in value), flush=True)
    else:
        print(json.dumps(value, ensure_ascii=True, indent=2), flush=True)


def watch(folder):
    previous = None
    try:
        while True:
            state = request(folder, 'status')
            if state != previous:
                show(state)
                previous = state
            time.sleep(1)
    except KeyboardInterrupt:
        return


def panel_text(state):
    labels = {'active': 'ATIVA', 'connected': 'CONECTADO', 'fault': 'FALHA',
              'initializing': 'INICIANDO', 'reconnecting': 'RECONECTANDO', 'stalled': 'SEM QUADROS'}
    camera = state.get('camera_state', 'initializing')
    arduino = state.get('arduino_state', 'initializing')
    enabled = state.get('enabled_people', 0)
    ready = camera == 'active' and arduino == 'connected' and enabled > 0
    lines = ['FECHADURA DIGITAL', '',
             'PRONTA PARA RECONHECIMENTO' if ready else 'AGUARDANDO CONFIGURACAO OU RECUPERACAO',
             '', state.get('status', 'Aguardando servico...'),
             f'Camera: {labels.get(camera, camera)}',
             f'Arduino: {labels.get(arduino, arduino)}',
             f'Pessoas autorizadas: {enabled}']
    if enabled == 0 and 'enabled_people' in state:
        lines += ['', 'Nenhuma pessoa autorizada cadastrada.',
                  'Entre na administracao e cadastre os rostos para liberar o acesso.']
    lines += ['', 'O reconhecimento funciona automaticamente, sem login.',
              'Para administrar: digite A e pressione Enter.']
    return '\n'.join(lines)


def panel(folder):
    """Painel do console: inicia sem login e recupera a conexão com o serviço."""
    try:
        while True:
            try:
                state = request(folder, 'status')
            except RuntimeError:
                state = {'status': 'Aguardando o servico da fechadura...'}
            text = panel_text(state)
            # Clear only the display; the dashboard never opens an OS shell.
            print('\033[2J\033[H', end='', flush=True)
            show(text)
            if sys.stdin.isatty():
                readable, _, _ = select.select([sys.stdin], [], [], 1)
                if readable and sys.stdin.readline().strip().lower() == 'a':
                    try:
                        admin(folder)
                    except (ValueError, RuntimeError, EOFError, KeyboardInterrupt) as exc:
                        show(str(exc) or 'Administracao encerrada.')
                        time.sleep(2)
            else:
                time.sleep(1)
    except KeyboardInterrupt:
        return


def enroll(folder, password, name):
    consent = input('A pessoa autoriza o cadastro da biometria? Digite SIM: ').strip()
    if consent != 'SIM':
        show('Cadastro cancelado.')
        return
    show(request(folder, 'enroll', password, name=name, consent=True))
    finished = False
    try:
        previous = None
        while True:
            state = request(folder, 'snapshot', password)
            progress = (state['enrollment_state'], state['enrollment'], state['enrollment_result'])
            if progress != previous:
                show(f"{state['enrollment'] or 0}/{state['enrollment_total']}: {state['enrollment_result']}")
                previous = progress
            if state['enrollment_state'] != 'active':
                finished = True
                return
            time.sleep(.5)
    finally:
        if not finished:
            request(folder, 'cancel-enroll', password)


def admin(folder):
    password = getpass.getpass('Senha de administração da fechadura: ')
    show(request(folder, 'login', password))
    menu = ('\n1 Estado e diagnóstico\n2 Cadastrar rosto\n3 Listar pessoas\n'
            '4 Habilitar pessoa\n5 Bloquear pessoa\n6 Excluir pessoa\n'
            '7 Configurar câmera\n8 Configurar reconhecimento\n9 Histórico\n'
            '10 Alterar senha\n11 Reiniciar câmera\n0 Sair')
    while True:
        try:
            print(menu)
            option = input('Opção: ').strip()
            if option == '0':
                return
            if option == '1':
                show(request(folder, 'status'))
                show(request(folder, 'diagnostics', password))
            elif option == '2':
                enroll(folder, password, input('Nome: ').strip())
            elif option == '3':
                show(request(folder, 'people', password))
            elif option in ('4', '5', '6'):
                show(request(folder, 'people', password))
                person = input('ID da pessoa: ').strip()
                if option == '6':
                    if input('Excluir cadastro e biometria? Digite EXCLUIR: ') != 'EXCLUIR':
                        continue
                action = {'4': 'enable', '5': 'disable', '6': 'delete'}[option]
                show(request(folder, action, password, id=person, confirm=option == '6'))
            elif option in ('7', '8'):
                key = 'camera' if option == '7' else 'access'
                settings = request(folder, 'settings', password)
                values = settings[key]
                if key == 'camera' and settings.get('camera_device'):
                    show('Câmera USB fixa: ' + settings['camera_device'])
                labels = {'device': 'Índice da câmera', 'width': 'Largura', 'height': 'Altura',
                          'fps': 'FPS', 'flip': 'Espelhar (s/n)', 'min_score': 'Similaridade mínima',
                          'confirm_frames': 'Confirmações', 'pulse_seconds': 'Duração do pulso (s)'}
                for field, old in values.items():
                    if key == 'camera' and field == 'device' and settings.get('camera_device'):
                        continue
                    value = input(f'{labels[field]} [{old}]: ').strip()
                    if value:
                        if field == 'flip':
                            if value.lower() not in ('s', 'n'):
                                raise ValueError('Informe s ou n')
                            values[field] = value.lower() == 's'
                        else:
                            values[field] = value
                show(request(folder, key, password, values=values))
            elif option == '9':
                page = input('Página [1]: ').strip() or '1'
                show(request(folder, 'history', password, page=int(page)))
            elif option == '10':
                new = getpass.getpass('Nova senha (mínimo 12 caracteres): ')
                if new != getpass.getpass('Repita a nova senha: '):
                    raise ValueError('Senhas diferentes')
                show(request(folder, 'password', password, new_password=new))
                password = new
            elif option == '11':
                show(request(folder, 'restart-camera', password))
            else:
                show('Opção inválida.')
        except ValueError as exc:
            show(str(exc))
        except (EOFError, KeyboardInterrupt):
            print('\nMenu encerrado. O serviço continua em operação.')
            return
