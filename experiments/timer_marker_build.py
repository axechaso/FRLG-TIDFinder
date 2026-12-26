"""Extra timestamps in a second, isolated probe. Does not modify trace3."""
import argparse
from pathlib import Path
import experiments.timer_probe_build as build3

FIELDS4=build3.FIELDS+"rng_count rng_first rng_last rng_before rng_value lr_first lr_last arrow cursor".split()
original_patch=build3.patch

def patch(src):
    original_patch(src)
    p=src/"src/gba/memory.c"
    s=p.read_text(encoding="utf8")
    def add(text,needle,code):
        if text.count(needle)!=1:raise ValueError(needle)
        return text.replace(needle,needle+"\n"+code)
    s=add(s,"void GBAStore32(struct ARMCore* cpu, uint32_t address, int32_t value, int* cycleCounter) {","""
    if (address==0x030042d0 && frlg_vb==0x23a4) {
        struct GBA* b=(struct GBA*)cpu->master;
        ft.rng_last=mTimingCurrentTime(&b->timing);
        ft.rng_value=(uint32_t)value;
        ft.lr_last=cpu->gprs[14];
        if(!ft.rng_count++) {
            ft.rng_first=ft.rng_last; ft.rng_before=b->memory.iwram[0x42d0/4];
            ft.lr_first=ft.lr_last;
        }
    }""")
    s=add(s,"void GBAStore16(struct ARMCore* cpu, uint32_t address, int16_t value, int* cycleCounter) {","""
    if(address==0x02020802) ft.arrow=mTimingCurrentTime(&((struct GBA*)cpu->master)->timing);
    if(address==0x02020a20) ft.cursor=mTimingCurrentTime(&((struct GBA*)cpu->master)->timing);""")
    p.write_text(s,encoding='utf8')

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("archive",type=Path)
    ap.add_argument("dest",type=Path)
    ap.add_argument("--cmake",default="cmake")
    ap.add_argument("--ninja",default="ninja")
    args=ap.parse_args()
    build3.FIELDS=FIELDS4
    build3.patch=patch
    build3.build(args.archive,args.dest,args.cmake,args.ninja)