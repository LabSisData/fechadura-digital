#!/usr/bin/env bash
set -euo pipefail
{
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
[[ $EUID -ne 0 ]] || { echo "Execute sem sudo." >&2; exit 1; }
[[ "$(git branch --show-current)" == main ]] || { echo "Use a branch main." >&2; exit 1; }
if command -v systemctl >/dev/null && systemctl is-active --quiet fechadura-digital.service; then
    echo "Pare o serviço antes de restaurar o código." >&2; exit 1
fi
exec 9>.git/fechadura-operation.lock
flock -n 9 || { echo "Encerre o sistema antes do rollback." >&2; exit 1; }
[[ -f .git/fechadura-previous-commit ]] || { echo "Não há commit anterior registrado." >&2; exit 1; }
previous="$(cat .git/fechadura-previous-commit)"
[[ "$previous" =~ ^[0-9a-f]{40}$ ]] && git cat-file -e "$previous^{commit}"
git reset --hard "$previous"
.venv/bin/python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt
.venv/bin/python -m pip check
.venv/bin/python -m compileall -q lockapp scripts tests
.venv/bin/python -m unittest discover -s tests -v
echo "Código restaurado: $(git rev-parse --short HEAD). Dados não foram revertidos."
}
