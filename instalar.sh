#!/usr/bin/env bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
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

if [[ "$(uname -m)" != "aarch64" ]]; then
    echo "Este instalador foi preparado para Orange Pi ARM64." >&2
    exit 1
fi
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip python3-tk libgl1 libglib2.0-0 v4l-utils util-linux
exec 9>.git/fechadura-operation.lock
flock -n 9 || { echo "Outro script da fechadura está em execução." >&2; exit 1; }

python3 -c 'import sys; sys.exit(0 if sys.version_info[:2] in ((3, 11), (3, 12)) else "Use Python 3.11 ou 3.12.")'
if [[ ! -x .venv/bin/python ]]; then
    python3 -m venv .venv
fi
.venv/bin/python -m pip install --no-cache-dir --no-compile --upgrade pip
.venv/bin/python -m pip install --no-cache-dir --no-compile --only-binary=:all: -r requirements.txt
.venv/bin/python scripts/download_models.py
.venv/bin/python - <<'PY'
from pathlib import Path
for folder in ('lockapp', 'scripts', 'tests'):
    for path in Path(folder).rglob('*.py'):
        compile(path.read_bytes(), str(path), 'exec')
PY
.venv/bin/python -m unittest discover -s tests -v

# Consulta a mesma configuração de armazenamento utilizada pelo aplicativo.
if .venv/bin/python - <<'PY'
import os
from pathlib import Path
from lockapp.core import Store
store = Store(os.getenv("LOCK_DATA_DIR", str(Path.home() / ".local/share/fechadura-digital")))
print("Senha já configurada." if store.has_password else "Configure a senha inicial.")
raise SystemExit(0 if store.has_password else 10)
PY
then
    :
else
    status=$?
    if [[ "$status" -ne 10 ]]; then
        exit "$status"
    fi
    .venv/bin/python -m lockapp setup
fi
if ! id -nG | tr ' ' '\n' | grep -qx video; then
    sudo usermod -aG video "$(id -un)"
    echo "Saia e entre novamente na sessão para aplicar o grupo video."
fi
if getent group dialout >/dev/null && ! id -nG | tr ' ' '\n' | grep -qx dialout; then
    sudo usermod -aG dialout "$(id -un)"
    echo "Saia e entre novamente na sessão para aplicar o grupo dialout."
fi
echo "Instalação concluída. Para executar: bash iniciar.sh"
