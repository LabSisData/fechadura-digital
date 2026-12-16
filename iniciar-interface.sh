#!/usr/bin/env bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
[[ -n ${DISPLAY:-}${WAYLAND_DISPLAY:-} ]] || { echo 'Execute dentro da sessão gráfica.' >&2; exit 1; }
exec 9>"${XDG_RUNTIME_DIR:-/tmp}/fechadura-interface-$(id -u).lock"
flock -n 9 || exit 0
# O equipamento deve manter a tela visível durante a operação contínua.
if command -v xset >/dev/null; then
    xset s off || true
    xset -dpms || true
fi
if command -v xscreensaver-command >/dev/null; then
    xscreensaver-command -exit || true
fi
while true; do
    .venv/bin/python -m lockapp gui || true
    sleep 2
done
