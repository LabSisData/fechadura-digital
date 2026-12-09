# Fechadura Digital — LabSisData

Tutorial de instalação e uso no Orange Pi 3 LTS, com três scripts na raiz do repositório.

> O software pode ser instalado e iniciado no equipamento. A liberação física de uma porta ainda não foi homologada. Os scripts executam o protótipo em simulação.

## 1. Instalação inicial

Use Debian ou Ubuntu ARM64 com Python 3.11 ou 3.12, webcam USB, fonte adequada e acesso à internet. No terminal de um usuário normal:

```bash
sudo apt update
sudo apt install -y git
git clone https://github.com/LabSisData/fechadura-digital.git
cd fechadura-digital
bash instalar.sh
```

O instalador prepara as dependências, o ambiente virtual, os modelos verificados e os testes. Solicita uma senha administrativa de pelo menos 12 caracteres somente se ainda não houver uma senha configurada. Caso o usuário seja adicionado ao grupo de vídeo, saia e entre novamente na sessão.

## 2. Iniciar o sistema

Na pasta do projeto:

```bash
bash iniciar.sh
```

Abra [http://127.0.0.1:8765](http://127.0.0.1:8765) no navegador do Orange Pi. O processo permanece no terminal; use Ctrl+C para encerrá-lo.

Em **Configurações**, entre com a senha administrativa e selecione a câmera. Confira a prévia, o reconhecimento simulado, o histórico e os diagnósticos com dados de teste autorizados. Não exponha a interface à internet.

Para verificar a câmera, se necessário:

```bash
v4l2-ctl --list-devices
```

### Diagnóstico USB do Arduino (opcional)

Em modo de simulação, com o Arduino usando o firmware de diagnóstico TESTE/OK e sem relé ou cargas conectados, acesse **Configurações → Arduino (USB)**. Confirme a condição de bancada e clique em **Testar comunicação com Arduino**. O teste usa /dev/ttyUSB0 a 9600 baud; feche outros programas que utilizem a porta serial. A mensagem do resultado aparece no topo do painel. O diagnóstico não altera o modo de relé e não implementa acionamento físico.

### Teste visual do relé

Em **Configurações → Funcionamento**, clique em **Testar relé (simulação)**. O indicador visual alterna para ligado e retorna a desligado após 1,5 segundo. A demonstração é executada somente no navegador e não comprova funcionamento físico, não envia comandos seriais e não altera o GPIO. O botão é exibido apenas no modo mock.

### Teste físico isolado do relé (bancada supervisionada)

O botão **Configurações → Funcionamento → Testar relé físico (bancada)** solicita exclusivamente um pulso fixo de 0,5 segundo pelo Arduino USB, com autenticação administrativa e confirmação de bancada isolada. Não está ligado ao reconhecimento facial nem ao controle de acesso. Os contatos de saída devem permanecer totalmente desconectados. O firmware dedicado está em `arduino/relay_bench/relay_bench.ino`; o professor deve confirmar a polaridade do módulo e configurar a constante de compilação antes de gravar. A confirmação serial indica que o firmware terminou o comando, não que o contato físico comutou. A validação elétrica e física permanece pendente.

### Demonstração facial de bancada supervisionada

Com o modo mock, firmware de bancada já validado e os contatos do módulo livres de qualquer carga, o painel administrativo permite autorizar uma demonstração de reconhecimento por até 60 segundos. Após autorizar, o painel retorna automaticamente à câmera, que exibe o estado da demonstração na sessão administrativa. Uma única identificação autorizada pode solicitar o pulso de bancada fixo de 0,5 segundo. O resultado fica no painel e no histórico. Se um rosto já foi reconhecido, é preciso aguardar a liberação da trava de repetição e do intervalo de reconhecimento existentes. A autorização não persiste e não configura controle físico de acesso. Não conectar fechadura real.

## 3. Atualizar o sistema

Encerre a execução manual com Ctrl+C antes de atualizar. Se tiver configurado o serviço systemd descrito abaixo, encerre-o primeiro e use o mesmo usuário da instalação.

```bash
bash atualizar.sh
bash iniciar.sh
```

O atualizador exige uma branch `main` sem alterações locais, executa `git pull --ff-only origin main`, atualiza as dependências, verifica os modelos e executa os testes. Não redefine senha nem apaga cadastros. Se um comando falhar, não inicie a aplicação até investigar o erro.

Preserve o banco e as chaves em `~/.local/share/fechadura-digital`. Para voltar a executar um serviço systemd previamente configurado, use o comando de inicialização do serviço em vez de `bash iniciar.sh`.

## 4. Iniciar automaticamente com o Orange Pi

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

## 5. Exibir a interface em tela cheia (opcional)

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

## 6. Validar antes de instalar em uma porta real

Siga o [roteiro de validação](docs/VALIDACAO.md) com o responsável técnico do laboratório.

- [ ] Confirmar estabilidade da câmera, reconhecimento e desempenho na placa.
- [ ] Validar detecção de vivacidade e autenticação adicional.
- [ ] Obter aprovação técnica para o circuito, a fonte, o atuador e a saída de emergência.
- [ ] Validar comportamento seguro em caso de falha de energia, travamento ou reinício.
- [ ] Aprovar tratamento, acesso, retenção e exclusão dos dados biométricos conforme a LGPD.
- [ ] Registrar os resultados e obter autorização para implantação física.

A instalação elétrica e a liberação para uso real devem ser conduzidas pelo responsável técnico. Detecção de vivacidade e segundo fator ainda não estão implementados; portanto, não conecte o protótipo a uma porta real nesta versão.

## Referências

- [Roteiro de validação do protótipo](docs/VALIDACAO.md)
- [Testes automatizados — GitHub Actions](https://github.com/LabSisData/fechadura-digital/actions)
- [OpenCV — reconhecimento facial](https://docs.opencv.org/4.x/d0/dd4/tutorial_dnn_face.html)
