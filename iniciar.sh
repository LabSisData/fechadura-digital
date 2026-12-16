#!/usr/bin/env bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
case "${1:-}" in
    --bancada-v1)
        [[ $# -eq 1 ]] || { echo "Uso: bash iniciar.sh [--bancada-v1]" >&2; exit 2; }
        export LOCK_RELAY_MODE=arduino-physical LOCK_SERIAL_PROTOCOL=v1 LOCK_LEGACY_BENCH=1 LOCK_BENCH=1
        export LOCK_SERIAL_PORT="${LOCK_SERIAL_PORT:-/dev/ttyUSB0}"
        echo "Bancada V1: mantenha a fechadura desconectada do relé."
        ;;
    "")
        [[ $# -eq 0 ]] || exit 2
        ;;
    *) echo "Uso: bash iniciar.sh [--bancada-v1]" >&2; exit 2 ;;
esac

if [[ $EUID -eq 0 ]]; then
    echo "Execute com seu usuário normal, sem sudo." >&2
    exit 1
fi
if [[ ! -d .git ]]; then
    echo "Execute o script em um clone do repositório." >&2
    exit 1
fi
if command -v systemctl >/dev/null && systemctl is-active --quiet fechadura-digital.service; then
    if [[ $# -eq 0 ]]; then
        if [[ -n ${DISPLAY:-}${WAYLAND_DISPLAY:-} ]]; then
            exec .venv/bin/python -m lockapp gui
        fi
        exec .venv/bin/python -m lockapp admin
    fi
    echo "O serviço systemd está ativo. Encerre-o antes de executar este script." >&2
    exit 1
fi
exec 9>.git/fechadura-operation.lock
flock -n 9 || { echo "Outro script da fechadura está em execução." >&2; exit 1; }

if [[ ! -x .venv/bin/python ]]; then
    echo "Execute primeiro: bash instalar.sh" >&2
    exit 1
fi
echo "Fechadura pelo terminal. Administração em outro terminal: bash fechadura.sh"
exec .venv/bin/python -m lockapp run
