/* Native tests. No USB device, no console headers. */
#include <assert.h>
#include <stdio.h>
#include "protocol.h"

int main(void) {
    const char hello[]="getTitleID\r\n";
    assert(valid_packet(sizeof(hello)+1,hello,sizeof(hello)-1));
    assert(!valid_packet(0,hello,0));
    assert(!valid_packet(0xffffffffu,hello,0));
    assert(!valid_packet(sizeof(hello),hello,sizeof(hello)-1));
    assert(!valid_packet(9,"abc\0d\r\n",7));
    assert(!valid_packet(9,"abcde\n\n",7));
    assert(parse_command("getTitleID").op==TITLE);
    assert(parse_command("getVersion").op==VERSION);
    assert(parse_command(FT_RESET).op==RESET);
    assert(parse_command("click A").key==1);
    assert(parse_command("clickSeq MINUS").key==4);
    assert(parse_command("clickSeq DDOWN").key==128);
    assert(parse_command("detachController").op==DETACH);
    const char *bad[]={"","click","click HOME","clickSeq +A","press A","peek",
        "peek 0x1208000 0x0","peek 0x 2","peek 1234 -4","peek 1 1 2 2",
        "peek 0x100000000 1","peek 4294967296 1","peekMulti 1 2 3",
        "peek 2 129","peekMulti 1 128 2 128 3 128 4 128",
        "peekMulti 1 1 1 1 1 1 1 1 1 1 1 1 1 1","pixelPeek","configure mainLoopSleepTime 0"};
    for (size_t i=0;i<sizeof(bad)/sizeof(*bad);++i) assert(parse_command(bad[i]).op==BAD);
    Game g=game_for(0x0100554023408000ULL);
    Request r=parse_command("peekMulti 0xBD68B3A4 0xC 0xBD68D360 0x60 0x1208000 0x2");
    assert(r.op==READ && r.count==3 && r.bytes==110);
    for (unsigned i=0;i<3;i++) {
        assert(allowed(g,r.fields[i],0));
        assert(!allowed(game_for(0),r.fields[i],0));
    }
    assert(allowed(g,(Field){FT_NAME+0x4520,2},0x02024520));
    assert(!allowed(g,(Field){FT_NAME+0x4520,2},0x02024524));
    assert(!allowed(g,(Field){FT_NAME+0x4520,4},0x02024520));
    assert(!allowed(g,(Field){0,4},0));
    assert(!allowed(g,(Field){0xFFFFFFFF,2},0));
    assert(!allowed(g,(Field){g.vb,128},0));
    assert(allowed(game_for(0x0100F1E0233FA000ULL),(Field){0xbd68b304,4},0));
    puts("protocol tests passed");
    return 0;
}
