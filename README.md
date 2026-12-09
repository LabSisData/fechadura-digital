# Fechadura Digital — LabSisData

Tutorial de instalação e uso no Orange Pi 3 LTS.

> O software pode ser instalado e iniciado automaticamente no equipamento. A liberação física de uma porta ainda não foi homologada. Mantenha o relé em simulação durante este tutorial.

## 1. Preparar o Orange Pi

Tenha um Orange Pi 3 LTS com Debian ou Ubuntu ARM64, fonte adequada, webcam USB, conexão à internet e monitor com ambiente gráfico para a interface. Use Python 3.11 ou 3.12.

No terminal:

```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip libgl1 libglib2.0-0 v4l-utils
uname -m
python3 --version
```

Confirme que a arquitetura é `aarch64`.

## 2. Instalar o sistema

```bash
git clone https://github.com/LabSisData/fechadura-digital.git
cd fechadura-digital
git switch main
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install --only-binary=:all: -r requirements.txt
python scripts/download_models.py
python -m lockapp setup
```

Defina uma senha administrativa exclusiva com pelo menos 12 caracteres. Não existe senha padrão. Se a instalação de dependências falhar, verifique a versão do Python e a disponibilidade de pacotes ARM64 antes de continuar.

## 3. Configurar a câmera

Conecte a webcam USB e confira se o sistema a reconhece:

```bash
v4l2-ctl --list-devices
ls -l /dev/video*
sudo usermod -aG video "$USER"
```

Saia e entre novamente na sessão para aplicar o grupo. O índice da câmera pode ser selecionado posteriormente no painel administrativo.

## 4. Executar e testar a interface

Na pasta do projeto:

```bash
source .venv/bin/activate
python -m compileall -q lockapp scripts tests
python -m unittest discover -s tests -v
LOCK_RELAY_MODE=mock python -m lockapp run
```

Abra [http://127.0.0.1:8765](http://127.0.0.1:8765) no navegador do Orange Pi.

1. Entre em **Configurações** com a senha administrativa.
2. Selecione a câmera correta e confira a prévia.
3. Com supervisão e consentimento, cadastre uma pessoa de teste e confira a identificação simulada.
4. Verifique o histórico e os diagnósticos no painel.
5. Exclua os dados de teste ao finalizar.

O sistema permanece local. Não exponha a interface à internet.

## 5. Iniciar automaticamente com o Orange Pi

Encerre o processo manual com Ctrl+C. Na pasta do projeto, usando a mesma conta que executou a configuração:

```bash
APP_DIR="$(pwd)"
APP_USER="$(id -un)"
sed -e "s|USUARIO|$APP_USER|g" -e "s|CAMINHO|$APP_DIR|g" \
    deploy/fechadura-digital.service | \
    sudo tee /etc/systemd/system/fechadura-digital.service >/dev/null

sudo systemctl daemon-reload
sudo systemctl enable --now fechadura-digital.service
sudo systemctl status fechadura-digital.service
```

O serviço fornecido mantém o relé em modo simulado e é habilitado para o alvo gráfico. Em uma instalação com desktop, confira o estado após reiniciar o equipamento.

Para consultar os registros:

```bash
journalctl -u fechadura-digital.service -n 50 --no-pager
```

## 6. Exibir a interface em tela cheia (opcional)

Com Chromium instalado e a sessão gráfica aberta:

```bash
chromium --kiosk --no-first-run http://127.0.0.1:8765
```

Em algumas distribuições, use `chromium-browser`. Para abrir automaticamente em um desktop compatível com XDG Autostart, configure:

```bash
mkdir -p ~/.config/autostart
cat > ~/.config/autostart/fechadura-kiosk.desktop <<'EOF'
[Desktop Entry]
Type=Application
Name=Fechadura Digital
Exec=chromium --kiosk --no-first-run http://127.0.0.1:8765
Terminal=false
X-GNOME-Autostart-enabled=true
EOF
```

Use uma conta de quiosque sem privilégios administrativos e proteja o acesso físico ao sistema. O serviço Python funciona independentemente do navegador.

## 7. Validar antes de instalar em uma porta real

Siga o [roteiro de validação](docs/VALIDACAO.md) com o responsável técnico do laboratório.

- [ ] Confirmar estabilidade da câmera, reconhecimento e desempenho na placa.
- [ ] Validar detecção de vivacidade e autenticação adicional.
- [ ] Obter aprovação técnica para o circuito, a fonte, o atuador e a saída de emergência.
- [ ] Validar comportamento seguro em caso de falha de energia, travamento ou reinício.
- [ ] Aprovar tratamento, acesso, retenção e exclusão dos dados biométricos conforme a LGPD.
- [ ] Registrar os resultados e obter autorização para implantação física.

A instalação elétrica e a liberação para uso real devem ser conduzidas pelo responsável técnico. Detecção de vivacidade e segundo fator ainda não estão implementados; portanto, não conecte o protótipo a uma porta real nesta versão.

## 8. Atualizar o sistema

Para uma instalação existente em simulação:

```bash
cd ~/fechadura-digital
git status --short
git switch main
git pull --ff-only origin main
source .venv/bin/activate
python -m pip install --only-binary=:all: -r requirements.txt
python -m compileall -q lockapp scripts tests
python -m unittest discover -s tests -v
```

Ajuste o caminho se o projeto estiver em outra pasta. Se houver alterações locais ou algum comando falhar, interrompa e investigue. Preserve o banco e as chaves em `~/.local/share/fechadura-digital`; não execute `setup` novamente apenas para atualizar.

Se todos os testes passarem e o serviço estiver instalado:

```bash
sudo systemctl restart fechadura-digital.service
sudo systemctl status fechadura-digital.service
```

## Referências

- [Roteiro de validação do protótipo](docs/VALIDACAO.md)
- [Testes automatizados — GitHub Actions](https://github.com/LabSisData/fechadura-digital/actions)
- [OpenCV — reconhecimento facial](https://docs.opencv.org/4.x/d0/dd4/tutorial_dnn_face.html)
