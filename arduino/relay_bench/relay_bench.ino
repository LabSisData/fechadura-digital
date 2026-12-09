// Firmware exclusivo para demonstração isolada de baixa tensão.
// Nenhuma carga, fechadura ou rede elétrica nos contatos do módulo.
// O responsável técnico deve definir a polaridade confirmada antes de compilar.
#define RELAY_ACTIVE_LEVEL -1
#if RELAY_ACTIVE_LEVEL != LOW && RELAY_ACTIVE_LEVEL != HIGH
#error "Defina RELAY_ACTIVE_LEVEL como LOW ou HIGH somente apos validar a polaridade do modulo."
#endif

const byte RELAY_PIN = 7;
const byte INACTIVE = RELAY_ACTIVE_LEVEL == HIGH ? LOW : HIGH;
char command[32];
byte length = 0;
bool overflow = false;
bool ready = false;
unsigned long readyAt = 0;

void setup() {
  digitalWrite(RELAY_PIN, INACTIVE);
  pinMode(RELAY_PIN, OUTPUT);
  Serial.begin(9600);
}

void handleCommand() {
  if (strcmp(command, "TESTE") == 0) {
    ready = false;
    Serial.println("OK");
  } else if (strcmp(command, "BANCADA?") == 0) {
    ready = true;
    readyAt = millis();
    Serial.println("BANCADA_V1");
  } else if (strcmp(command, "PULSO_BANCADA") == 0 && ready &&
             millis() - readyAt < 3000UL) {
    ready = false;
    digitalWrite(RELAY_PIN, RELAY_ACTIVE_LEVEL);
    delay(500);
    digitalWrite(RELAY_PIN, INACTIVE);
    Serial.println("PULSO_OK");
  } else {
    ready = false;
    Serial.println("ERRO");
  }
}

void loop() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      if (!overflow) {
        command[length] = '\0';
        handleCommand();
      } else {
        ready = false;
      }
      length = 0;
      overflow = false;
    } else if (!overflow && length < sizeof(command) - 1) {
      command[length++] = c;
    } else {
      overflow = true;
    }
  }
}
