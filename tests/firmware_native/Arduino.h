#pragma once
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <deque>
using byte = uint8_t;
constexpr byte LOW=0,HIGH=1,OUTPUT=1,INPUT_PULLUP=2;
#define F(x) x
inline unsigned long clock_ms=0;
inline byte pins[20]={};
inline unsigned long millis(){return clock_ms;}
inline void digitalWrite(byte pin, byte value){pins[pin]=value;}
inline int digitalRead(byte pin){return pins[pin];}
inline void pinMode(byte,byte){}
struct SerialStub {
    std::deque<char> in;
    std::string out;
    void begin(int){}
    int available(){return (int)in.size();}
    int read(){if(in.empty())return -1; char c=in.front();in.pop_front();return (unsigned char)c;}
    void print(const char* x){out+=x;}
    void print(char c){out+=c;}
    void println(const char* x){out+=x;out+="\n";}
};
inline SerialStub Serial;
