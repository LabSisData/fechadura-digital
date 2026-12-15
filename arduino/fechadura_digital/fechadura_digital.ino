// Fechadura Digital LSD - Arduino Uno, USB serial 9600 baud.
// D8 -> IN do rele 5 V, ativo em LOW; HIGH = rele desligado.
// Protocolo ASCII, uma linha por comando (LF ou CRLF):
// PING -> LOCK_V1
// PULSE 500 -> PULSE_OK (apos desativar o rele)
// OFF -> OFF_OK (cancela eventual pulso)
// Demais comandos -> ERR; pulso simultaneo -> ERR_BUSY.
// O Orange Pi autoriza o acesso; o Arduino apenas executa o pulso.
// Validar o circuito sem carga antes de conectar a fechadura.
#include <Arduino.h>
#include <string.h>

constexpr uint8_t RELAY_PIN = 8;
constexpr uint8_t RELAY_ON = LOW;
constexpr uint8_t RELAY_OFF = HIGH;
constexpr unsigned long PULSE_MS = 500UL;

char command[32];
uint8_t length = 0;
bool overflow = false;
bool pulseActive = false;
unsigned long pulseStarted = 0;

void relayOff() {
  digitalWrite(RELAY_PIN, RELAY_OFF);
  pulseActive = false;
}

void tickPulse() {
  if (pulseActive && millis() - pulseStarted >= PULSE_MS) {
    relayOff();
    Serial.println(F("PULSE_OK"));
  }
}

void handleCommand() {
  if (strcmp(command, "PING") == 0) {
    Serial.println(F("LOCK_V1"));
  } else if (strcmp(command, "OFF") == 0) {
    relayOff();
    Serial.println(F("OFF_OK"));
  } else if (strcmp(command, "PULSE 500") == 0) {
    if (pulseActive) {
      Serial.println(F("ERR_BUSY"));
      return;
    }
    pulseStarted = millis();
    pulseActive = true;
    digitalWrite(RELAY_PIN, RELAY_ON);
  } else {
    Serial.println(F("ERR"));
  }
}

void setup() {
  // Precarrega o nivel inativo antes de configurar o pino como saida.
  digitalWrite(RELAY_PIN, RELAY_OFF);
  pinMode(RELAY_PIN, OUTPUT);
  relayOff();
  Serial.begin(9600);
}

void loop() {
  tickPulse();
  // Limita o processamento por iteracao para manter o temporizador responsivo.
  for (uint8_t n = 0; n < 32 && Serial.available() > 0; ++n) {
    tickPulse();
    int value = Serial.read();
    if (value < 0) break;
    char c = static_cast<char>(value);
    if (c == '\n') {
      if (overflow) {
        Serial.println(F("ERR"));
      } else {
        // Aceita CRLF apenas no fim da linha.
        if (length > 0 && command[length - 1] == '\r') --length;
        command[length] = '\0';
        handleCommand();
      }
      length = 0;
      overflow = false;
    } else if (!overflow) {
      if (c == '\0' || length >= sizeof(command) - 1) {
        overflow = true;
      } else {
        command[length++] = c;
      }
    }
  }
  tickPulse();
}
