// FRLG USB. Only the read fields and keys used in TIDFinder are exposed.
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <stddef.h>

#define FT_MAX_PACKET 384u
#define FT_NAME 0x1208000u
#define FT_RESET "clickSeq +PLUS,+MINUS,+B,+A,W120,-A,-B,-MINUS,-PLUS"
enum Command { BAD, TITLE, VERSION, READ, CLICK, RESET, DETACH, ASYNC_CLICK };
typedef struct { uint32_t addr, size; } Field;
typedef struct { enum Command op; unsigned count, bytes, key; Field fields[6]; } Request;
typedef struct { uint32_t vb, seed; } Game;

static inline Game game_for(uint64_t id) {
    switch (id) {
    case 0x0100554023408000ULL: case 0x010034D02340E000ULL:
        return (Game){0xbd68b3a4,0xbd68d2d0};
    case 0x01006FA0233F8000ULL: case 0x0100F1E0233FA000ULL:
        return (Game){0xbd68b304,0xbd68d230};
    default: return (Game){0};
    }
}

static inline bool header_ok(uint32_t declared) {
    return declared >= 6 && declared <= FT_MAX_PACKET;
}
static inline bool valid_packet(uint32_t declared, const char *s, size_t n) {
    return header_ok(declared) && n+2==declared && s[n-2]=='\r' &&
           s[n-1]=='\n' && !memchr(s,0,n);
}

static inline bool number(const char **str, uint32_t *val) {
    const char *p=*str;
    if (*p++!=' ') return false;
    unsigned base=10, digits=0;
    if (*p=='0' && (p[1]=='x'||p[1]=='X')) {p+=2; base=16;}
    uint32_t v=0;
    while (*p && *p!=' ') {
        unsigned d;
        if (*p>='0' && *p<='9') d=*p-'0';
        else if (*p>='a' && *p<='f') d=*p-'a'+10;
        else if (*p>='A' && *p<='F') d=*p-'A'+10;
        else return false;
        if (d>=base || v>(UINT32_MAX-d)/base) return false;
        v=v*base+d;
        ++p; ++digits;
    }
    *str=p; *val=v;
    return digits!=0;
}

// GBA masks, translated to Switch buttons by the console backend.
static inline Request parse_command(const char *s) {
    Request r={0};
    if (!strcmp(s,"getTitleID")) r.op=TITLE;
    else if (!strcmp(s,"getVersion")) r.op=VERSION;
    else if (!strcmp(s,"detachController")) r.op=DETACH;
    else if (!strcmp(s,FT_RESET)) r.op=RESET;
    else if (!strncmp(s,"click ",6) || !strncmp(s,"clickSeq ",9)) {
        r.op=s[5]==' '?CLICK:ASYNC_CLICK;
        s+=r.op==CLICK?6:9;
        if (!strcmp(s,"A")) r.key=1;
        else if (!strcmp(s,"B")) r.key=2;
        else if (!strcmp(s,"MINUS")) r.key=4;
        else if (!strcmp(s,"PLUS")) r.key=8;
        else if (!strcmp(s,"DDOWN")) r.key=128;
        else r.op=BAD;
    } else if (!strncmp(s,"peek ",5) || !strncmp(s,"peekMulti ",10)) {
        bool multi=s[4]!=' ';
        s+=multi?9:4;
        while (*s) {
            if (r.count>=6 || (!multi && r.count)) return (Request){0};
            Field *f=&r.fields[r.count++];
            if (!number(&s,&f->addr) || !number(&s,&f->size) ||
                !f->size || f->size>128) return (Request){0};
            r.bytes+=f->size;
            if (r.bytes>FT_MAX_PACKET) return (Request){0};
        }
        if (r.count) r.op=READ;
    }
    return r;
}

static inline bool allowed(Game g, Field f, uint32_t active) {
    if (!g.seed) return false;
    uint32_t a=f.addr, n=f.size;
    return (a==g.vb && (n==4 || n==12)) || (a==FT_NAME && n==2) ||
        (a==g.seed+12 && n==4) || (a==g.seed+0x90 && n==96) ||
        (a==g.seed-0x1eec && (n==4 || n==12)) ||
        (active>=0x02020000 && active<=0x0203fff0 && !(active&3)
         && a==FT_NAME+(active-0x02020000) && n==2);
}
