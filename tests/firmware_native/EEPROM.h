#pragma once
#include <array>
#include <cstring>
#include <cstdint>
struct EEPROMStub {
    std::array<uint8_t,1024> bytes;
    EEPROMStub(){bytes.fill(0xff);}
    uint8_t read(int a){return bytes.at(a);}
    void update(int a,uint8_t v){bytes.at(a)=v;}
    template<class T> void get(int a,T& v){std::memcpy(&v,&bytes.at(a),sizeof(v));}
    template<class T> void put(int a,const T& v){std::memcpy(&bytes.at(a),&v,sizeof(v));}
};
inline EEPROMStub EEPROM;
