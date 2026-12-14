"""Regras independentes de Qt e do GPIO. Relógio monotônico em segundos."""
from enum import Enum


class State(str, Enum):
    START = 'Inicializando'
    EMPTY = 'Aguardando usuário'
    FACE = 'Rosto detectado'
    MATCH = 'Identificando usuário'
    CHECK = 'Verificando autenticidade'
    GRANT = 'Acesso autorizado'
    UNKNOWN = 'Usuário não cadastrado'
    REVOKED = 'Usuário sem autorização'
    FRAUD = 'Suspeita de fraude'
    DENY = 'Acesso negado'
    PULSE = 'Acionando relé'
    HOLD = 'Intervalo de segurança'
    ERROR = 'Sistema indisponível'


class Gate:
    def __init__(self):
        # Depois de uma reinicialização também exigir a saída do ocupante.
        self.latched = True
        self.clear_since = None
        self.last = None
        self.sequence = None
        self.count = 0
        self.started = None
        self.logged = set()

    def reset(self):
        self.sequence = None
        self.count = 0
        self.clear_since = None

    def step(self, p, name, fresh, captured, now, ready):
        gap = captured - self.last if self.last is not None else 0
        self.last = captured
        if not 0 <= gap <= 1 or not 0 <= now - captured <= .75:
            self.reset()
            return State.ERROR
        if not p.face_count:
            self.count = 0
            self.sequence = None
            if self.clear_since is None:
                self.clear_since = captured
            if captured - self.clear_since >= 1.5:
                self.latched = False
                self.logged.clear()
                return State.EMPTY
            return State.HOLD if self.latched else State.EMPTY
        self.clear_since = None
        if p.face_count != 1:
            self.reset()
            return State.DENY
        if self.latched or not ready:
            self.reset()
            return State.HOLD
        if not fresh:
            return State.CHECK if self.count else State.MATCH
        if name == 'Desconhecido':
            self.reset()
            return State.UNKNOWN
        if name.strip().lower() not in p.config['pessoas_autorizadas']:
            self.reset()
            return State.REVOKED
        anti = p.anti_spoof_window.snapshot()
        variation = p.variation.snapshot()
        if anti['state'] not in ('pending', 'live') or not anti['count']:
            self.reset()
            return {'spoof': State.FRAUD, 'error': State.ERROR}.get(anti['state'], State.DENY)
        key = (p.evidence_epoch, name)
        if key != self.sequence or captured - self.started > 5:
            self.sequence, self.count, self.started = key, 0, captured
        self.count += 1
        if self.count < p.config['frames_confirmacao']:
            return State.FACE if self.count == 1 else State.CHECK
        aligned = all(s['count'] == 5 and s['sampled_at'] == captured
                      and s['first_observation'] == p.confirmations - 4
                      and s['last_observation'] == p.confirmations for s in (anti, variation))
        if not (aligned and anti['state'] == 'live' and variation['different']
                and anti['score'] >= p.config['limiar_antispoof']
                and now - self.started <= 5):
            return State.DENY
        self.latched = True
        self.reset()
        return State.GRANT
