#!/usr/bin/env bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
[[ -x .venv/bin/python ]] || { echo 'Execute primeiro: bash instalar.sh' >&2; exit 1; }
if [[ $# -eq 0 ]]; then
    if [[ -n ${DISPLAY:-}${WAYLAND_DISPLAY:-} ]]; then
        set -- gui
    else
        set -- admin
    fi
fi
exec .venv/bin/python -m lockapp "$@"
