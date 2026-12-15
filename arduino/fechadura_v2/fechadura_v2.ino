// LSD — Arduino Uno. HMAC-SHA256/128, desafio de uso único e contador persistente.
// D8 ativo LOW; D4 sensor opcional, contato fechado para GND.
// Nunca use chave de teste em campo. Validar reset, watchdog e polaridade sem carga.
#include <Arduino.h>
#include <EEPROM.h>
#include <SHA256.h>
#include <avr/wdt.h>
#include <avr/interrupt.h>
#include <string.h>
#include "serial_key.h"

#ifndef LOCK_DOOR_SENSOR
#define LOCK_DOOR_SENSOR 0
#endif
constexpr byte RELAY = 8, SENSOR = 4;
constexpr unsigned long CHALLENGE_MS = 2000;
SHA256 sha;
uint32_t boot = 0, seq = 0;
bool usable = false, challenged = false, active = false;
unsigned long issued = 0, started = 0, duration = 0;
char line[144], context[64], pending[90];
byte length = 0;
bool overflow = false;
bool sensorRaw = false, sensorStable = false;
unsigned long sensorChanged = 0;

// Disable inherited watchdog before C++ initialization (Uno/Optiboot).
#ifdef __AVR__
void resetWatchdog() __attribute__((naked, section(".init3"), used));
void resetWatchdog() { MCUSR = 0; wdt_disable(); }
#endif

void off() { digitalWrite(RELAY, HIGH); active = false; }

bool validSlot(int address, uint32_t &value) {
  uint32_t inverse;
  if (EEPROM.read(address) != 0xA5) return false;
  EEPROM.get(address + 1, value);
  EEPROM.get(address + 5, inverse);
  return value != 0 && value == ~inverse;
}

bool nextBoot() {
  uint32_t a = 0, b = 0;
  bool va = validSlot(0, a), vb = validSlot(9, b);
  if (!va && !vb) {
    for (int i=0; i<18; ++i) if (EEPROM.read(i) != 0xFF) return false;
  }
  uint32_t last = va && (!vb || a >= b) ? a : b;
  if (last == UINT32_MAX) return false;
  int target = va && (!vb || a >= b) ? 9 : 0;
  uint32_t next = last + 1, inverse = ~next;
  // Old record remains valid until a new record is completely committed.
  EEPROM.update(target, 0);
  EEPROM.put(target + 1, next);
  EEPROM.put(target + 5, inverse);
  EEPROM.update(target, 0xA5);
  uint32_t check;
  if (!validSlot(target, check) || check != next) return false;
  boot = next;
  return true;
}

void tag(const char *text, char *out) {
  byte mac[16];
  const char alphabet[] = "0123456789abcdef";
  sha.resetHMAC(LOCK_KEY, sizeof(LOCK_KEY));
  sha.update(text, strlen(text));
  sha.finalizeHMAC(LOCK_KEY, sizeof(LOCK_KEY), mac, sizeof(mac));
  for (byte i=0; i<16; ++i) {
    out[i*2] = alphabet[mac[i] >> 4];
    out[i*2+1] = alphabet[mac[i] & 15];
  }
  out[32] = 0;
}

bool hexString(const char *p, byte n) {
  if (strlen(p) != n) return false;
  for (byte i=0; i<n; ++i)
    if (!((p[i]>='0' && p[i]<='9') || (p[i]>='a' && p[i]<='f'))) return false;
  return true;
}

bool authentic(const char *message, const char *received) {
  if (!hexString(received, 32)) return false;
  char expected[33];
  tag(message, expected);
  byte diff = 0;
  for (byte i=0; i<32; ++i) diff |= expected[i] ^ received[i];
  return diff == 0;
}

void sendSigned(const char *message) {
  char mac[33]; tag(message, mac);
  Serial.print(message); Serial.print('|'); Serial.println(mac);
}

void sampleSensor() {
#if LOCK_DOOR_SENSOR
  bool raw = digitalRead(SENSOR) == LOW;
  if (raw != sensorRaw) { sensorRaw = raw; sensorChanged = millis(); }
  if (millis() - sensorChanged >= 50) sensorStable = sensorRaw;
#endif
}

const char *door() {
#if LOCK_DOOR_SENSOR
  return sensorStable ? "CLOSED" : "OPEN";
#else
  return "UNKNOWN";
#endif
}

void tick() {
  sampleSensor();
  if (active && millis() - started >= duration) {
    off();
    sendSigned(pending);
  }
  if (challenged && millis() - issued >= CHALLENGE_MS) challenged = false;
}

void handle() {
  if (!usable) { Serial.println(F("ERR_DISABLED")); return; }
  if (strncmp(line, "HELLO|", 6) == 0) {
    challenged = false;
    if (!hexString(line + 6, 32) || seq == UINT32_MAX) { Serial.println(F("ERR")); return; }
    ++seq;
    snprintf(context, sizeof(context), "%lu|%lu|%s", (unsigned long)boot,
             (unsigned long)seq, line+6);
    char reply[90];
    snprintf(reply, sizeof(reply), "C|%s|%s", context, door());
    sendSigned(reply);
    issued = millis(); challenged = true;
    return;
  }
  if (!challenged || millis() - issued >= CHALLENGE_MS) { challenged=false; Serial.println(F("ERR")); return; }
  // Consume the challenge even for an invalid command.
  challenged = false;
  char *mac = strrchr(line, '|');
  if (!mac) { Serial.println(F("ERR")); return; }
  *mac++ = 0;
  char prefix[70];
  snprintf(prefix, sizeof(prefix), "Q|%s|", context);
  if (strncmp(line, prefix, strlen(prefix)) != 0 || !authentic(line, mac)) {
    Serial.println(F("ERR")); return;
  }
  const char *action = line + strlen(prefix);
  if (strcmp(action, "OFF|0") == 0) {
    off();
    snprintf(pending, sizeof(pending), "A|%s|OFF|0|OK", context);
    sendSigned(pending);
    return;
  }
  if (strncmp(action, "PULSE|", 6) != 0) { Serial.println(F("ERR")); return; }
  const char *ms = action + 6;
  if (strlen(ms) < 3 || strlen(ms) > 4 || ms[0] == '0') { Serial.println(F("ERR")); return; }
  unsigned long value = 0;
  for (const char *p=ms; *p; ++p) {
    if (*p<'0' || *p>'9') { Serial.println(F("ERR")); return; }
    value = value*10 + (*p-'0');
  }
  if (value < 500 || value > 2000) { Serial.println(F("ERR")); return; }
  snprintf(pending, sizeof(pending), "A|%s|PULSE|%lu|OK", context, value);
  duration = value; started = millis(); active = true;
  digitalWrite(RELAY, LOW);
}

void setup() {
  digitalWrite(RELAY, HIGH); pinMode(RELAY, OUTPUT); off();
#if LOCK_DOOR_SENSOR
  pinMode(SENSOR, INPUT_PULLUP);
  sensorRaw = sensorStable = digitalRead(SENSOR)==LOW;
#endif
  Serial.begin(9600);
  usable = nextBoot();
  wdt_enable(WDTO_2S);
}

void loop() {
  wdt_reset();
  tick();
  // Do not process or print other commands while relay is energized.
  if (active) return;
  for (byte n=0; n<32 && Serial.available(); ++n) {
    tick();
    if (active) break;
    int v = Serial.read();
    if (v < 0) break;
    char c = (char)v;
    if (c == '\n') {
      if (!overflow) {
        if (length && line[length-1]=='\r') --length;
        line[length]=0; handle();
      } else { challenged=false; Serial.println(F("ERR")); }
      length=0; overflow=false;
    } else if (!overflow) {
      if (c==0 || length>=sizeof(line)-1) overflow=true;
      else line[length++]=c;
    }
  }
}
