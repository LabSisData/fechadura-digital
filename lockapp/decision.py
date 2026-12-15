"""Motor de autorização independente de interface e hardware."""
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
    HOLD = 'Acesso temporariamente indisponível'
    AUTHORIZED = 'Acesso já liberado'
    ERROR = 'Sistema indisponível'


class Gate:
    def __init__(self):
        # No initial wait; suppress duplicate pulses for the same continuous identity.
        self.granted_identity = None
        self.last = None
        self.sequence = None
        self.count = 0
        self.started = None

    def reset(self):
        self.sequence = None
        self.count = 0

    def step(self, p, name, fresh, captured, now, ready):
        gap = captured - self.last if self.last is not None else 0
        self.last = captured
        if not 0 <= gap <= 1 or not 0 <= now - captured <= .75:
            self.reset()
            return State.ERROR
        if not p.face_count:
            self.reset()
            self.granted_identity = None
            return State.EMPTY
        if p.face_count != 1:
            self.reset()
            return State.DENY
        if not ready:
            self.reset()
            return State.HOLD
        if name == 'Desconhecido':
            self.reset()
            return State.UNKNOWN
        if name.strip().lower() not in p.config['pessoas_autorizadas']:
            self.reset()
            return State.REVOKED
        if name == self.granted_identity:
            self.reset()
            return State.AUTHORIZED
        if not fresh:
            return State.CHECK if self.count else State.MATCH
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
        self.granted_identity = name
        self.reset()
        return State.GRANT
