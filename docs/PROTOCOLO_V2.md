# Protocolo Arduino V2 — ensaio, não homologação

V2 usa HMAC-SHA256 truncado a 128 bits, chave única de 256 bits por dispositivo,
nonce do host, contador de boot persistente em EEPROM e sequência crescente por
desafio. O firmware consome cada desafio uma vez e expira após 2 s. Reiniciar
o Arduino não reutiliza o contador enquanto a EEPROM não for apagada/restaurada.
A EEPROM usa dois registros, com marcador de commit escrito por último.
Se ambos forem inválidos e não virgens, o firmware bloqueia a operação.
Não reutilize a chave após apagar EEPROM, trocar a placa ou restaurar imagem de memória.
A chave fica em flash do Uno, não em hardware seguro; acesso físico ao USB/placa
ou ao Orange Pi é parte do modelo de ameaça e exige proteção independente.
HMAC autentica, mas não cifra os comandos. Não protege contra sabotagem elétrica.

## Provisionamento (somente bancada sem atuador)

No Orange Pi, com o serviço parado e dados existentes:
```bash
.venv/bin/python scripts/provision_serial.py ~/.local/share/fechadura-digital/serial_v2.key arduino/fechadura_v2/serial_key.h
```

Instale a biblioteca Crypto 0.4.0 no Arduino IDE. Abra o sketch fechadura_v2
com o cabeçalho local na mesma pasta e grave no Uno. Se compilar em outro PC,
transfira o cabeçalho somente por canal local protegido e remova cópias desnecessárias.
Não publique chave, firmware compilado ou cabeçalho. D8 LOW é a configuração
preservada. D4 é opcional, desabilitado por padrão; somente contato seco com GND,
após avaliação do circuito e da polaridade. Sem sensor a interface indica desconhecido.
O estado do sensor é autenticado no heartbeat; não comprova liberação mecânica.

V2 é o padrão de arduino-physical. Configure LOCK_SERIAL_PORT e a validação de
bancada antes de iniciar. V1 exige LOCK_BENCH=1, LOCK_SERIAL_PROTOCOL=v1 e LOCK_LEGACY_BENCH=1;
não deve ser instalado em porta real. V2 limita a duração a 500–2000 ms.
O watchdog AVR de 2 s e o temporizador de pulso são independentes do host.
Durante reset o pino fica em alta impedância; garanta nível inativo por hardware
e teste bootloader/reset/watchdog com o responsável técnico. Não confie no watchdog
como único dispositivo de segurança. Não habilite a fechadura antes da aprovação.

## Validação necessária

- Compilar V2 e variante com sensor, verificar tamanho de flash e SRAM.
- Testar chave errada, mensagens alteradas, desafio expirado e replay em bancada.
- Testar reset, interrupção de alimentação durante commit EEPROM, watchdog e níveis elétricos.
- Verificar os tempos reais, limite de pulso e a saída de emergência independente.
- Confirmar que o sensor distingue posição da porta, sem ser confundido com acionamento.
