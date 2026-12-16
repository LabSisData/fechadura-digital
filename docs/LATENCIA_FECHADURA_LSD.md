# Fechadura do LSD: pinagem e latência

## Montagem de referência

O Orange Pi 3 LTS conecta-se ao Arduino Uno por USB. O firmware autenticado
V2 já usa **D8** com lógica ativa em LOW. Não é necessário mudar pinos, gravar
um novo firmware nem usar o GPIO do Orange Pi para experimentar esta mudança.

| Origem | Destino |
|---|---|
| Arduino D8 | IN do módulo relé ativo em LOW |
| Arduino 5 V / GND | VCC / GND do módulo de 5 V |
| Positivo medido da fonte de 12 V | COM do relé |
| NO/NA | Fio amarelo do fecho, na montagem registrada |
| Outro fio do fecho (laranja no registro) | Negativo medido da fonte de 12 V |
| NC/NF | Livre |

O registro anterior usa preto da fonte para positivo e amarelo para negativo.
Confirme a polaridade por medição, nunca pela cor. Desligue as fontes antes de
mexer. Os 12 V não entram no Arduino nem no Orange Pi. D4 é opcional e só é
usado se o firmware tiver sido compilado para sensor de porta.

## Otimização disponível

`LOCK_PARALLEL_INFERENCE=1` sobrepõe a extração de identidade SFace à análise
dos dois MiniFASNet no **mesmo quadro**. Há no máximo uma tarefa de vivacidade
em andamento, sem fila entre quadros e sem reutilizar respostas. O resultado
só entra nas regras originais de autorização se a identidade passar e a
amostra for elegível. Cadastro, limiares, regra temporal de no mínimo cinco
amostras, prazo do quadro e serial autenticada não são simplificados.

O modo padrão continua sequencial: paralelismo pode ocupar mais CPU e piorar
a cauda da latência, dependendo da placa e das threads do OpenCV.
A regra já existente exige intervalo mínimo de 150 ms entre amostras: mesmo
em condições ideais, cinco amostras ocupam ao menos 600 ms entre a primeira
e a quinta. Esses números não incluem a primeira inferência, o USB ou o pulso.

## Comparar no Orange Pi sem tocar na fechadura

Em uma cópia de testes e com os modelos verificados pelo instalador, use uma
imagem pública de referência que tenha um rosto de tamanho suficiente. Não
use cadastros do laboratório nem publique imagens ou vetores. Compare, por
exemplo, a mesma imagem e o mesmo número de threads entre os dois modos:

```bash
.venv/bin/python -m scripts.benchmark_runtime --image referencia.jpg --threads 2 --output /tmp/fechadura-seq.json
.venv/bin/python -m scripts.benchmark_runtime --image referencia.jpg --threads 2 --parallel --output /tmp/fechadura-par.json
```

Compare mediana e p95 de `total_ms` em várias rodadas e teste também com
`--threads 1`. Esse benchmark não usa câmera, banco ou Arduino. Na máquina de
desenvolvimento, com os quatro modelos originais e uma imagem fixa, detectores,
vetor SFace e escores de vivacidade foram equivalentes dentro de 1e-6. Com uma
thread OpenCV, a mediana foi de 16,81 ms sequencial a 14,12 ms paralela; com
duas threads houve melhora de mediana, mas o p95 oscilou. Esses números não
estimam a latência do Orange Pi.

Se o ganho for consistente, teste o Arduino real em bancada isolada, sem
conectar a fechadura à porta. Inclua pessoa autorizada, desconhecida, afastada
e foto/tela, sem alterar os limiares. Meça o tempo até a confirmação do pulso
e a fluidez da prévia; só então considere habilitar a opção no
`operation.env` de operação. `LOCK_PARALLEL_INFERENCE=0` volta ao modo
anterior após reiniciar a aplicação. Não altere ou apague os dados locais.
