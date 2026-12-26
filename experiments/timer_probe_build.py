"""Make a measurement-only copy of the existing 0756cfb mGBA source (MSVC).
Never replaces the product DLL or writes game memory. Build from a VS x64 prompt.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile

ARCHIVE="b5c33341ba5234b0b2e5072ece57bb71dfd2b05b1176b8c1a0c335a0cb84314b"
FIELDS="""vblank vblank_count render late key_cycle key_value key_pc key_reads
start start_pc starts read read_pc reads stop stops
irq_count irq_mask dma0 dma1 dma2 dma3 dma3_bytes dma3_video dma3_starts
swi_count swi_mask name_write name_pc name_writes
held_write new_write repeat_write raw_write irq_first irq_last waitcnt
dma3_last dma3_start vb_pending key_vb start_vb read_vb
start_line read_line vb_store sound_begin sound_end svc_calls svc_cycle svc_pc svc_word svc_return svc_cost""".split()

def patch(src):
    base=src/"src"/"gba"
    header="struct FrlgTrace { "+ " ".join("uint32_t "+f+";" for f in FIELDS)+" };\nextern struct FrlgTrace ft;\n"
    header+="""
extern unsigned frlg_vb, frlg_save;
extern int frlg_extra;
"""
    (base/"frlg_trace.h").write_text(header,encoding="ascii")
    def edit(file,edits):
        path=base/file
        s=path.read_text(encoding="utf8")
        edits=[("#include <mgba/internal/gba/gba.h>",'#include "frlg_trace.h"')]+edits
        for anchor,code in edits:
            if s.count(anchor)!=1:raise RuntimeError((file,anchor,s.count(anchor)))
            s=s.replace(anchor,anchor+"\n"+code)
        path.write_text(s.replace("iwram[0x3114/4]","iwram[frlg_vb/4]"),encoding="utf8")
    edit("io.c",[
        ('#include "frlg_trace.h"',"""
struct FrlgTrace ft;
unsigned frlg_vb=0x3114,frlg_save=0x500c;
int frlg_extra=-1;
__declspec(dllexport) void frlg_mode(int nx,int extra) {
    frlg_vb=nx?0x23a4:0x3114;
    frlg_save=nx?0x42dc:0x500c;
    frlg_extra=nx?extra:-1;
}
__declspec(dllexport) void frlg_read(struct FrlgTrace* dest) {
    if (dest) *dest=ft;
    memset(&ft,0,sizeof(ft));
}"""),
        ("GBATimerWriteTMCNT_HI(gba, 1, value);","""
        if(value & 128) {
            ft.starts++; ft.start = gba->timers[1].lastEvent;
            ft.start_pc=gba->cpu->gprs[15]; ft.start_line=gba->video.vcount;
            ft.start_vb=gba->memory.iwram[0x3114/4];
        } else { ft.stops++; ft.stop=mTimingCurrentTime(&gba->timing); }"""),
        ("GBATimerUpdateRegister(gba, 1, 2);","""
        ft.reads++; ft.read=gba->timers[1].lastEvent; ft.read_pc=gba->cpu->gprs[15];
        ft.read_vb=gba->memory.iwram[0x3114/4]; ft.read_line=gba->video.vcount;"""),
        ("gba->memory.io[address >> 1] = 0x3FF ^ input;","""
        ft.key_reads++; ft.key_cycle=mTimingCurrentTime(&gba->timing);
        ft.key_value=input; ft.key_pc=gba->cpu->gprs[15];
        ft.key_vb=gba->memory.iwram[0x3114/4];""")])
    edit("video.c", [("case GBA_VIDEO_VERTICAL_PIXELS:", """
        ft.vblank_count++; ft.vblank=mTimingCurrentTime(timing)-cyclesLate;
        ft.render=(video->frameskipCounter<=0); ft.late=cyclesLate;
        ft.waitcnt=video->p->memory.io[GBA_REG(WAITCNT)];""")])
    edit("dma.c",[("info->when += cycles;", """
    if(number==0) ft.dma0+=cycles;
    if(number==1) ft.dma1+=cycles;
    if(number==2) ft.dma2+=cycles;
    if(number==3) {
        ft.dma3+=cycles; ft.dma3_bytes+=width;
        if(destRegion>=5 && destRegion<=7) ft.dma3_video+=width;
        if(info->count==info->nextCount) {
            if(!ft.dma3_starts++) ft.dma3_start=info->when-cycles;
        }
        ft.dma3_last=info->when;
    }""")])
    edit("gba.c",[("ARMRaiseIRQ(gba->cpu);","""
        ft.irq_mask|=gba->memory.io[GBA_REG(IE)] & gba->memory.io[GBA_REG(IF)];
        ft.irq_last=mTimingCurrentTime(timing);
        if(!ft.irq_count++) ft.irq_first=ft.irq_last;"""),
        ("void GBARaiseIRQ(struct GBA* gba, enum GBAIRQ irq, uint32_t cyclesLate) {",
         "if(irq==GBA_IRQ_VBLANK) ft.vb_pending++;")])
    edit("bios.c",[("void GBASwi16(struct ARMCore* cpu, int immediate) {",
        """
    ft.swi_count++; if(immediate>=0 && immediate<32) ft.swi_mask|=1u<<immediate;
    if(immediate==0x4d && frlg_vb==0x23a4) {
        struct GBA* b=(struct GBA*)cpu->master;
        ft.svc_calls++; ft.svc_cycle=mTimingCurrentTime(&b->timing); ft.svc_pc=cpu->gprs[15];
        unsigned addr=cpu->gprs[0];
        if(addr==0x03000e08u) {
            uint8_t* arg=(uint8_t*)b->memory.iwram+(addr-0x03000000);
            ft.svc_word=arg[0]+256*arg[1];
            // Lab fixture for one ASCII "A" and no other input. Retain generic SWI cost.
            if(frlg_extra>=0 && ft.svc_word==65 && cpu->gprs[1]==0) {
                cpu->gprs[0]=0; cpu->cycles+=frlg_extra; ft.svc_return=1;
            }
        }
    }"""),
        ("gba->memory.biosPrefetch = 0xE3A02004;","""
    if(immediate==0x4d && ft.svc_calls) ft.svc_cost=mTimingCurrentTime(&gba->timing)-ft.svc_cycle;""")])
    edit("memory.c",[
        ("void GBAStore32(struct ARMCore* cpu, uint32_t address, int32_t value, int* cycleCounter) {","""
    if(address==0x03000000u+frlg_vb)
        ft.vb_store=mTimingCurrentTime(&((struct GBA*)cpu->master)->timing);"""),
        ("void GBAStore8(struct ARMCore* cpu, uint32_t address, int8_t value, int* cycleCounter) {","""
    if(frlg_vb==0x23a4 && address==0x03003014) ft.sound_begin=mTimingCurrentTime(&((struct GBA*)cpu->master)->timing);
    if(frlg_vb==0x23a4 && address==0x03002808) ft.sound_end=mTimingCurrentTime(&((struct GBA*)cpu->master)->timing);
    if (address>=0x02024000 && address<0x02025200) {
        struct GBA* b=(struct GBA*)cpu->master;
        if(address==b->memory.iwram[frlg_save/4]) {
            ft.name_write=mTimingCurrentTime(&b->timing); ft.name_pc=cpu->gprs[15]; ft.name_writes++;
        }
    }"""),
        ("void GBAStore16(struct ARMCore* cpu, uint32_t address, int16_t value, int* cycleCounter) {","""
    if (address>=0x03000004+frlg_vb && address<=0x0300000e+frlg_vb) {
        unsigned offset=address-0x03000000-frlg_vb;
        uint32_t now=mTimingCurrentTime(&((struct GBA*)cpu->master)->timing);
        if(offset==4) ft.raw_write=now;
        if(offset==8) ft.held_write=now;
        if(offset==10) ft.new_write=now;
        if(offset==14) ft.repeat_write=now;
    }""")])

def build(archive,dest,cmake,ninja):
    if hashlib.sha256(archive.read_bytes()).hexdigest()!=ARCHIVE:raise ValueError("Expected mGBA 0756cfb source archive")
    dest=dest.resolve()
    src=dest/"mgba-0756cfb"
    if not dest.exists():
        dest.mkdir(parents=True)
        with tarfile.open(archive) as f:f.extractall(dest,filter="data")
        patch(src)
    if not (src/"src/gba/frlg_trace.h").is_file():raise ValueError("Use a fresh output directory")
    # MSVC rejects directives inside an unfinished variadic macro invocation.
    dma=src/"src/gba/dma.c"
    body=dma.read_text(encoding="utf8")
    if "#ifndef __LIBRETRO__" in body:
        a=body.index("#ifndef __LIBRETRO__")
        b=body.index("#else",a)
        c=body.index("#endif",b)
        assert "Starting DMA" in body[a:b] and "Starting DMA" in body[b:c]
        dma.write_text(body[:a]+body[b+6:c]+body[c+7:],encoding="utf8")
    b=dest/"build"
    subprocess.run([cmake,"-S",src,"-B",b,"-G","Ninja","-DCMAKE_MAKE_PROGRAM="+ninja,
                    "-DCMAKE_BUILD_TYPE=Release","-DCMAKE_C_FLAGS=/utf-8 /std:c11",
                    "-DBUILD_LIBRETRO=ON","-DBUILD_QT=OFF","-DBUILD_SDL=OFF","-DBUILD_SHARED=OFF",
                    "-DM_CORE_GB=ON","-DM_CORE_GBA=ON","-DENABLE_DEBUGGERS=OFF","-DENABLE_SCRIPTING=OFF",
                    "-DSKIP_LIBRARY=ON","-DCMAKE_POLICY_VERSION_MINIMUM=3.5",
                    "-DDISABLE_DEPS=ON","-DUSE_LZMA=OFF","-DUSE_FFMPEG=OFF","-DUSE_LIBZIP=OFF"],check=True)
    subprocess.run([cmake,"--build",b,"--target","mgba_libretro","-j","6"],check=True)
    dll=b/"mgba_libretro.dll"
    (dest/"probe.json").write_text(json.dumps(dict(archive=ARCHIVE,fields=FIELDS,
        sha256=hashlib.sha256(dll.read_bytes()).hexdigest()),indent=2))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path)
    p.add_argument("dest",type=Path)
    p.add_argument("--cmake",default="cmake")
    p.add_argument("--ninja",default="ninja")
    a=p.parse_args()
    build(a.archive,a.dest,a.cmake,a.ninja)
