# Fechadura Digital — LabSisData

Tutorial de instalação e uso no Orange Pi 3 LTS, com três scripts na raiz do repositório.

> O software pode ser instalado e iniciado no equipamento. A liberação física de uma porta ainda não foi homologada. Os scripts executam o protótipo em simulação.

## Integração FaceAI V3 (em validação)

O serviço usa uma única captura, YuNet/SFace e SQLite criptografado já existentes.
O FaceAI acrescenta dois modelos MiniFASNet, janela temporal de cinco amostras,
variação de imagem e motor Gate. A câmera deve observar uma cena sem rostos
por pelo menos 1,5 s após início, alterações ou falha. Reconhecimento contínuo
independe do navegador; sem evidência válida, não há autorização. Cadastros
exigem vivacidade por amostra. O mínimo efetivo de confirmações é cinco.
Os modelos são baixados de revisões fixas e verificados por SHA-256.

GPIO direto continua opcional: o serviço inicia em mock. O modo físico exige
homologação elétrica e configuração explícita de chip, linha, nome e polaridade,
além do indicador de validação. Não conecte uma fechadura real antes da
aprovação técnica, da saída de emergência independente e dos testes na placa.
O controle físico também dispõe do modo USB Arduino, sujeito à mesma homologação técnica.

Proveniência: FaceAI `8d105123b2a896dfec0674dd7c1cf70cd8ae3bf3` (módulos anti_spoof, frame_variation e decision).
O banco existente não é alterado por esta integração. Perfis do FaceAI não são
importados automaticamente: recadastre sob autorização ou valide uma migração
separada, com backup e consentimento.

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

### Modo de operação

Em **Configurações → Modo de operação**, administradores podem alternar imediatamente entre **Simulação** e **Arduino USB (simulação)** e salvar a escolha. Arduino USB exige porta de diagnóstico configurada no ambiente e confirmação de bancada isolada. A produção física não pode ser habilitada nem alterada pelo navegador. A preferência fica no SQLite e prevalece sobre os modos simulados do ambiente; se a porta deixar de estar configurada, o modo efetivo retorna a mock.

- **Simulação:** padrão; nenhuma saída física.
- **Produção (GPIO):** exige homologação e configuração explícita das variáveis de ambiente documentadas em `config/gpio.env.example`.

O arquivo de exemplo não habilita produção. Após homologação, configure as variáveis em um ambiente de execução confiável, usando os valores reais conferidos no equipamento, e reinicie. Para execução manual, `iniciar.sh` respeita o ambiente. Para systemd, configure um arquivo de ambiente protegido por meio de um drop-in administrativo. Instale a dependência GPIO apenas se necessária, com `.venv/bin/python -m pip install -r requirements-gpio.txt`. Não use valores de pinagem presumidos.

Para voltar ao modo de simulação sem diagnóstico automático, selecione Simulação no painel e salve. Em instalações sem preferência salva, os modos simulados do ambiente continuam funcionando como antes. Uma preferência web não altera o modo GPIO existente.

## 3. Atualizar o sistema

Encerre a execução manual com Ctrl+C antes de atualizar. Se tiver configurado o serviço systemd descrito abaixo, encerre-o primeiro e use o mesmo usuário da instalação.

```bash
bash atualizar.sh
bash iniciar.sh
```

O atualizador sincroniza automaticamente o código da branch `main` com `origin/main`, descartando alterações e commits locais da branch. Não executa `git clean`, não reinstala o ambiente virtual e não apaga a pasta de dados padrão. Atualiza dependências sem cache, verifica os modelos e executa os testes. Não inicie se ocorrer uma falha.

Para substituir uma versão antiga do atualizador, execute uma única vez, na branch main:

```bash
git fetch origin main
git reset --hard origin/main
bash atualizar.sh
```

Depois, basta executar `bash atualizar.sh`.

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

O serviço fornecido mantém o relé em modo simulado e inicia no alvo multi-user. Em uma instalação com desktop, confira o estado após reiniciar o equipamento.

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

A instalação elétrica e a liberação para uso real devem ser conduzidas pelo responsável técnico. A detecção passiva de vivacidade foi integrada, mas não homologada; o segundo fator ainda não está implementado. Não conecte o protótipo a uma porta real nesta versão.

## Referências

- [Roteiro de validação do protótipo](docs/VALIDACAO.md)
- [Testes automatizados — GitHub Actions](https://github.com/LabSisData/fechadura-digital/actions)
- [OpenCV — reconhecimento facial](https://docs.opencv.org/4.x/d0/dd4/tutorial_dnn_face.html)

### Cadastro facial guiado

Em Configurações → Novo cadastro, informe o nome, confirme o consentimento e inicie a captura. A prévia, o progresso e as orientações aparecem na mesma tela. São cinco amostras em até 90 segundos; o cadastro pode ser cancelado sem gravar amostras parciais. O reconhecimento de acesso fica pausado durante o cadastro. A vivacidade permanece obrigatória e usa a imagem original, sem reduzir a resolução para a análise anti-spoof. Validação no Orange Pi ainda necessária.

### Diagnóstico serial de bancada no painel

O reconhecimento facial permanece em simulação. Para verificar a comunicação USB com o Arduino Uno, mantenha a bancada isolada e o atuador desconectado. Configure a porta serial que você identificou no equipamento por meio da variável `LOCK_SERIAL_DIAGNOSTIC_PORT` e inicie no modo padrão simulado. Em Configurações → Modo de operação, confirme a condição da bancada e selecione Testar comunicação serial. O resultado indica apenas a resposta TESTE/OK naquele instante; não representa autorização de abertura nem conexão contínua. O diagnóstico não envia comandos de atuação. A comunicação deve ser validada novamente no Orange Pi.

### Fluxo de reconhecimento simulado e diagnóstico USB

Opcionalmente, em bancada isolada e com o atuador desconectado, defina `LOCK_SERIAL_BENCH=1` junto com `LOCK_SERIAL_DIAGNOSTIC_PORT` e mantenha `LOCK_RELAY_MODE=mock`. Após uma liberação simulada válida, o serviço verifica apenas TESTE/OK em segundo plano e registra um evento separado no Histórico. O diagnóstico não interfere na decisão facial e não aciona o relé. Sem a variável de opção, a simulação funciona como antes. Não representa homologação física.

### Modo Arduino USB (simulação)

O modo `arduino` é uma opção explícita de simulação que reutiliza a comunicação TESTE/OK após uma autorização facial simulada. Exige uma porta em `LOCK_SERIAL_DIAGNOSTIC_PORT`. Não habilita GPIO nem comandos de acionamento físico. Utilize somente em bancada isolada, com fonte do atuador desligada e fechadura desconectada. O painel e o histórico distinguem diagnóstico serial de abertura física. Sem preferência salva, o modo padrão continua sendo mock; a homologação física permanece pendente.


### Arduino USB físico (firmware LSD)

O modo `arduino-physical` é independente do diagnóstico serial simulado. O firmware em
`arduino/fechadura_digital/fechadura_digital.ino` recebe PING/OFF e PULSE 500 a 9600 baud.
O programa só envia o pulso após a decisão GRANT e a revalidação da autorização.
O histórico registra comando de liberação apenas após PULSE_OK; não há sensor de posição da porta.
Uma falha de comunicação bloqueia novas solicitações até reiniciar o serviço.
O modo físico não pode ser habilitado pelo navegador. A duração é fixa em 500 ms
no firmware, independentemente do campo de duração de simulação.

A porta USB deve ser identificada no equipamento; o usuário do serviço precisa de acesso
ao dispositivo (normalmente grupo dialout). A configuração utiliza LOCK_RELAY_MODE=arduino-physical,
LOCK_SERIAL_PORT e o indicador LOCK_PHYSICAL_VALIDATED=yes somente após a validação técnica.
Mantenha a saída de emergência independente e o atuador desconectado durante ensaios.


### Desempenho no Orange Pi

O loop desconta captura, processamento e JPEG do intervalo configurado de FPS,
sem adicionar uma espera completa após cada quadro. A prévia transmite apenas
JPEGs novos, até 12 FPS, e o cadastro só calcula embeddings quando a amostra
está prevista. A detecção continua em todos os quadros processados; a resolução
original da vivacidade e os critérios de confirmação foram preservados.
OpenCV usa até duas threads por padrão; ajuste localmente com `LOCK_CV_THREADS=1`
ou `LOCK_CV_THREADS=4` e compare FPS, latência e temperatura nos diagnósticos.
O driver V4L2 pode ignorar o pedido de buffer de um quadro.


### Evolução de desempenho e confiabilidade

Captura em thread exclusiva com fila de um único quadro recente. Quadros com atraso
superior a 250 ms são descartados antes da análise; a janela de autorização mantém
seu limite de frescor original. Diagnósticos exibem detecção, embedding, decisão,
idade do quadro, descartes e estado USB. O heartbeat serial consulta PING sem
acionar o relé; por padrão uma falha permanece bloqueada até reiniciar o serviço. Não são
repetidos comandos de abertura. Após validar os efeitos da reinicialização USB em
bancada, pode-se testar LOCK_SERIAL_AUTORECONNECT=1: a reconexão faz apenas PING/OFF
e invalida toda autorização anterior, exigindo nova cena livre e novo reconhecimento. Para experimentar MJPEG, use LOCK_CAMERA_MJPEG=1
somente após comparar desempenho e qualidade da câmera.
A senha alterada invalida sessões administrativas antigas. A atualização registra
o commit anterior em .git/fechadura-previous-commit para rollback manual controlado.


### Backup e restauração protegidos

Com o serviço encerrado, use a senha específica de backup (não é a senha de login):

```bash
.venv/bin/python scripts/backup_data.py backup ~/.local/share/fechadura-digital ~/fechadura-backup.enc
.venv/bin/python scripts/backup_data.py restore ~/fechadura-backup.enc ~/fechadura-restaurada
```

O backup inclui SQLite e chave biométrica dentro de um arquivo autenticado e
criptografado. A restauração exige diretório inexistente e gera novas sessões na
primeira abertura. Proteja a senha, o arquivo e o diretório restaurado; não envie
biometrias a repositórios. Teste a restauração antes de substituir dados ativos.

### Benchmark offline

Com o ambiente virtual e os modelos instalados, execute em imagens locais de
participantes autorizados, sem compartilhar os arquivos:

```bash
LOCK_CV_THREADS=2 .venv/bin/python -m scripts.benchmark_models /caminho/imagens --repeats 3
```

O relatório agrega tempos por estágio e estados de vivacidade, sem exportar
imagens ou embeddings. Não substitui testes reais de FPS ou precisão.
Consulte [o roadmap de critérios de aceitação](docs/ROADMAP_10_10.md).


Para restaurar o commit registrado antes da última atualização, encerre o serviço
 e execute `bash rollback.sh`. O rollback não reverte cadastros, configurações
 do banco nem o firmware. Faça backup antes de migrações e valide a versão restaurada.

Para calcular taxas biométricas observadas em ensaio supervisionado, preencha
um CSV anônimo com colunas `attempt,kind,result` (kind: genuine, impostor ou
presentation; result: grant, deny ou error) e execute:
```bash
.venv/bin/python scripts/avaliar_validacao.py resultados.csv
```
O relatório inclui denominadores e intervalos de confiança de Wilson de 95%.
Uma ausência de falsos aceites não comprova risco zero.


### Protocolo serial V2

O modo físico usa agora V2 autenticado por padrão. O firmware V1 permanece apenas para bancada explícita. Consulte [provisionamento e validação do V2](docs/PROTOCOLO_V2.md) antes de atualizar o Arduino. Não compartilhe a chave local.

O CI agora inclui compilação AVR Uno e testes nativos do parser V2 (HMAC de referência OpenSSL e EEPROM simulada). Esses testes não substituem a validação do circuito ou do watchdog na placa.
