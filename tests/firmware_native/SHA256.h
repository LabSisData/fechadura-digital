#pragma once
#include <openssl/hmac.h>
#include <vector>
#include <cstring>
struct SHA256 {
    std::vector<unsigned char> data;
    void resetHMAC(const void*,size_t){data.clear();}
    void update(const void* p,size_t n){auto b=(const unsigned char*)p;data.insert(data.end(),b,b+n);}
    void finalizeHMAC(const void* k,size_t n,void* out,size_t len){
        unsigned char mac[32]; unsigned int count;
        HMAC(EVP_sha256(),k,(int)n,data.data(),data.size(),mac,&count);
        std::memcpy(out,mac,len);
    }
};
