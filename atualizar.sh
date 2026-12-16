#!/usr/bin/env bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1

# O bloco completo é lido antes de atualizar o próprio script.
{
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
case "${1:-}" in
    --iniciar-bancada-v1) [[ $# -eq 1 ]] || exit 2; start_bench=1 ;;
    "") [[ $# -eq 0 ]] || exit 2; start_bench=0 ;;
    *) echo "Uso: bash atualizar.sh [--iniciar-bancada-v1]" >&2; exit 2 ;;
esac
trap 'echo "Atualização interrompida. Não inicie até corrigir a falha. O código rastreado pode já ter sido sincronizado." >&2' ERR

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
echo "[1/4] Sincronizando com a main do GitHub..."
git fetch --no-tags origin +refs/heads/main:refs/remotes/origin/main
# Este equipamento é uma instalação de execução: o código oficial prevalece.
# Não use git clean: mantenha modelos, ambiente virtual e demais arquivos locais.
previous_commit="$(git rev-parse HEAD)"
git reset --hard origin/main
printf '%s\n' "$previous_commit" > .git/fechadura-previous-commit

echo "[2/4] Atualizando pip e dependências sem cache..."
.venv/bin/python -m pip install --no-cache-dir --no-compile --upgrade pip
.venv/bin/python -m pip install --no-cache-dir --no-compile --only-binary=:all: -r requirements.txt
.venv/bin/python -m pip check

echo "[3/4] Verificando modelos (reutiliza os arquivos válidos)..."
.venv/bin/python scripts/download_models.py

echo "[4/4] Executando testes..."
.venv/bin/python - <<'PY'
from pathlib import Path
for folder in ('lockapp', 'scripts', 'tests'):
    for path in Path(folder).rglob('*.py'):
        compile(path.read_bytes(), str(path), 'exec')
PY
.venv/bin/python -m unittest discover -s tests -v
echo "Atualização concluída: $(git rev-parse --short HEAD)"
echo "A pasta de dados padrão não foi alterada. O código rastreado foi sincronizado com o GitHub."
echo "Para iniciar manualmente: bash iniciar.sh"
df -h .
if [[ "$start_bench" == 1 ]]; then
    # Release the updater lock before the launcher acquires it.
    flock -u 9
    exec 9>&-
    exec bash iniciar.sh --bancada-v1
fi
}
