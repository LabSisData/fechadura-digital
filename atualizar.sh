#!/usr/bin/env bash
set -euo pipefail

# Leia todo o bloco antes do git pull, que pode substituir este arquivo.
{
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
if [[ -n "$(git status --porcelain)" ]]; then
    echo "Existem alterações locais. Revise com git status antes de atualizar." >&2
    exit 1
fi
if [[ "$(git branch --show-current)" != main ]]; then
    echo "A atualização exige a branch main. Confira antes de trocar de branch." >&2
    exit 1
fi
git pull --ff-only origin main
if [[ "$(git rev-parse HEAD)" != "$(git rev-parse FETCH_HEAD)" ]]; then
    echo "A main local contém commits não publicados. Revise antes de continuar." >&2
    exit 1
fi
.venv/bin/python -m pip install --only-binary=:all: -r requirements.txt
.venv/bin/python scripts/download_models.py
.venv/bin/python -m compileall -q lockapp scripts tests
.venv/bin/python -m unittest discover -s tests -v
echo "Atualização concluída. Os dados e a senha não foram redefinidos."
echo "Para executar novamente: bash iniciar.sh"

}
