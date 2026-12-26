#pragma once
#include <stdint.h>
#include <string.h>

enum { IDLE, COOLING, SENSOR_FAULT };
typedef struct { int temperature, humidity, state; } Climate;

static inline Climate update_climate(int old, int t, int h) {
    int state = IDLE;
    if (t < -400 || t > 800 || h < 0 || h > 1000) state = SENSOR_FAULT;
    else if (t >= 300 || (old == COOLING && t > 280)) state = COOLING;
    Climate value = {t,h,state};
    return value;
}

// Modbus RTU, 1 slave, FC04, input registers 0..3, signed temperature in tenths.
static inline uint16_t frame_crc(const uint8_t *p, int n) {
    uint16_t crc = 0xffff;
    while (n--) {
        crc ^= *p++;
        for (int b=0;b<8;b++) crc = (crc & 1) ? (crc >> 1)^0xa001 : crc >> 1;
    }
    return crc;
}

typedef struct { uint8_t bytes[8]; unsigned used; } Parser;

static inline int receive_byte(Parser *parser, uint8_t byte, Climate value, uint8_t *out) {
    uint8_t *p=parser->bytes;
    p[parser->used++]=byte;
    if (parser->used<8) return 0;
    if (p[0]!=1 || p[1]!=4 || frame_crc(p,8)!=0) {
        memmove(p,p+1,7);
        parser->used=7;
        return 0;
    }
    parser->used=0;
    unsigned start=p[2]*256u+p[3], count=p[4]*256u+p[5];
    int n=3;
    out[0]=1;
    out[1]=4;
    if (count==0 || count>125 || start+count>4) {
        out[1]=0x84;
        out[2]=(count==0 || count>125) ? 3 : 2;
    } else {
        int registers[]={value.temperature,value.humidity,value.state,value.state==COOLING};
        out[2]=count*2;
        for (unsigned i=start;i<start+count;i++) {
            uint16_t word=(uint16_t)registers[i];
            out[n++]=word>>8;
            out[n++]=word&255;
        }
    }
    uint16_t crc=frame_crc(out,n);
    out[n++]=crc&255;
    out[n++]=crc>>8;
    return n;
}
