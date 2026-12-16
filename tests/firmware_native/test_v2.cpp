#include <cassert>
#include <iostream>
#include "../../arduino/fechadura_v2/fechadura_v2.ino"

std::string send(const std::string& msg) {
    Serial.out.clear();
    for(char c: msg+"\n") Serial.in.push_back(c);
    // Each loop processes at most 32 chars. No input while pulse active.
    for(int i=0;i<8 && !active && Serial.available();++i) loop();
    return Serial.out;
}
std::string signedMessage(const std::string& body) {
    char mac[33];tag(body.c_str(),mac);return body+"|"+mac;
}
std::string challenge() {
    auto output=send("HELLO|0123456789abcdef0123456789abcdef");
    assert(output.rfind("C|",0)==0);
    return context;
}
int main() {
    static_assert(RELAY == 8, "LSD: o sinal IN do rele deve sair do D8");
    setup();
    assert(usable && boot==1 && pins[RELAY]==HIGH);
    assert(send("PULSE 500")=="ERR\n");
    auto ctx=challenge();
    auto request=signedMessage("Q|"+ctx+"|PULSE|500");
    send(request);
    assert(active && pins[RELAY]==LOW);
    clock_ms+=499;loop();assert(active);
    clock_ms+=1;loop();assert(!active && pins[RELAY]==HIGH);
    assert(Serial.out.find("A|"+ctx+"|PULSE|500|OK|")==0);
    assert(send(request)=="ERR\n" && !active);
    ctx=challenge();
    auto invalid=signedMessage("Q|"+ctx+"|PULSE|500");
    invalid.back()=invalid.back()=='0'?'1':'0';
    assert(send(invalid)=="ERR\n" && !active);
    ctx=challenge();
    clock_ms+=2001;
    assert(send(signedMessage("Q|"+ctx+"|PULSE|500"))=="ERR\n");
    ctx=challenge();
    assert(send(signedMessage("Q|"+ctx+"|PULSE|2001"))=="ERR\n");
    // Simulate reboot: old EEPROM record persists, challenge sequence restarts.
    seq=0;challenged=false;setup();
    assert(boot==2 && !active);
    challenge();
    assert(send(request)=="ERR\n" && !active);
    // Simulate power loss halfway through writing the next journal slot.
    EEPROM.update(0,0); EEPROM.update(1,99);
    assert(nextBoot() && boot==3);
    // Two invalid records, not virgin -> fail closed.
    EEPROM.update(0,0); EEPROM.update(9,0);
    assert(!nextBoot());
    std::cout<<"Firmware V2 native protocol tests OK\n";
}
