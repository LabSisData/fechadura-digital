#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
modo=${1:---grafico}
[[ $# -le 1 && ( $modo == --terminal || $modo == --grafico ) ]] || {
    echo 'Uso: bash configurar-inicio-automatico.sh [--grafico|--terminal]' >&2; exit 2;
}
[[ $EUID -ne 0 ]] || { echo 'Execute sem sudo.' >&2; exit 1; }
case "$PWD:$HOME" in
    *[[:space:]%\"\\]*) echo 'Caminho incompatível com systemd.' >&2; exit 1 ;;
esac
if [[ $modo == --grafico ]]; then
    .venv/bin/python -c 'import tkinter; from PIL import ImageTk'
    [[ $(cat /etc/X11/default-display-manager) == */lightdm ]] || { echo 'É necessário LightDM para entrada gráfica automática.' >&2; exit 1; }
fi
# Prepare e confira todos os arquivos antes de substituir a configuração instalada.
temporary=$(mktemp -d)
trap 'rm -rf -- "$temporary"' EXIT
.venv/bin/python - "$temporary/service" "$PWD" "$(id -un)" "$HOME" <<'PY'
import os
import sys
from pathlib import Path
from lockapp.local_config import load_local_config
from lockapp.core import Store
load_local_config()
out, project, user, home = sys.argv[1:]
data = Path(os.getenv('LOCK_DATA_DIR', str(Path(home) / '.local/share/fechadura-digital'))).expanduser().resolve()
if any(c.isspace() or c in '%"\\' for c in str(data)):
    raise SystemExit('Diretório de dados incompatível com systemd.')
store = Store(data)
if not store.has_password:
    raise SystemExit('Cadastre a senha primeiro: .venv/bin/python -m lockapp setup')
store.db.close()
mode = os.getenv('LOCK_RELAY_MODE', 'mock')
if mode == 'arduino-physical':
    protocol = os.getenv('LOCK_SERIAL_PROTOCOL', 'v2')
    if protocol == 'v1' and not (
        os.getenv('LOCK_BENCH') == '1' and os.getenv('LOCK_LEGACY_BENCH') == '1'
    ):
        raise SystemExit('Configuração incompatível: Arduino V1 exige bancada isolada, '
                         'LOCK_BENCH=1 e LOCK_LEGACY_BENCH=1. '
                         'Para porta em operação, provisione o protocolo V2.')
text = Path('deploy/fechadura-digital.service').read_text()
text = text.replace('%h/.local/share/fechadura-digital', str(data))
text = text.replace('USUARIO', user).replace('CAMINHO', project)
text = text.replace('Environment=PYTHONUNBUFFERED=1', f'Environment=PYTHONUNBUFFERED=1\nEnvironment=HOME={home}')
Path(out).write_text(text)
text = Path('deploy/fechadura-console.service').read_text()
text = text.replace('USUARIO', user).replace('CAMINHO', project).replace('DIRETORIO_HOME', home)
Path(out).with_name('console.service').write_text(text)
PY
sudo install -m 0644 "$temporary/service" /etc/systemd/system/fechadura-digital.service
sudo install -m 0644 "$temporary/console.service" /etc/systemd/system/fechadura-console.service
# Desativa somente o lançador gráfico da fechadura, preservando cópia local.
if [[ -f "$HOME/.config/autostart/fechadura-kiosk.desktop" ]]; then
    mv -f "$HOME/.config/autostart/fechadura-kiosk.desktop" "$HOME/.config/autostart/fechadura-kiosk.desktop.disabled"
fi
sudo systemctl daemon-reload
sudo systemctl enable fechadura-digital.service
# Não encerra uma sessão de manutenção em tty1. O painel assume no próximo boot.
if [[ $modo == --terminal ]]; then
    sudo systemctl disable getty@tty1.service
    sudo systemctl mask getty@tty1.service
    sudo systemctl enable fechadura-console.service
else
    sudo systemctl disable fechadura-console.service
    sudo systemctl unmask getty@tty1.service
    sudo systemctl enable getty@tty1.service
    printf '[Seat:*]\nautologin-user=%s\nautologin-user-timeout=0\nautologin-session=xfce\nuser-session=xfce\n' "$(id -un)" > "$temporary/autologin.conf"
    sudo install -d -m 0755 /etc/lightdm/lightdm.conf.d
    sudo install -m 0644 "$temporary/autologin.conf" /etc/lightdm/lightdm.conf.d/99-fechadura-autologin.conf
    mkdir -p "$HOME/.config/autostart"
    cat > "$temporary/interface.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Fechadura Digital
Exec=/bin/bash $PWD/iniciar-interface.sh
Path=$PWD
Terminal=false
Hidden=false
X-GNOME-Autostart-enabled=true
DESKTOP
    install -m 0644 "$temporary/interface.desktop" "$HOME/.config/autostart/.fechadura-interface.desktop.tmp"
    mv -f "$HOME/.config/autostart/.fechadura-interface.desktop.tmp" "$HOME/.config/autostart/fechadura-interface.desktop"
    cat > "$temporary/xscreensaver.desktop" <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=Screensaver desativado para a fechadura
Hidden=true
DESKTOP
    install -m 0644 "$temporary/xscreensaver.desktop" "$HOME/.config/autostart/xscreensaver.desktop"
    sudo systemctl set-default graphical.target
fi
sudo systemctl restart fechadura-digital.service
if ! .venv/bin/python - <<'PY'
import time
from lockapp.local_config import load_local_config
from lockapp.terminal import request
from pathlib import Path
import os
load_local_config()
folder = os.getenv("LOCK_DATA_DIR", str(Path.home() / ".local/share/fechadura-digital"))
deadline = time.monotonic() + 45
while time.monotonic() < deadline:
    try:
        state = request(folder, 'status')
        if state.get('camera_state') == 'active':
            break
        time.sleep(1)
    except Exception:
        time.sleep(1)
else:
    raise SystemExit('O serviço não confirmou a captura da câmera. Confira os registros abaixo.')
PY
then
    journalctl -u fechadura-digital.service -n 30 --no-pager
    exit 1
fi
sudo systemctl --no-pager --full status fechadura-digital.service
if [[ $modo == --grafico ]]; then
    sudo systemctl start lightdm.service
    echo 'Interface gráfica local configurada: câmera, cadastro visual e início automático sem login.'
else
    if [[ -f "$HOME/.config/autostart/fechadura-interface.desktop" ]]; then
        mv -f "$HOME/.config/autostart/fechadura-interface.desktop" "$HOME/.config/autostart/fechadura-interface.desktop.disabled"
    fi
    sudo systemctl set-default multi-user.target
    echo 'Painel de terminal configurado para o próximo boot. Menu: bash fechadura.sh'
fi
echo 'O reconhecimento inicia no boot mesmo antes da interface.'
echo 'Logs: journalctl -u fechadura-digital.service -f'
