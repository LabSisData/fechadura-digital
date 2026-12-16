# Otimização no Orange Pi 3 LTS

## Mudança aplicada

A tela externa contém câmera, contorno do rosto e uma mensagem de vocabulário
fechado. Nomes, histórico, configurações e diagnósticos ficam no painel autenticado.
F8, F9 e F10 exigem nova autenticação a cada acionamento. F8 solicita exclusivamente
o reinício da câmera; não existe comando de abertura na interface.

A apresentação usa X11/MIT-SHM quando disponível, com buffer reutilizado, em vez
de recriar/copiar a imagem grande pelo Tk a cada quadro. O aumento de tamanho da
prévia usa vizinho mais próximo; essa imagem é apenas apresentação. O serviço de
reconhecimento recebe os mesmos quadros originais e mantém os mesmos modelos,
limiares, vivacidade e regra temporal. Uma resposta pequena evita reenviar JPEG
quando o cliente já possui aquele quadro. A fila de apresentação guarda só o último.

Somente bytecode regenerável do projeto foi removido após apresentar o plano.
`scripts/project_cache.py` é somente leitura por padrão; `--apply` remove apenas
os `.pyc` enumerados em `.venv`, `lockapp`, `scripts` e `tests`, excluindo backups,
dados e links simbólicos. Os iniciadores e o serviço usam
`PYTHONDONTWRITEBYTECODE=1`, e a instalação usa `pip --no-compile`.

O OpenCV regular 5.1.0.95 foi mantido e fixado nos requisitos. A variante headless
foi avaliada isoladamente em `/tmp`; não foi instalada no ambiente de operação.
Nenhum pacote do sistema, cadastro, configuração, histórico ou backup foi removido.

## Medição reprodutível

Os arquivos em `docs/performance/` registram os resultados, sem imagens, embeddings,
nomes ou chaves. Foram usadas janelas de 30 segundos, após aquecimento. A interface
anterior foi reaberta para a linha de base; o serviço de reconhecimento permaneceu
em execução. FPS da câmera é a diferença do contador `frames` do driver UVC dividida
pelo intervalo de relógio monotônico. Isso mede recepção real, não o FPS solicitado.
FPS de análise e FPS de apresentação são métricas separadas. O contador de quadros
entregues pelo OpenCV também está disponível no diagnóstico após reiniciar o serviço.

Para coletar novas medidas, somente leitura:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m scripts.measure_operation \
  --seconds 30 --output /tmp/fechadura-medicao.json
```

Opcionalmente, passe `--capture-stats /sys/kernel/debug/usb/uvcvideo/.../stats`
com permissão de leitura, `--data-dir` e `--runtime-dir` do usuário de operação.
O coletor não envia comandos ao Arduino. O arquivo de estatísticas UVC varia por USB.

O benchmark dos modelos usa uma imagem fixa externa e não toca câmera, banco ou relé:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m scripts.benchmark_runtime \
  --image /caminho/imagem-referencia.jpg --threads 2 --repeats 20 \
  --output /tmp/fechadura-modelos.json
```

A imagem de controle usada foi obtida de
`https://raw.githubusercontent.com/ageitgey/face_recognition/master/examples/obama.jpg`.
Seu SHA-256 está nos resultados. A imagem e seus embeddings não são versionados.
Tempos desse benchmark não são latência de abertura física, FAR/FRR ou homologação.
Campos de identificação ao vivo ficam `null` quando a cena não contém um rosto adequado.

## Validação e limite do teste físico

Os testes de interface verificam mensagem pública sem nomes/dados técnicos,
autenticação nova nos três atalhos, recusa de senha incorreta, cadastro com
consentimento, progresso privado e câmera indisponível. O teste de F8 usa relé
simulado e comprova que somente a flag da câmera muda, sem chamada de pulso.

O teste físico com relé desconectado depende da confirmação do operador. Não
deve ser registrado como realizado até essa confirmação. As medidas de leitura
e os benchmarks isolados não substituem esse teste.

## Como reverter

O commit de referência `a3fd840` guarda a interface anterior. Para desfazer a otimização
sem apagar dados, use `git revert` no commit de otimização (consulte `git log --oneline`).
Depois reinicie a interface ou reinicie o Orange Pi. No boot a interface e o serviço
usam novamente os arquivos restaurados. Não use `git reset --hard` nem apague o diretório
de dados. O bytecode removido é regenerável por Python; não precisa de restauração.

A unidade systemd anterior foi copiada, sem sobrescrever backups existentes, para
`~/.local/share/fechadura-digital/backups/fechadura-digital.service.before-optimization-20261216T162004Z`.
Para restaurar também essa configuração, copie esse arquivo com `sudo install -m 0644`
para `/etc/systemd/system/fechadura-digital.service` e execute
`sudo systemctl daemon-reload`. O serviço não foi reiniciado durante a otimização.

Como alternativa de diagnóstico, `LOCK_GUI_RENDERER=tk` seleciona a apresentação
compatível do Tk sem alterar reconhecimento, cadastros ou permissões. A variante é
mais lenta em tela grande neste equipamento.

## Números coletados em 16/12/2026

| Medida | Antes | Depois |
|---|---:|---:|
| Projeto (MiB) | 296.40 | 271.07 |
| Livre no sistema de arquivos (MiB) | 528.66 | 548.53 |
| FPS real recebido pelo driver | 24.99 | 24.99 |
| FPS de apresentação | 6.05 | 7.22 |
| FPS de análise | 8.00 | 9.20 |
| Processamento por quadro (ms) | 125.00 | 107.80 |
| Atraso da apresentação (ms) | 382.26 | 305.04 |
| SFace em referência fixa (ms) | 763.53 | 670.47 |
| Detecção + SFace + vivacidade, referência fixa (ms) | 1092.54 | 980.80 |

As métricas ao vivo são medianas das amostras de janela do serviço. Na cena
coletada não havia rosto adequado; por isso a identificação ao vivo não foi
medida. A latência SFace e a latência completa acima vêm de 20 repetições na
mesma imagem fixa, com o serviço e a tela em execução. Isso separa honestamente
processamento de quadros, inferência controlada e autorização física.

A recepção UVC teve zero erros nas duas janelas. Detecções e embeddings da
referência foram idênticos antes/depois. A comparação estrutural dos métodos
`_recognize`, `_do_enroll` e `_grant_still_valid` foi idêntica ao commit de
referência. A suíte final passou com 153 testes, incluindo a interface nativa.
