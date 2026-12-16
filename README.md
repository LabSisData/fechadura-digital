# Fechadura Digital — LabSisData

Sistema local para Orange Pi 3 LTS e Arduino Uno: captura USB, YuNet, SFace,
dois MiniFASNet, regras temporais de autorização, SQLite com embeddings cifrados,
interface gráfica local com câmera e cadastro visual, administração por terminal
e acionamento físico exclusivamente por Arduino USB.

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

A interface é uma aplicação gráfica local, sem servidor HTTP ou navegador.
O instalador verifica modelos e executa testes. Encerre o serviço antes de atualizar:

```bash
bash atualizar.sh
bash iniciar.sh
```

O atualizador sincroniza o código rastreado com main, descarta mudanças locais,
não usa git clean e preserva os dados em ~/.local/share/fechadura-digital.
Use `bash rollback.sh` para restaurar o commit registrado antes da atualização;
isso não reverte firmware ou dados. Faça backup antes de migrações.

## Interface gráfica e início automático

A aplicação abre em tela cheia com imagem da câmera, contornos dos rostos e
orientações abaixo do vídeo. Os contornos pertencem ao mesmo quadro analisado;
a apresentação nunca é usada como evidência para autorizar a fechadura.
A tela externa mostra somente a câmera e uma mensagem: “Olhe para a câmera”,
“Aproxime o rosto”, “Acesso autorizado”, “Acesso recusado” ou “Câmera indisponível”.
Não há barra lateral, nomes, diagnósticos ou botões administrativos nessa tela.

Todos os atalhos abaixo pedem uma nova autenticação administrativa:

- F8: solicita somente o reinício da câmera, sem comando de abertura;
- F9: abre o cadastro visual, com consentimento e progresso das amostras;
- F10: abre o painel com pessoas, permissões, configurações, histórico e diagnósticos.

O vídeo do cadastro usa a mesma captura. Fechar o painel encerra a sessão
administrativa. A apresentação X11 no Orange Pi evita a cópia lenta de imagens
grandes pelo Tk; `LOCK_GUI_RENDERER=tk` permite voltar ao apresentador compatível.
Os modelos, limiares, vivacidade e regra temporal de autorização são preservados.

Com dependências instaladas e senha já cadastrada, configure o início automático:

```bash
bash configurar-inicio-automatico.sh
```

O reconhecimento inicia no boot pelo systemd, antes da interface. O instalador
configura entrada gráfica automática no LightDM/XFCE e abre a aplicação nativa
sem pedir login do Linux. A tela permanece ligada, e a janela é reaberta se
encerrar. O acesso normal não exige teclado; cadastro e ajustes exigem a senha
administrativa da fechadura. Cadastre os rostos uma vez e os dados persistem
entre reinícios. A senha do Linux é independente da senha administrativa.

Para abrir manualmente a interface dentro da sessão gráfica, com serviço ativo:

```bash
bash fechadura.sh gui
```

O terminal continua disponível para manutenção. Abra o menu administrativo com:

```bash
bash fechadura.sh admin
```

O painel de texto é uma alternativa opcional: execute
`bash configurar-inicio-automatico.sh --terminal`. Esse modo exibe o estado no
console principal sem login no próximo boot. Para voltar à interface gráfica,
execute `bash configurar-inicio-automatico.sh --grafico`.

Para evitar que a câmera mude de índice após reiniciar, configure
`LOCK_CAMERA_DEVICE=/dev/v4l/by-id/...-video-index0` no arquivo privado
`operation.env`. O caminho USB fixo tem precedência sobre o índice numérico
da câmera. O Arduino deve usar `/dev/serial/by-id/` pelo mesmo motivo.

O menu permite cadastrar rostos com consentimento, listar/habilitar/bloquear/excluir
pessoas, configurar câmera e reconhecimento, consultar histórico e trocar senha.
Durante o cadastro, siga as mensagens de progresso e olhe para a câmera. Ctrl+C
cancela o cadastro. Sair do menu mantém o reconhecimento em funcionamento.

Para consultar o estado ou acompanhar os registros:

```bash
bash fechadura.sh status
bash fechadura.sh --watch status
journalctl -u fechadura-digital.service -f
```

Para executar em primeiro plano, pare o serviço e execute `bash iniciar.sh`.
Com o serviço ativo, `bash iniciar.sh` abre a aplicação na sessão gráfica ou
o menu administrativo quando executado sem ambiente gráfico. O serviço e o
menu usam um socket Unix privado `terminal.sock` (0600) no diretório dos dados;
somente uma instância usa a câmera e o Arduino. O serviço registra estado e
falhas no journal, sem nomes. A interface recebe vídeo e comandos pelo mesmo
socket privado. Nenhuma porta HTTP é aberta. O instalador desativa o antigo
autostart do Chromium. Os arquivos da interface web antiga permanecem
apenas como código legado, fora do caminho de execução.

## Configuração do Arduino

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
ou confirmação de bancada, o modo físico não inicia. O menu não altera o modo físico.

## Serviço systemd

Com o programa encerrado e na pasta do projeto:

```bash
bash configurar-inicio-automatico.sh
journalctl -u fechadura-digital.service -n 50 --no-pager
```

O serviço respeita a configuração privada e impede segunda instância para o
mesmo diretório de dados. Se necessário, saia e entre novamente após adição aos
grupos video/dialout. Administração pelo terminal: `bash fechadura.sh admin`.

## Desempenho e segurança

Captura exclusiva e buffer de um quadro; quadros atrasados ou repetidos são
rejeitados. Comparações faciais vetorizadas; cache SQLite; dois modelos de
vivacidade, no mínimo cinco amostras e janela de frescor preservadas. Em caso
de falha ou mudança de autorização, o sistema exige nova evidência, sem espera de cena livre.

Experimente LOCK_CV_THREADS=1, 2 ou 4 e LOCK_CAMERA_MJPEG=1. Compare métricas
no diagnóstico do terminal, não suponha ganho. A prévia legada usa o quadro bruto mais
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
