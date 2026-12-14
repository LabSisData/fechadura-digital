#!/usr/bin/env bash
set -euo pipefail

# O bloco completo é lido antes de atualizar o próprio script.
{
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
trap 'echo "Atualização interrompida. Nenhum reset ou limpeza de arquivos locais foi executado. Não inicie até corrigir a falha." >&2' ERR

if [[ $EUID -eq 0 ]]; then
    echo "Execute com seu usuário normal, sem sudo." >&2
    exit 1
fi
if [[ ! -d .git ]]; then
    echo "Execute em um clone do repositório." >&2
    exit 1
fi
if command -v systemctl >/dev/null && systemctl is-active --quiet fechadura-digital.service; then
    echo "O serviço está ativo. Pare com sudo systemctl stop fechadura-digital.service antes de atualizar." >&2
    exit 1
fi
exec 9>.git/fechadura-operation.lock
flock -n 9 || { echo "Encerre a fechadura ou outro script antes de atualizar." >&2; exit 1; }

if [[ ! -x .venv/bin/python ]]; then
    echo "Execute primeiro: bash instalar.sh" >&2
    exit 1
fi
if [[ "$(git branch --show-current)" != main ]]; then
    echo "A atualização exige a branch main. Confira git branch --show-current." >&2
    exit 1
fi
# Arquivos não rastreados não bloqueiam uma atualização sem conflitos.
# Alterações em código rastreado não são descartadas nem guardadas no Git automaticamente.
if ! git diff --quiet -- || ! git diff --cached --quiet --; then
    echo "Existem alterações em arquivos rastreados. Revise as alterações abaixo; nada foi apagado." >&2
    git status --short --untracked-files=no
    exit 1
fi

echo "[1/4] Verificando atualização..."
git fetch --no-tags origin main
if ! git merge-base --is-ancestor HEAD FETCH_HEAD; then
    echo "A main local divergiu ou contém commits não publicados. Nenhum arquivo foi alterado." >&2
    exit 1
fi
# Protege inclusive arquivos ignorados que coincidam com novos caminhos rastreados.
git merge --ff-only --no-overwrite-ignore FETCH_HEAD

echo "[2/4] Atualizando dependências sem cache..."
.venv/bin/python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt
if [[ "${LOCK_RELAY_MODE:-mock}" == gpio ]] || .venv/bin/python -m pip show gpiod >/dev/null 2>&1; then
    .venv/bin/python -m pip install --no-cache-dir --only-binary=:all: -r requirements-gpio.txt
fi
.venv/bin/python -m pip check

echo "[3/4] Verificando modelos (reutiliza os arquivos válidos)..."
.venv/bin/python scripts/download_models.py

echo "[4/4] Executando testes..."
.venv/bin/python -m compileall -q lockapp scripts tests
.venv/bin/python -m unittest discover -s tests -v
echo "Atualização concluída: $(git rev-parse --short HEAD)"
echo "Cadastros, senha, chaves e arquivos locais não foram removidos."
echo "Para iniciar manualmente: bash iniciar.sh"
df -h .
}
