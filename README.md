# Fechadura Digital — LabSisData

Sistema local para Orange Pi 3 LTS e Arduino Uno: captura USB, YuNet, SFace,
dois MiniFASNet, regras temporais de autorização, SQLite com embeddings cifrados,
painel web local e acionamento físico exclusivamente por Arduino USB.

**Estado:** candidato a validação, não homologado para porta real. O modo padrão é
simulação. Não conecte a fechadura antes da aprovação elétrica, teste de falhas,
proteção física da placa/USB e saída de emergência independente. Consulte
[roadmap](docs/ROADMAP_10_10.md), [validação](docs/VALIDACAO.md) e
[protocolo V2](docs/PROTOCOLO_V2.md).

## Instalação / atualização

No Orange Pi ARM64 com Debian/Ubuntu, Python 3.11 ou 3.12:

```bash
git clone https://github.com/LabSisData/fechadura-digital.git
cd fechadura-digital
bash instalar.sh
bash iniciar.sh
```

A interface é local em http://127.0.0.1:8765. O instalador verifica modelos e
executa testes. Encerre o serviço antes de atualizar:

```bash
bash atualizar.sh
bash iniciar.sh
```

O atualizador sincroniza o código rastreado com main, descarta mudanças locais,
não usa git clean e preserva os dados em ~/.local/share/fechadura-digital.
Use `bash rollback.sh` para restaurar o commit registrado antes da atualização;
isso não reverte firmware ou dados. Faça backup antes de migrações.

## Configuração persistente e Arduino

O GPIO direto foi removido. Modos disponíveis:
- mock: simulação (padrão);
- arduino: diagnóstico legado de bancada, TESTE/OK, sem pulso;
- arduino-physical: firmware V2 autenticado, requer chave e configuração explícita.
  V1 só é permitido em bancada isolada, com LOCK_BENCH=1,
  LOCK_SERIAL_PROTOCOL=v1 e LOCK_LEGACY_BENCH=1.

Gere a chave privada e o cabeçalho local, grave o novo firmware conforme
[PROTOCOLO_V2.md](docs/PROTOCOLO_V2.md). Depois configure uma bancada isolada:

```bash
LOCK_RELAY_MODE=arduino-physical LOCK_BENCH=1 LOCK_SERIAL_PORT=/dev/ttyUSB0 bash iniciar.sh
```

Não declare aprovação física sem homologação. O nome da porta é um exemplo;
prefira /dev/serial/by-id/ quando disponível. Para persistir as variáveis,
copie config/operation.env.example para ~/.config/fechadura-digital/operation.env,
com chmod 600, e edite explicitamente. O ambiente tem precedência. Sem aprovação
ou confirmação de bancada, o modo físico não inicia. Não há alteração física pelo navegador.

## Serviço systemd

Com o programa encerrado e na pasta do projeto:

```bash
APP_DIR="$(pwd)"
APP_USER="$(id -un)"
sed -e "s|USUARIO|$APP_USER|g" -e "s|CAMINHO|$APP_DIR|g" deploy/fechadura-digital.service | sudo tee /etc/systemd/system/fechadura-digital.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now fechadura-digital.service
journalctl -u fechadura-digital.service -n 50 --no-pager
```

O serviço respeita a configuração privada e impede segunda instância para o
mesmo diretório de dados. Se necessário, saia e entre novamente após adição aos
grupos video/dialout. Chromium em tela cheia: `chromium --kiosk http://127.0.0.1:8765`.

## Desempenho e segurança

Captura exclusiva e buffer de um quadro; quadros atrasados ou repetidos são
rejeitados. Comparações faciais vetorizadas; cache SQLite; dois modelos de
vivacidade, no mínimo cinco amostras e janela de frescor preservadas. Em caso
de falha ou mudança de autorização, o sistema exige nova evidência, sem espera de cena livre.

Experimente LOCK_CV_THREADS=1, 2 ou 4 e LOCK_CAMERA_MJPEG=1. Compare métricas
no painel, não suponha ganho. A prévia independente usa o quadro bruto mais
recente, sem caixas de detecção defasadas, e codifica apenas quando há um
visualizador. LOCK_PREVIEW_FPS configura 5–20 FPS (padrão 15). O heartbeat serial autentica o dispositivo no V2,
detecta falhas e não repete pulsos. Reconexão automática é opcional após ensaios
(LOCK_SERIAL_AUTORECONNECT=1). O sensor de porta V2 é opcional; não presume
abertura física sem sensor.

## Backup e validação

Com o sistema encerrado:

```bash
.venv/bin/python scripts/backup_data.py backup ~/.local/share/fechadura-digital ~/fechadura-backup.enc
.venv/bin/python scripts/backup_data.py restore ~/fechadura-backup.enc ~/fechadura-restaurada
LOCK_CV_THREADS=2 .venv/bin/python -m scripts.benchmark_models /caminho/imagens --repeats 3
.venv/bin/python scripts/avaliar_validacao.py resultados.csv
```

Backup autenticado e cifrado de SQLite/chave biométrica; chave serial exige
backup separado e protegido ou novo provisionamento. A restauração exige
diretório novo e não restaura sessões. CSV de resultados anônimos:
attempt,kind,result (genuine/impostor/presentation; grant/deny/error).
Os relatórios não provam segurança nem substituem ensaios reais.
Não publique nomes, rostos, embeddings, chaves ou firmware provisionado.

## Testes

```bash
.venv/bin/python -m unittest discover -s tests -v
```

CI testa Python 3.11/3.12, cobertura, scripts, parser V2 e compilação AVR Uno
com e sem sensor. A homologação elétrica, biométrica e de estabilidade exige
o responsável técnico e medições no equipamento.

Proveniência: FaceAI `8d105123b2a896dfec0674dd7c1cf70cd8ae3bf3`; modelos
MiniFASNet do Silent-Face-Anti-Spoofing, licença em third_party.

## Ensaios prolongados e pesquisa de INT8

Em simulação, configure um arquivo novo de métricas (sem dados pessoais):
```bash
LOCK_RELAY_MODE=mock LOCK_METRICS_FILE="$HOME/fechadura-ensaio.jsonl" bash iniciar.sh
.venv/bin/python scripts/report_soak.py "$HOME/fechadura-ensaio.jsonl"
```
A coleta é a cada 10 segundos; um arquivo existente nunca é sobrescrito.
Use para comparar as janelas de 1, 6, 24, 48 e 72 horas.

Em um ambiente de pesquisa separado, instale requirements.txt e
requirements-research.txt. Com modelos oficiais e dois conjuntos locais distintos
de imagens consentidas:
```bash
python -m scripts.evaluate_quantization sface /dados/calibracao /dados/avaliacao research-output/sface
```
Também há anti-v1 e anti-v2. O script produz candidato INT8 e relatório de
latência, tamanho, desvio e concordância; não altera modelos em produção.
Não se presume que INT8 seja mais rápido no ARM64. O YuNet permanece inalterado.

Consulte [a política de dados](docs/POLITICA_DADOS.md). O CI inclui auditoria de
dependências; uma execução verde não é uma revisão de segurança completa.

O CI exige 95% de cobertura combinada nos módulos críticos de decisão, evidência, captura e transporte serial; a cobertura geral é reportada separadamente.

## Inicialização rápida e intervalo entre autorizações

Não há intervalo adicional após uma autorização. A migração remove o antigo
campo de cooldown, sem alterar os cadastros ou outros parâmetros. A análise começa
sem esperar uma cena livre. A vivacidade e as cinco confirmações continuam
obrigatórias. A mesma identidade não repete pulsos enquanto permanecer detectada;
uma observação sem rosto rearma imediatamente ou outra identidade pode iniciar sua
própria validação. A duração do pulso não muda.

Para atualizar e iniciar com o firmware V1 exclusivamente em bancada isolada,
com a fechadura desconectada do relé:

```bash
bash atualizar.sh --iniciar-bancada-v1
```

O script atualiza o pip, dependências, modelos e executa testes antes de iniciar.
Se algum passo falhar, não inicia. Para somente iniciar a bancada: `bash iniciar.sh --bancada-v1`.
O modo V2 autenticado continua sendo o padrão para operação física aprovada.
