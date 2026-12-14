#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

if [[ $EUID -eq 0 ]]; then
    echo "Execute com seu usuário normal, sem sudo." >&2
    exit 1
fi
if [[ ! -d .git ]]; then
    echo "Execute o script em um clone do repositório." >&2
    exit 1
fi
if command -v systemctl >/dev/null && systemctl is-active --quiet fechadura-digital.service; then
    echo "O serviço systemd está ativo. Encerre-o antes de executar este script." >&2
    exit 1
fi
exec 9>.git/fechadura-operation.lock
flock -n 9 || { echo "Outro script da fechadura está em execução." >&2; exit 1; }

if [[ ! -x .venv/bin/python ]]; then
    echo "Execute primeiro: bash instalar.sh" >&2
    exit 1
fi
export LOCK_RELAY_MODE="${LOCK_RELAY_MODE:-mock}"
echo "Interface local: http://127.0.0.1:8765 (modo solicitado: $LOCK_RELAY_MODE)"
exec .venv/bin/python -m lockapp run
